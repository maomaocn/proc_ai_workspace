"""Populate the complete fictional demo through real local APIs; preserve prior business records."""

import hashlib
import json
import subprocess
import time
import uuid
from pathlib import Path

import httpx

if __package__:
    from .knowledge_upload import queue_document, wait_for_index
else:
    from knowledge_upload import queue_document, wait_for_index

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "examples/procurement_demo_20261125"
DATA = json.loads((PACK / "dataset.json").read_text())
MANIFEST = PACK / "manifest.json"
API_BASE = "http://127.0.0.1:8000"


class Client:
    def __init__(self, username):
        self.http = httpx.Client(base_url=API_BASE, timeout=180)
        health = self.http.get("/healthz").json()
        if (
            health.get("environment") != "local"
            or health.get("service") != "Enterprise AI Agent Hub"
        ):
            raise RuntimeError(
                "This importer only writes to the enabled local single workspace"
            )
        self.user = self.call(
            "POST",
            "/auth/login",
            json={"username": username, "password": "DemoPass123!", "remember": False},
        )
        self.http.headers["Authorization"] = "Bearer " + self.user.pop("access_token")
        self.user = self.user["user"]

    def call(self, method, path, **kwargs):
        r = self.http.request(method, "/api/v1" + path, **kwargs)
        if r.status_code not in {200, 201, 202, 204}:
            raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:1500]}")
        return r.json() if r.content else None

    def all(self, path, **params):
        rows = []
        for page in range(1, 1000):
            result = self.call(
                "GET", path, params={**params, "page": page, "page_size": 100}
            )
            rows.extend(result["items"])
            if len(rows) >= result["total"]:
                return rows
        raise RuntimeError("Pagination did not terminate")


def seed_directory(*extra):
    r = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            str(ROOT / "compose.yaml"),
            "exec",
            "-T",
            "api",
            "python",
            "-m",
            "app.db.seed_procurement_demo",
            *extra,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(r.stdout.strip().splitlines()[-1])


def save(manifest):
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))


def wait_report(employee, identifier):
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        report = employee.call("GET", f"/procurements/{identifier}/analyses/latest")
        if report and report["status"] == "READY":
            return report
        if report and report["status"] == "FAILED":
            raise RuntimeError("Analysis failed: " + str(report.get("error_code")))
        time.sleep(1)
    raise RuntimeError("Analysis did not finish within 300 seconds")


def prepare_library(employee, manifest):
    categories = employee.call("GET", "/knowledge/categories")
    category = next(
        (r for r in categories if r["name"] == "全流程演示" and not r["is_system"]),
        None,
    )
    if category is None:
        category = employee.call(
            "POST",
            "/knowledge/categories",
            json={"name": "全流程演示", "scope": "PERSONAL"},
        )
    libraries = employee.call("GET", "/knowledge/collections")
    library = next(
        (
            r
            for r in libraries
            if r["name"] == DATA["collection_name"]
            and r["created_by"] == employee.user["id"]
        ),
        None,
    )
    if library is None:
        library = employee.call(
            "POST",
            "/knowledge/collections",
            json={
                "name": DATA["collection_name"],
                "category_id": category["id"],
                "visibility": "PRIVATE",
                "description": DATA["tag"]
                + "，个人拥有，指定领导、财务和采购员READ；9份预置资料，支持现场继续上传。",
            },
        )
    manifest["collection_id"] = library["id"]
    manifest["category_id"] = category["id"]
    save(manifest)
    seed_directory("--grant-library", library["id"])
    documents = employee.all("/knowledge/documents", collection_id=library["id"])
    baseline = []
    for path in sorted((PACK / "knowledge").glob("*.md")):
        content = path.read_bytes()
        sha = hashlib.sha256(content).hexdigest()
        doc = next((d for d in documents if d["sha256"] == sha), None)
        if doc is None:
            doc = queue_document(employee.call, library["id"], path.name, content)
        doc = wait_for_index(employee.call, doc)
        baseline.append(
            {k: doc[k] for k in ["id", "filename", "sha256", "status", "chunk_count"]}
        )
        print("READY", path.name, flush=True)
    manifest["documents"] = baseline
    save(manifest)
    return library, baseline


