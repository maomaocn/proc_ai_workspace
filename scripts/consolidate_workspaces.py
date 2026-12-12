"""One-off additive local merge. Backups, a dry run and UUID-reference rewriting are mandatory.

Run inside the existing application image with /backup mounted to a private host directory.
No SQL DELETE, schema replacement, database creation, or overwrite of existing target records.
"""

import argparse
import copy
import hashlib
import json
import os
import pickle
import re
import shutil
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

TARGET = os.environ.get(
    "CONSOLIDATE_TARGET_DSN",
    "postgresql://app:app@host.docker.internal:55432/enterprise_ai_agent_hub",
)
SOURCE = os.environ.get(
    "CONSOLIDATE_SOURCE_DSN", "postgresql://app:app@db:5432/procurement_flow_test"
)
BACKUP = Path("/backup")
UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
NATURAL = {
    "departments": [("name",)],
    "users": [("username",)],
    "permissions": [("code",)],
    "roles": [("code",)],
    "user_groups": [("code",)],
    "inventory_items": [("sku",)],
    "suppliers": [("name",)],
    "mcp_servers": [("name",)],
    "tool_policies": [("tool_name",)],
    "menus": [("path",)],
    "knowledge_categories": [("name", "parent_id", "created_by")],
    "knowledge_collections": [("created_by", "name")],
    "supplier_quotes": [("supplier_id", "inventory_item_id", "quoted_at")],
    "user_group_members": [("group_id", "user_id")],
    "user_permissions": [("user_id", "permission_id", "grantor_id")],
    "knowledge_acl": [
        ("collection_id", "principal_type", "principal_id", "permission")
    ],
    "knowledge_documents": [("collection_id", "sha256")],
    "knowledge_chunks": [("document_id", "chunk_index"), ("vector_id",)],
    "purchase_candidates": [("request_id", "source_quote_id")],
    "procurement_copies": [("request_id", "recipient_id")],
    "approval_rules": [
        (
            "department_id",
            "assignee_id",
            "min_amount",
            "max_amount",
            "stage",
            "approver_role",
            "active",
        )
    ],
}
ALWAYS_RESERVED = {
    "users",
    "departments",
    "permissions",
    "roles",
    "user_groups",
    "inventory_items",
    "suppliers",
    "mcp_servers",
    "tool_policies",
    "supplier_quotes",
}
PRIORITY = [
    "departments",
    "permissions",
    "roles",
    "users",
    "inventory_items",
    "suppliers",
    "mcp_servers",
    "tool_policies",
    "user_groups",
    "menus",
    "approval_rules",
    "knowledge_categories",
    "knowledge_collections",
    "knowledge_documents",
    "knowledge_chunks",
    "supplier_quotes",
]


def guard():
    if (
        urlparse(TARGET).path != "/enterprise_ai_agent_hub"
        or urlparse(SOURCE).path != "/procurement_flow_test"
    ):
        raise RuntimeError("Unexpected source/target database; refusing consolidation")
    if (
        urlparse(TARGET).hostname
        not in {"localhost", "127.0.0.1", "host.docker.internal"}
        or urlparse(SOURCE).hostname != "db"
    ):
        raise RuntimeError("Only the identified local Docker databases are allowed")


def snapshot(dsn):
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        names = [
            r["tablename"]
            for r in db.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
            )
        ]
        result = {}
        for name in names:
            columns = list(
                db.execute(
                    "SELECT a.attname AS name,t.typname AS type FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid WHERE a.attrelid=%s::regclass AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                    (name,),
                )
            )
            pk = [
                r["name"]
                for r in db.execute(
                    "SELECT a.attname AS name FROM pg_index i CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum,n) JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum WHERE i.indrelid=%s::regclass AND i.indisprimary ORDER BY k.n",
                    (name,),
                )
            ]
            refs = [
                r["name"]
                for r in db.execute(
                    "SELECT DISTINCT rt.relname AS name FROM pg_constraint c JOIN pg_class rt ON rt.oid=c.confrelid WHERE c.conrelid=%s::regclass AND c.contype='f'",
                    (name,),
                )
                if r["name"] != name
            ]
            rows = [
                dict(r)
                for r in db.execute(
                    sql.SQL("SELECT * FROM {}").format(sql.Identifier(name))
                )
            ]
            result[name] = {"columns": columns, "pk": pk, "refs": refs, "rows": rows}
        return result


