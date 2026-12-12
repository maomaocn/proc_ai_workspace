"""Import fictional knowledge files; seed and verify ONLY the isolated Procurement Flow TEST app."""

import argparse
import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

if __package__:
    from .knowledge_upload import queue_document, wait_for_index
else:
    from knowledge_upload import queue_document, wait_for_index

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "examples/procurement_flow_test_20261124"
DATA = json.loads((PACK / "dataset.json").read_text())


class Client:
    def __init__(self, base):
        self.http = httpx.Client(base_url=base.rstrip("/"), timeout=180)

    def call(self, method, endpoint, *, expected=(200, 201, 202, 204), **kwargs):
        response = self.http.request(method, "/api/v1" + endpoint, **kwargs)
        if response.status_code not in expected:
            raise RuntimeError(
                f"{method} {endpoint}: {response.status_code} {response.text[:700]}"
            )
        return response.json() if response.content else None

    def login(self, username):
        response = self.call(
            "POST",
            "/auth/login",
            json={"username": username, "password": "DemoPass123!", "remember": False},
        )
        self.http.headers["Authorization"] = "Bearer " + response["access_token"]
        return response["user"]

    def all(self, endpoint, **params):
        rows = []
        for page in range(1, 1000):
            result = self.call(
                "GET", endpoint, params={**params, "page": page, "page_size": 100}
            )
            rows.extend(result["items"])
            if len(rows) >= result["total"] or not result["items"]:
                return rows
        raise RuntimeError("Pagination did not terminate")


def knowledge(client, owner):
    categories = client.call("GET", "/knowledge/categories")
    office = next(
        row for row in categories if row["is_system"] and row["name"] == "办公用品类"
    )
    libraries = client.call("GET", "/knowledge/collections")
    library = next(
        (
            row
            for row in libraries
            if row["name"] == DATA["knowledge_collection_name"]
            and row["created_by"] == owner["id"]
        ),
        None,
    )
    if library is None:
        library = client.call(
            "POST",
            "/knowledge/collections",
            json={
                "name": DATA["knowledge_collection_name"],
                "category_id": office["id"],
                "visibility": "PRIVATE",
                "description": DATA["test_tag"]
                + "，8份虚构流程测试资料，非真实报价或采购。",
            },
        )
    documents = client.all("/knowledge/documents", collection_id=library["id"])
    for file in sorted((PACK / "knowledge").glob("*.md")):
        content = file.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        existing = next((row for row in documents if row["sha256"] == digest), None)
        if existing:
            existing.update(wait_for_index(client.call, existing))
            continue
        if library["visibility"] == "PUBLIC":
            raise RuntimeError(
                "Published test documents differ; keep existing history and create a new pack version"
            )
        document = queue_document(client.call, library["id"], file.name, content)
        document = wait_for_index(client.call, document)
        assert document["sha256"] == digest
        documents.append(document)
        print(f"Indexed {file.name}: {document['chunk_count']} chunks", flush=True)
    return library, documents


def seed_structured(admin):
    items = {}
    for row in DATA["items"]:
        matches = admin.all("/inventory/items", query=row["sku"])
        existing = next((item for item in matches if item["sku"] == row["sku"]), None)
        payload = {key: value for key, value in row.items() if key != "key"}
        items[row["key"]] = existing or admin.call(
            "POST", "/inventory/items", json=payload
        )
    suppliers = {}
    existing_suppliers = admin.all("/suppliers")
    for row in DATA["suppliers"]:
        supplier = next(
            (item for item in existing_suppliers if item["name"] == row["name"]), None
        )
        if supplier is None:
            supplier = admin.call(
                "POST",
                "/suppliers",
                json={"name": row["name"], "active": True, "demo_data": True},
            )
            supplier = admin.call(
                "PATCH",
                f"/suppliers/{supplier['id']}",
                json={"background": row["background"]},
            )
        assert supplier["demo_data"], "Fictional suppliers must remain DEMO"
        item = items[row["item_key"]]
        quotes = admin.all(
            "/supplier-quotes", supplier_id=supplier["id"], inventory_item_id=item["id"]
        )
        quote = next(
            (
                quote
                for quote in quotes
                if quote["source_type"] == "DEMO"
                and quote["unit_price"] == row["unit_price"]
            ),
            None,
        )
        if quote is None:
            quote = admin.call(
                "POST",
                "/supplier-quotes",
                json={
                    "supplier_id": supplier["id"],
                    "inventory_item_id": item["id"],
                    "unit_price": row["unit_price"],
                    "quoted_at": DATA["quoted_at"],
                    "source_type": "DEMO",
                },
            )
        suppliers[row["key"]] = {
            "supplier_id": supplier["id"],
            "quote_id": quote["id"],
            "unit_price": quote["unit_price"],
        }
    return items, suppliers