def prepare_suppliers(root, buyer, library, documents, manifest):
    items = {}
    for key, sku, model, qty in [
        ("standard", "DEMO-PRN-STD-20261125", "DEMO-A4-COLOR-20261125", 30),
        ("limited", "DEMO-PRN-LIMIT-20261125", "DEMO-A4-COLOR-LIMITED-20261125", 6),
    ]:
        item = next(
            (r for r in root.all("/inventory/items", query=sku) if r["sku"] == sku),
            None,
        )
        if item is None:
            item = root.call(
                "POST",
                "/inventory/items",
                json={
                    "sku": sku,
                    "category": "DEMO打印机",
                    "model": model,
                    "available_qty": qty,
                    "reference_price": "3500.00",
                    "active": True,
                },
            )
        if item["category"] != "DEMO打印机":
            raise RuntimeError("Preserve altered demo item")
        items[key] = item
    manifest["inventory"] = {
        k: {"id": v["id"], "sku": v["sku"], "available_qty": v["available_qty"]}
        for k, v in items.items()
    }
    save(manifest)
    suppliers = {}
    for row in DATA["suppliers"]:
        doc = next(d for d in documents if d["filename"] == row["filename"])
        path = "/knowledge/documents/" + doc["id"] + "/supplier-extraction"
        job = buyer.call("POST", path)
        deadline = time.monotonic() + 300
        while job["status"] in {"PENDING", "RUNNING"} and time.monotonic() < deadline:
            time.sleep(1)
            job = buyer.call("GET", path)
        if job["status"] != "READY":
            raise RuntimeError("Extraction not ready: " + row["name"])
        matches = [
            d for d in job["drafts"] if d["proposed"]["name"].strip() == row["name"]
        ]
        if len(matches) != 1:
            raise RuntimeError(
                "Expected one exact fictional source identity: " + str(job)
            )
        draft = matches[0]
        if draft["status"] == "PENDING":
            existing = next(
                (s for s in root.all("/suppliers") if s["name"] == row["name"]), None
            )
            if existing and not existing["demo_data"]:
                raise RuntimeError("Never reuse a real supplier for fictional fixtures")
            body = {
                "version": draft["version"],
                "action": "LINK" if existing else "CREATE",
                "supplier_id": existing["id"] if existing else None,
                "profile": {
                    "name": row["name"],
                    "contact": "演示联系人" + row["code"],
                    "categories": ["DEMO打印机"],
                    "notes": DATA["tag"] + "，虚构夹具，非真实工商核验",
                },
                "demo_data": True,
                "confirmed_identity": True,
                "review_comment": DATA["tag"]
                + " 固定演示夹具按来源文件逐项核对，不代表真实商业凭证",
                "quote": {
                    "inventory_item_id": items[row["item"]]["id"],
                    "unit_price": row["price"],
                    "currency": "CNY",
                    "available_qty": row["qty"],
                    "specification": items[row["item"]]["model"]
                    + " 彩色A4双面网络一体机",
                    "terms": f"含税含运费安装培训，{row['days']}个工作日交付，{row['warranty']}年保修；仅模拟、不付款",
                    "quoted_at": "2026-11-24T00:00:00Z",
                    "valid_until": None,
                    "confirmed": True,
                },
            }
            buyer.call(
                "POST", "/supplier-dossiers/" + draft["id"] + "/confirm", json=body
            )
            draft = buyer.call("GET", "/supplier-dossiers/" + draft["id"])
        if draft["status"] != "CONFIRMED":
            raise RuntimeError("Preserve existing human review state")
        suppliers[row["code"]] = {
            "name": row["name"],
            "supplier_id": draft["supplier_id"],
            "quote_id": draft["quote_id"],
            "dossier_id": draft["id"],
            "price": row["price"],
            "available_qty": row["qty"],
        }
        print("CONFIRMED", row["code"], row["name"], flush=True)
    manifest["suppliers"] = suppliers
    save(manifest)