def serialize_private(name, value):
    path = BACKUP / name
    with path.open("wb") as f:
        pickle.dump(value, f, pickle.HIGHEST_PROTOCOL)
    path.chmod(0o600)


def rewrite(value, mapping):
    if isinstance(value, uuid.UUID):
        return uuid.UUID(mapping.get(str(value), str(value)))
    if isinstance(value, str):
        return UUID_PATTERN.sub(lambda m: mapping.get(m[0].lower(), m[0]), value)
    if isinstance(value, list):
        return [rewrite(v, mapping) for v in value]
    if isinstance(value, tuple):
        return tuple(rewrite(v, mapping) for v in value)
    if isinstance(value, dict):
        return {rewrite(k, mapping): rewrite(v, mapping) for k, v in value.items()}
    if isinstance(value, (bytes, memoryview)):
        data = bytes(value)
        replacements = {}
        for old, new in mapping.items():
            if old == new:
                continue
            replacements[old.encode()] = new.encode()
            replacements[uuid.UUID(old).hex.encode()] = uuid.UUID(new).hex.encode()
            replacements[uuid.UUID(old).bytes] = uuid.UUID(new).bytes
        if replacements:
            pattern = re.compile(
                b"|".join(
                    re.escape(k) for k in sorted(replacements, key=len, reverse=True)
                )
            )
            return pattern.sub(lambda m: replacements[m[0]], data)
        return data
    return value


def pk_key(row, columns):
    return tuple(row[c] for c in columns)


def make_plan(main, source):
    if set(main) != set(source):
        raise RuntimeError("Schemas differ")
    for t in main:
        if main[t]["columns"] != source[t]["columns"]:
            raise RuntimeError("Column mismatch: " + t)
    mapping = {}
    overrides = {}
    merged_ids = {}
    order = PRIORITY + [t for t in source if t not in PRIORITY]
    source_doc_counts = defaultdict(int)
    for row in source["knowledge_documents"]["rows"]:
        source_doc_counts[row["collection_id"]] += 1
    # Resolve shared stable IDs, semantic identities and dependent reference keys before inserts.
    for _ in range(8):
        changed = False
        decisions = {}
        for table in order:
            target_rows = main[table]["rows"]
            pks = main[table]["pk"]
            by_pk = {pk_key(row, pks): row for row in target_rows}
            indexes = []
            for fields in NATURAL.get(table, []):
                idx = {}
                for row in target_rows:
                    if table not in ALWAYS_RESERVED and row.get("is_delete"):
                        continue
                    key = tuple(row[f] for f in fields)
                    if table == "menus" and key == (None,):
                        continue
                    idx[key] = row
                indexes.append((fields, idx))
            for original in source[table]["rows"]:
                row = rewrite(copy.deepcopy(original), mapping)
                key = (table, pk_key(original, pks))
                row.update(overrides.get(key, {}))
                match = by_pk.get(pk_key(row, pks))
                if match is None and not (
                    row.get("is_delete") and table not in ALWAYS_RESERVED
                ):
                    for fields, index in indexes:
                        match = index.get(tuple(row[f] for f in fields))
                        if match is not None:
                            break
                # Keep separately-owned/publication histories separate instead of publishing a
                # private target library. Name the imported copy, retaining all source document IDs.
                if (
                    table == "knowledge_collections"
                    and match
                    and match["id"] != row["id"]
                ):
                    safe_empty_default = (
                        original["name"] == "企业采购制度"
                        and source_doc_counts[original["id"]] == 0
                        and match["visibility"] == row["visibility"]
                    )
                    if not safe_empty_default:
                        imported_name = original["name"][:104] + "（合并导入）"
                        overrides[key] = {"name": imported_name}
                        row["name"] = imported_name
                        match = next(
                            (
                                r
                                for r in target_rows
                                if r["created_by"] == row["created_by"]
                                and r["name"] == imported_name
                                and not r.get("is_delete")
                            ),
                            None,
                        )
                if match is not None:
                    decisions[key] = match
                    if (
                        "id" in row
                        and isinstance(row["id"], uuid.UUID)
                        and row["id"] != match["id"]
                    ):
                        old = str(original["id"])
                        new = str(match["id"])
                        if mapping.get(old) != new:
                            mapping[old] = new
                            changed = True
        merged_ids = decisions
        if not changed:
            break
    else:
        raise RuntimeError("Identity resolution failed to stabilize")
    inserts = {}
    coverage = {}
    for table in order:
        inserts[table] = []
        pks = main[table]["pk"]
        planned = {pk_key(r, pks): r for r in main[table]["rows"]}
        for original in source[table]["rows"]:
            key = (table, pk_key(original, pks))
            row = rewrite(copy.deepcopy(original), mapping)
            row.update(overrides.get(key, {}))
            if key in merged_ids:
                continue
            if pk_key(row, pks) in planned:
                continue
            if table == "remember_sessions":
                row["revoked_at"] = row.get("revoked_at") or datetime.now(UTC)
            inserts[table].append(row)
            planned[pk_key(row, pks)] = row
        coverage[table] = {
            "target_before": len(main[table]["rows"]),
            "source_rows": len(source[table]["rows"]),
            "insert_rows": len(inserts[table]),
            "canonical_or_existing": len(source[table]["rows"]) - len(inserts[table]),
        }
    plan = {
        "mapping": mapping,
        "overrides": overrides,
        "inserts": inserts,
        "coverage": coverage,
    }
    return plan


