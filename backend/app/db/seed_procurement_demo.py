"""Prepare fictional demo identities only in the explicitly enabled local workspace."""

import asyncio
import json
import uuid
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import select

from app.core.config import settings
from app.core.rbac_catalog import BASE
from app.core.security import hash_password
from app.db.seed import DEMO_PASSWORD
from app.db.session import SessionFactory
from app.models.approval import ApprovalRule, AuditEvent
from app.models.identity import Department, User
from app.models.rbac import GroupMember, GroupPermission, Permission, UserGroup
from app.services.access import load_access

NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "eah/procurement-demo/20261125")
ACTORS = {
    "demo_employee": ("张晨 · 演示申请人", "演示研发部", BASE),
    "demo_manager": ("李明 · 演示直属领导", "演示研发部", BASE | {"approval:use"}),
    "demo_finance": ("王敏 · 演示财务", "财务部", BASE | {"approval:use"}),
    "demo_procurement": (
        "赵洁 · 演示采购员",
        "采购部",
        BASE | {"supplier:view", "supplier:manage", "procurement:fulfill", "procurement:copy:view"},
    ),
    "demo_observer": ("周宁 · 演示无关员工", "演示研发部", BASE),
}


async def prepare():
    database_name = urlparse(settings.database_url).path
    allowed = (
        settings.app_env == "local"
        and database_name == "/enterprise_ai_agent_hub"
        and settings.procurement_demo_enabled
    )
    if not allowed:
        raise RuntimeError(
            "Refusing fixture writes outside the explicitly enabled local single workspace"
        )
    async with SessionFactory() as db:
        root = await db.scalar(
            select(User).where(
                User.username == "superadmin",
                User.account_type == "super_admin",
                User.is_active.is_(True),
            )
        )
        if root is None:
            raise RuntimeError("An enabled superadmin is required")
        people = {}
        created = []
        groups = []
        for username, (name, department_name, codes) in ACTORS.items():
            identifier = uuid.uuid5(NAMESPACE, username)
            user = await db.scalar(
                select(User)
                .where(User.username == username)
                .execution_options(include_deleted=True)
            )
            department = await db.scalar(
                select(Department).where(Department.name == department_name)
            )
            if department is None:
                department = Department(name=department_name)
                db.add(department)
                await db.flush()
            is_new = user is None
            if is_new:
                user = User(
                    id=identifier,
                    username=username,
                    nickname=name,
                    password_hash=hash_password(DEMO_PASSWORD),
                    department_id=department.id,
                    account_type="employee",
                    role_assignments=[],
                )
                db.add(user)
                await db.flush()
                created.append(username)
            if (
                user.id != identifier
                or user.is_delete
                or not user.is_active
                or user.department_id != department.id
            ):
                raise RuntimeError(f"Preserve the existing modified/reserved account: {username}")
            people[username] = user
            group_id = uuid.uuid5(NAMESPACE, username + "/group")
            group = await db.scalar(
                select(UserGroup)
                .where(UserGroup.id == group_id)
                .execution_options(include_deleted=True)
            )
            if group is None:
                group = UserGroup(
                    id=group_id,
                    code=username + "_20261125",
                    name=name + "权限组",
                    description="TEST 固定演示数据，仅供独立环境",
                    created_by=root.id,
                )
                db.add(group)
                await db.flush()
                ids = (
                    await db.scalars(select(Permission.id).where(Permission.code.in_(codes)))
                ).all()
                if len(ids) != len(codes):
                    raise RuntimeError("Missing implemented permission catalog")
                db.add_all(
                    GroupPermission(group_id=group.id, permission_id=pid, grantor_id=root.id)
                    for pid in ids
                )
            elif group.is_delete or not group.active:
                raise RuntimeError("Do not resurrect a removed/disabled demo group")
            membership = await db.scalar(
                select(GroupMember).where(
                    GroupMember.user_id == user.id, GroupMember.group_id == group.id
                )
            )
            if membership is None:
                if not is_new:
                    raise RuntimeError("Do not silently restore removed demo membership")
                db.add(GroupMember(group_id=group.id, user_id=user.id, added_by=root.id))
            groups.append(str(group.id))
        employee, manager, finance = [
            people[n] for n in ("demo_employee", "demo_manager", "demo_finance")
        ]
        if "demo_employee" in created:
            employee.manager_id = manager.id
        if employee.manager_id != manager.id:
            raise RuntimeError(
                "The demo reporting line was modified; preserve it for explicit review"
            )
        for stage, assignee in [(1, manager), (2, finance)]:
            rule = await db.scalar(
                select(ApprovalRule).where(
                    ApprovalRule.department_id == employee.department_id,
                    ApprovalRule.stage == stage,
                )
            )
            if rule is None:
                db.add(
                    ApprovalRule(
                        department_id=employee.department_id,
                        assignee_id=assignee.id,
                        stage=stage,
                        min_amount=Decimal("0.00"),
                        max_amount=None,
                        approver_role="APPROVER",
                        active=True,
                    )
                )
            elif (
                not rule.active
                or rule.assignee_id != assignee.id
                or rule.min_amount != 0
                or rule.max_amount is not None
            ):
                raise RuntimeError("Preserve customized demo department approval rules")
        await db.flush()
        for username, user in people.items():
            await load_access(db, user)
            if not ACTORS[username][2] <= set(user.permissions):
                raise RuntimeError("Demo group permissions changed; no silent re-grant")
        if created:
            db.add(
                AuditEvent(
                    actor_id=root.id,
                    action="DEMO_FIXTURE_PREPARED",
                    resource_type="DEMO_DATASET",
                    resource_id=NAMESPACE,
                    after_json={"created_users": created, "source": "TEST", "group_ids": groups},
                    request_id=uuid.uuid4(),
                )
            )
        await db.commit()
        return {
            "test_only": True,
            "users": {
                n: {
                    "id": str(u.id),
                    "nickname": u.nickname,
                    "department_id": str(u.department_id),
                    "manager_id": str(u.manager_id) if u.manager_id else None,
                }
                for n, u in people.items()
            },
            "created_users": created,
        }