def wait_report(employee, purchase_id):
    deadline = time.monotonic() + 240
    previous = None
    while time.monotonic() < deadline:
        report = employee.call("GET", f"/procurements/{purchase_id}/analyses/latest")
        progress = (report["status"], report["current_agent"])
        if progress != previous:
            print("Analysis:", *progress, flush=True)
            previous = progress
        if report["status"] == "READY":
            return report
        if report["status"] == "FAILED":
            raise RuntimeError(f"Analysis failed: {report['error_code']}")
        time.sleep(1)
    raise RuntimeError("Analysis did not finish within 240 seconds")


def confirm_fixture_dossiers(admin, documents, suppliers):
    """Only the guarded TEST importer reviews its own known fictional fixture sources."""
    import re
    import unicodedata

    def key(value):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))

    by_name = {
        key(row["name"]): suppliers[row["key"]]["supplier_id"]
        for row in DATA["suppliers"]
    }
    for document in documents:
        endpoint = f"/knowledge/documents/{document['id']}/supplier-extraction"
        job = admin.call("POST", endpoint)
        deadline = time.monotonic() + 240
        while job["status"] in {"PENDING", "RUNNING"} and time.monotonic() < deadline:
            time.sleep(1)
            job = admin.call("GET", endpoint)
        assert job["status"] == "READY", (
            f"TEST extraction not ready: {document['filename']}"
        )
        for draft in job["drafts"]:
            if draft["status"] == "CONFIRMED":
                continue
            assert draft["status"] == "PENDING", (
                "Keep the existing human review; create a new test version instead"
            )
            matches = [
                name
                for name in by_name
                if key(draft["proposed"]["name"]) == name
                or re.fullmatch(
                    re.escape(name) + "[A-Z]", key(draft["proposed"]["name"])
                )
            ]
            assert len(matches) == 1 and draft["demo_data"], (
                "Only explicit known fictional fixture suppliers may be auto-reviewed"
            )
            supplier_id = by_name[matches[0]]
            canonical = next(
                row["name"]
                for row in DATA["suppliers"]
                if suppliers[row["key"]]["supplier_id"] == supplier_id
            )
            profile = {k: v for k, v in draft["proposed"].items() if k != "facts"}
            profile["name"] = canonical
            admin.call(
                "POST",
                f"/supplier-dossiers/{draft['id']}/confirm",
                json={
                    "version": draft["version"],
                    "action": "LINK",
                    "supplier_id": supplier_id,
                    "profile": profile,
                    "demo_data": True,
                    "confirmed_identity": True,
                    "review_comment": DATA["test_tag"]
                    + " 自动验收仅核对固定虚构夹具与其来源哈希",
                    "quote": None,
                },
            )