def insertion_order(schema):
    pending = set(schema)
    done = set()
    result = []
    while pending:
        ready = sorted(t for t in pending if set(schema[t]["refs"]) <= done)
        if not ready:
            raise RuntimeError("Unresolved foreign key cycle: " + str(sorted(pending)))
        for t in ready:
            result.append(t)
            done.add(t)
            pending.remove(t)
    return result


def apply_rows(main, plan, commit=False):
    with psycopg.connect(TARGET, row_factory=dict_row) as db:
        db.execute("SET lock_timeout='10s'")
        for table in insertion_order(main):
            rows = plan["inserts"][table]
            if not rows:
                continue
            cols = [c["name"] for c in main[table]["columns"]]
            json_columns = {
                c["name"]
                for c in main[table]["columns"]
                if c["type"] in {"json", "jsonb"}
            }
            statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
                sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, cols))
            )
            with db.cursor().copy(statement) as writer:
                for row in rows:
                    writer.write_row(
                        [
                            Jsonb(row[c])
                            if c in json_columns and row[c] is not None
                            else row[c]
                            for c in cols
                        ]
                    )
        # Every original target row is byte/type-equivalent: inserts never alter target values.
        validate_preservation(db, main)
        validate_source_coverage(db, main, plan)
        if commit:
            db.commit()
            print("Committed additive merge.", flush=True)
        else:
            db.rollback()
            print(
                "Dry run passed all constraints; transaction rolled back.", flush=True
            )


def validate_preservation(db, main):
    for table, info in main.items():
        rows = {
            pk_key(r, info["pk"]): dict(r)
            for r in db.execute(
                sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
            )
        }
        for old in info["rows"]:
            if rows.get(pk_key(old, info["pk"])) != old:
                raise RuntimeError("Original target record changed: " + table)