async def grant_library(identifier):
    from app.models.knowledge import KnowledgeACL, KnowledgeCollection

    await prepare()  # Applies the same database guard and never resurrects removed rights.
    async with SessionFactory() as db:
        library = await db.scalar(
            select(KnowledgeCollection).where(KnowledgeCollection.id == identifier)
        )
        owner = await db.scalar(select(User).where(User.username == "demo_employee"))
        root = await db.scalar(select(User).where(User.username == "superadmin"))
        if (
            library is None
            or library.created_by != owner.id
            or library.name != "DEMO 全流程采购演示资料 20261125"
        ):
            raise RuntimeError(
                "Only the exact demo employee's own fictional library can receive fixture ACLs"
            )
        added = []
        for name in ["demo_manager", "demo_finance", "demo_procurement"]:
            user = await db.scalar(select(User).where(User.username == name))
            existing = await db.scalar(
                select(KnowledgeACL)
                .where(
                    KnowledgeACL.collection_id == identifier,
                    KnowledgeACL.principal_type == "USER",
                    KnowledgeACL.principal_id == str(user.id),
                )
                .execution_options(include_deleted=True)
            )
            if existing is not None:
                if existing.is_delete or existing.permission != "READ":
                    raise RuntimeError("Preserve changed demo source access")
                continue
            db.add(
                KnowledgeACL(
                    collection_id=identifier,
                    principal_type="USER",
                    principal_id=str(user.id),
                    permission="READ",
                )
            )
            added.append(name)
        if added:
            db.add(
                AuditEvent(
                    actor_id=root.id,
                    action="DEMO_SOURCE_READ_GRANTED",
                    resource_type="KNOWLEDGE_COLLECTION",
                    resource_id=identifier,
                    after_json={"read_users": added, "source": "TEST"},
                    request_id=uuid.uuid4(),
                )
            )
        await db.commit()
        return {
            "collection_id": str(identifier),
            "read_users": ["demo_manager", "demo_finance", "demo_procurement"],
            "added": added,
        }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--grant-library", type=uuid.UUID)
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(grant_library(args.grant_library) if args.grant_library else prepare()),
            ensure_ascii=False,
        )
    )