def prepare_case(
    employee, manager, finance, library, code, title, approve_count, manifest
):
    record = manifest.setdefault("cases", {}).get(code)
    if record and record.get("prepared"):
        print("PRESERVE", title, flush=True)
        return
    sessions = employee.all("/chat/sessions")
    chat = next((r for r in sessions if r["title"] == title), None)
    if chat is None:
        chat = employee.call(
            "POST",
            "/chat/sessions",
            json={
                "title": title,
                "knowledge_category_id": library["category_id"],
                "knowledge_collection_ids": [library["id"]],
            },
        )
    record = record or {"session_id": chat["id"], "title": title}
    manifest["cases"][code] = record
    save(manifest)
    if code == "01":
        record["prepared"] = True
        save(manifest)
        return
    linked = employee.call("GET", f"/chat/sessions/{chat['id']}/procurements")
    if linked:
        pid = linked[0]["id"]
    else:
        messages = employee.all(f"/chat/sessions/{chat['id']}/messages")
        assistant = next(
            (r for r in reversed(messages) if r["sender"] == "ASSISTANT"), None
        )
        if assistant is None:
            turn = employee.call(
                "POST",
                f"/chat/sessions/{chat['id']}/messages",
                json={"content": DATA["input"]},
            )
            assistant = turn["assistant_message"]
        confirmed = employee.call(
            "POST",
            f"/chat/messages/{assistant['id']}/confirm-intent",
            json={
                "intent": {
                    **DATA["intent"],
                    "notes": DATA["intent"]["notes"] + "；" + title,
                }
            },
        )
        pid = confirmed["purchase_request_id"]
    record["request_id"] = pid
    save(manifest)
    purchase = employee.call("GET", "/procurements/" + pid)
    report = wait_report(employee, pid)
    if purchase["status"] == "DRAFT" and purchase["title"] != title:
        purchase = employee.call(
            "PATCH",
            "/procurements/" + pid,
            json={"version": purchase["version"], "title": title},
        )
        employee.call(
            "POST",
            f"/procurements/{pid}/analyses",
            json={"version": purchase["version"]},
        )
        report = wait_report(employee, pid)
    review = report["report"]["facts"]["supplier_review"]
    shortlisted = [r for r in review["ranking"] if r["shortlisted"]]
    if (
        review["supplier_count"] != 5
        or len(shortlisted) != 3
        or not all(r["executable"] for r in shortlisted)
    ):
        raise RuntimeError(
            "Expected five companies and three executable shortlisted suppliers: "
            + str(review)
        )
    if report["report"]["facts"]["blockers"]:
        raise RuntimeError("Demo report contains blockers")
    record["report_id"] = report["id"]
    record["supplier_scores"] = [
        {
            "name": r["name"],
            "score": r.get("total_score", r.get("score")),
            "shortlisted": r["shortlisted"],
            "selection_reason": r["selection_reason"],
        }
        for r in review["ranking"]
    ]
    save(manifest)
    if code != "02":
        if purchase["status"] == "DRAFT":
            preview = employee.call("GET", f"/procurements/{pid}/approval-preview")
            if [s["assignee_username"] for s in preview["stages"]] != [
                "demo_manager",
                "demo_finance",
            ]:
                raise RuntimeError("Unexpected routing")
            employee.call(
                "POST",
                f"/procurements/{pid}/submit",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"version": purchase["version"], "report_id": report["id"]},
            )
        purchase = employee.call("GET", "/procurements/" + pid)
        tasks = purchase["approval_tasks"]
        record["task_ids"] = [t["id"] for t in tasks]
        save(manifest)
        for index, actor in enumerate([manager, finance][:approve_count]):
            task = tasks[index]
            if task["status"] == "APPROVED":
                continue
            actor.call(
                "POST",
                f"/approvals/tasks/{task['id']}/decision",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={
                    "action": "APPROVE",
                    "comment": DATA["tag"] + " 固定演示阶段准备，已按虚构需求核对",
                },
            )
    purchase = employee.call("GET", "/procurements/" + pid)
    record.update(status=purchase["status"], version=purchase["version"], prepared=True)
    save(manifest)
    print("PREPARED", title, purchase["status"], flush=True)


def main():
    Client("superadmin")  # Guard the HTTP target before any write.
    manifest = (
        json.loads(MANIFEST.read_text())
        if MANIFEST.exists()
        else {
            "tag": DATA["tag"],
            "test_only": True,
            "frontend": "http://127.0.0.1:5173",
            "cases": {},
        }
    )
    manifest["directory"] = seed_directory()
    save(manifest)
    root, employee, manager, finance, buyer = [
        Client(n)
        for n in [
            "superadmin",
            "demo_employee",
            "demo_manager",
            "demo_finance",
            "demo_procurement",
        ]
    ]
    library, documents = prepare_library(employee, manifest)
    prepare_suppliers(root, buyer, library, documents, manifest)
    for code, title, count in [
        ("01", "DEMO 01 现场从零发起采购", 0),
        ("02", "DEMO 02 报告已生成·待提交", 0),
        ("03", "DEMO 03 直属领导待审批", 0),
        ("04", "DEMO 04 财务待审批", 1),
        ("05", "DEMO 05 已通过·待采购部查收", 2),
    ]:
        prepare_case(employee, manager, finance, library, code, title, count, manifest)
    copies = buyer.all("/procurement-copies")
    record = next(
        c for c in copies if c["request_id"] == manifest["cases"]["05"]["request_id"]
    )
    manifest["buyer_unread_copy_id"] = record["id"]
    manifest["live_upload_file"] = str(
        (PACK / "live_upload/09_现场上传_需求补充说明.md").relative_to(ROOT)
    )
    save(manifest)
    print("Demo ready at http://127.0.0.1:5173; manifest:", MANIFEST, flush=True)


if __name__ == "__main__":
    main()