def validate_source_coverage(db, main, plan):
    for table in plan["inserts"]:
        pks = main[table]["pk"]
        keys = {
            pk_key(r, pks)
            for r in db.execute(
                sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
            )
        }
        for old in SOURCE_SNAPSHOT[table]["rows"]:
            row = rewrite(old, plan["mapping"])
            if pk_key(row, pks) not in keys:
                raise RuntimeError("Missing imported record: " + table)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def copy_files():
    report = {}
    for label, origin in [
        ("test", Path("/test_uploads")),
        ("native", Path("/native_uploads")),
    ]:
        copied = 0
        for path in origin.rglob("*"):
            if not path.is_file():
                continue
            dest = Path("/main_uploads") / path.relative_to(origin)
            if dest.exists():
                if sha(dest) != sha(path):
                    raise RuntimeError("Upload filename collision with different bytes")
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                copied += 1
        report[label] = copied
    print("File copies:", report, flush=True)
    return report


def copy_vectors(mapping):
    import chromadb
    from chromadb.config import Settings

    target = chromadb.PersistentClient(
        path="/main_chroma", settings=Settings(anonymized_telemetry=False)
    )
    counts = {}
    for label, path, old_prefix in [
        ("test", "/test_chroma", "procurement_flow_test"),
        ("native", "/native_chroma", "enterprise_ai_knowledge"),
    ]:
        temp = Path("/tmp") / ("consolidation_" + label + "_chroma")
        shutil.copytree(path, temp)
        source = chromadb.PersistentClient(
            path=str(temp), settings=Settings(anonymized_telemetry=False)
        )
        count = 0
        for entry in source.list_collections():
            name = entry.name if hasattr(entry, "name") else str(entry)
            if not name.startswith(old_prefix):
                continue
            newname = "enterprise_ai_knowledge" + name[len(old_prefix) :]
            collection = source.get_collection(name, embedding_function=None)
            dest = target.get_or_create_collection(
                newname, metadata=collection.metadata, embedding_function=None
            )
            for offset in range(0, collection.count(), 250):
                batch = collection.get(
                    limit=250,
                    offset=offset,
                    include=["embeddings", "documents", "metadatas"],
                )
                ids = [
                    rewrite(x, mapping) if label == "test" else x for x in batch["ids"]
                ]
                present = set(dest.get(ids=ids, include=[])["ids"])
                indexes = [i for i, key in enumerate(ids) if key not in present]
                if not indexes:
                    continue
                dest.upsert(
                    ids=[ids[i] for i in indexes],
                    embeddings=[batch["embeddings"][i].tolist() for i in indexes],
                    documents=[batch["documents"][i] for i in indexes],
                    metadatas=[
                        rewrite(batch["metadatas"][i], mapping)
                        if label == "test"
                        else batch["metadatas"][i]
                        for i in indexes
                    ],
                )
                count += len(indexes)
        counts[label] = count
    print("Vectors copied:", counts, flush=True)
    return counts


def main():
    global SOURCE_SNAPSHOT
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    guard()
    if not (BACKUP / "main.rows.pkl").exists():
        serialize_private("main.rows.pkl", snapshot(TARGET))
        serialize_private("test.rows.pkl", snapshot(SOURCE))
    main_snapshot = pickle.loads((BACKUP / "main.rows.pkl").read_bytes())
    SOURCE_SNAPSHOT = pickle.loads((BACKUP / "test.rows.pkl").read_bytes())
    plan = make_plan(main_snapshot, SOURCE_SNAPSHOT)
    serialize_private("merge.plan.pkl", plan)
    report = {
        "tables": plan["coverage"],
        "uuid_mappings": len(plan["mapping"]),
        "renamed_collections": [
            v["name"]
            for (table, _), v in plan["overrides"].items()
            if table == "knowledge_collections"
        ],
    }
    (BACKUP / "merge-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
    print(json.dumps(report, ensure_ascii=False), flush=True)
    apply_rows(main_snapshot, plan, commit=False)
    if args.apply:
        report["uploads_copied"] = copy_files()
        report["vectors_copied"] = copy_vectors(plan["mapping"])
        apply_rows(main_snapshot, plan, commit=True)
        (BACKUP / "merge-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )


if __name__ == "__main__":
    main()