def verify_flow(employee, manager, finance, buyer, library, suppliers):
    chat = employee.call(
        "POST",
        "/chat/sessions",
        json={
            "title": "TEST 已验证：10台打印机完整闭环",
            "knowledge_category_id": library["category_id"],
            "knowledge_collection_ids": [library["id"]],
        },
    )
    turn = employee.call(
        "POST",
        f"/chat/sessions/{chat['id']}/messages",
        json={
            "content": "采购10台TEST打印机，每台3500元，用于TEST销售部新门店办公打印，仅本地测试。"
        },
    )
    endpoint = f"/chat/messages/{turn['assistant_message']['id']}/confirm-intent"
    intent = DATA["intent"]
    failed = employee.http.post(
        "/api/v1" + endpoint, json={"intent": {**intent, "purpose": None}}
    )
    assert failed.status_code == 422
    confirmation = employee.call("POST", endpoint, json={"intent": intent})
    purchase_id = confirmation["purchase_request_id"]
    repeat = employee.call("POST", endpoint, json={"intent": intent})
    assert (
        not repeat["purchase_request_created"]
        and repeat["purchase_request_id"] == purchase_id
    )
    report = wait_report(employee, purchase_id)
    facts = report["report"]["facts"]
    candidates = {row["supplier_id"]: row for row in facts["candidates"]}
    for code in DATA["expected_eligible"]:
        assert candidates[suppliers[code]["supplier_id"]]["eligible"], (
            f"{code} should be eligible"
        )
    for code in DATA["expected_ineligible"]:
        assert not candidates[suppliers[code]["supplier_id"]]["eligible"], (
            f"{code} should be excluded"
        )
    assert not facts["blockers"]
    assert library["id"] in facts["policy_collection_ids"]
    purchase = employee.call("GET", f"/procurements/{purchase_id}")
    submitted = employee.call(
        "POST",
        f"/procurements/{purchase_id}/submit",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={"version": purchase["version"], "report_id": report["id"]},
    )
    tasks = submitted["approval_tasks"]
    assert len(tasks) == 2
    own = employee.http.post(
        f"/api/v1/approvals/tasks/{tasks[0]['id']}/decision",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={"action": "APPROVE", "comment": "TEST不得自审"},
    )
    assert own.status_code == 403
    for actor, task, comment in (
        (manager, tasks[0], "TEST部门核对用途与数量通过"),
        (finance, tasks[1], "TEST财务核对预算通过"),
    ):
        actor.call(
            "POST",
            f"/approvals/tasks/{task['id']}/decision",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={"action": "APPROVE", "comment": comment},
        )
    purchase = employee.call("GET", f"/procurements/{purchase_id}")
    assert purchase["status"] == "APPROVED"
    denied = employee.http.post(
        f"/api/v1/procurements/{purchase_id}/fulfillment-transition",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={
            "target_status": "ORDERED",
            "version": purchase["version"],
            "note": "TEST越权应拒绝",
        },
    )
    assert denied.status_code == 403
    for target in ("ORDERED", "RECEIVED", "CLOSED"):
        step = buyer.call(
            "POST",
            f"/procurements/{purchase_id}/fulfillment-transition",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={
                "target_status": target,
                "version": purchase["version"],
                "note": DATA["test_tag"] + " 仅模拟 " + target,
            },
        )
        assert step["source"] == "DEMO"
        purchase["version"] = step["version"]
    final = employee.call("GET", f"/procurements/{purchase_id}")
    assert final["status"] == "CLOSED"
    assert (
        len(
            [
                row
                for row in final["audit_events"]
                if row["action"].startswith("FULFILLMENT_")
            ]
        )
        == 3
    )
    return {
        "session_id": chat["id"],
        "request_id": purchase_id,
        "report_id": report["id"],
        "status": final["status"],
        "candidate_eligibility": {
            code: candidates[supplier["supplier_id"]]["eligible"]
            for code, supplier in suppliers.items()
        },
        "approval_stages": 2,
        "self_approval_denied": True,
        "employee_fulfillment_denied": True,
        "report_source": report["report"]["provider"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--knowledge-only", action="store_true")
    parser.add_argument("--verify-flow", action="store_true")
    args = parser.parse_args()
    assert not (args.knowledge_only and args.verify_flow)
    if not args.knowledge_only:
        raise RuntimeError("旧独立TEST环境已合并；请使用 scripts/setup_procurement_demo.py 准备当前单库演示数据")
    employee = Client(args.api_base)
    if not args.knowledge_only:
        health = employee.http.get("/healthz").json()
        if (
            health.get("environment") != "test"
            or health.get("service") != "Procurement Flow TEST"
        ):
            raise RuntimeError(
                "Structured seeding is allowed only in the isolated Procurement Flow TEST app"
            )
    owner = employee.login("employee")
    library, documents = knowledge(employee, owner)
    receipt = {
        "test_tag": DATA["test_tag"],
        "api_base": args.api_base,
        "collection_id": library["id"],
        "documents": [
            {
                "id": row["id"],
                "filename": row["filename"],
                "sha256": row["sha256"],
                "chunk_count": row["chunk_count"],
                "status": row["status"],
            }
            for row in documents
        ],
    }
    if not args.knowledge_only:
        admin, manager, finance, buyer = [Client(args.api_base) for _ in range(4)]
        for client, username in (
            (admin, "admin"),
            (manager, "manager"),
            (finance, "approver"),
            (buyer, "procurement"),
        ):
            client.login(username)
        items, suppliers = seed_structured(admin)
        receipt.update(items=items, suppliers=suppliers)
        if library["visibility"] != "PUBLIC":
            publication = employee.call(
                "POST",
                f"/knowledge/collections/{library['id']}/publication",
                json={"reason": DATA["test_tag"] + " 独立测试资料，供测试审批人阅读"},
            )
            admin.call(
                "POST",
                f"/knowledge/publications/{publication['id']}/decision",
                json={
                    "action": "APPROVE",
                    "comment": "TEST虚构资料已核对，仅公开于独立演练环境",
                },
            )
        sessions = employee.all("/chat/sessions")
        starter = next(
            (
                row
                for row in sessions
                if row["title"] == "TEST 可从这里开始：10台打印机"
            ),
            None,
        )
        if starter is None:
            starter = employee.call(
                "POST",
                "/chat/sessions",
                json={
                    "title": "TEST 可从这里开始：10台打印机",
                    "knowledge_category_id": library["category_id"],
                    "knowledge_collection_ids": [library["id"]],
                },
            )
        receipt["starter_session_id"] = starter["id"]
        if args.verify_flow:
            confirm_fixture_dossiers(admin, documents, suppliers)
            receipt["verified_flow"] = verify_flow(
                employee, manager, finance, buyer, library, suppliers
            )
    receipt["finished_at"] = datetime.now(UTC).isoformat()
    destination = (
        ROOT
        / "output/test-data"
        / ("knowledge-import.json" if args.knowledge_only else "test-environment.json")
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "receipt": str(destination),
                "collection_id": library["id"],
                "documents": len(documents),
                "verified_flow": receipt.get("verified_flow"),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
