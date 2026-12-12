import asyncio
import hashlib
import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from unicodedata import normalize

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter
from typing_extensions import TypedDict

from app.analysis.risk_review import BACKGROUND_LABELS
from app.core.config import settings
from app.models.procurement import Supplier

logger = logging.getLogger(__name__)
DEFAULT_FIXTURE = Path(__file__).with_name("fixtures") / "supplier_background_demo.json"
SEED_FIXTURE = DEFAULT_FIXTURE.with_name("supplier_background_seed_demo.json")
ACTIVE_OPERATING_STATUSES = {"存续", "存续(在营、开业、在册)", "在业", "在营", "开业", "在册"}


class FixtureField(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reference: str = Field(min_length=1, max_length=160)
    excerpt: str = Field(min_length=1, max_length=600)
    valid_until: date | None = None


class FixtureRegistration(FixtureField):
    operating_status: str | None = Field(default=None, min_length=1, max_length=100)


class FixtureFields(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="forbid")

    registration: FixtureRegistration
    qualifications: FixtureField
    performance: FixtureField
    legal_risks: FixtureField


class FixtureRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observed_at: AwareDatetime
    fields: FixtureFields


FIXTURE_SCHEMA = TypeAdapter(dict[str, FixtureRecord])


async def load_background_fixture(
    path: Path | None = None,
) -> tuple[str, dict[str, FixtureRecord] | None]:
    path = path or Path(settings.supplier_background_fixture_path or DEFAULT_FIXTURE)
    try:
        content = await asyncio.to_thread(path.read_bytes)
        return path.name, FIXTURE_SCHEMA.validate_json(content)
    except (OSError, ValueError) as exc:
        logger.warning(
            "supplier_background.fixture_unavailable", extra={"error_type": type(exc).__name__}
        )
        return path.name, None


async def background_fixture_signature() -> str | None:
    path = Path(settings.supplier_background_fixture_path or DEFAULT_FIXTURE)
    try:
        return hashlib.sha256(await asyncio.to_thread(path.read_bytes)).hexdigest()
    except OSError:
        return None


def fixture_evidence(
    record: FixtureRecord, filename: str, supplier_name: str, source_id: str, now: datetime
) -> tuple[dict, dict]:
    """Normalize the file response into the same snapshot used for risk and report evidence."""
    today = now.astimezone(record.observed_at.tzinfo).date()
    observed_at = record.observed_at.isoformat()
    stale = record.observed_at > now or (now - record.observed_at).days > 365
    registration = record.fields.get("registration")
    operating_status = registration.operating_status if registration else None
    missing = [key for key in BACKGROUND_LABELS if key not in record.fields]
    expired = [
        key
        for key, value in record.fields.items()
        if value.valid_until is not None and value.valid_until < today
    ]
    field_sources = {}
    sources = {}
    for key, value in record.fields.items():
        sid = f"{source_id}:{key}"
        field_sources[key] = sid
        validity = f" 有效期至 {value.valid_until}。" if value.valid_until else ""
        sources[sid] = {
            "kind": "SUPPLIER_BACKGROUND_FIXTURE",
            "reference": f"{BACKGROUND_LABELS[key]} · {filename} / {value.reference}",
            "supplier_name": supplier_name,
            "observed_at": observed_at,
            "verification": "SIMULATED",
            **({"valid_until": value.valid_until.isoformat()} if value.valid_until else {}),
            "excerpt": f"演练数据。{value.excerpt}{validity}"
            + (" 已过期。" if key in expired else ""),
        }
        if key == "registration" and operating_status:
            sources[sid]["operating_status"] = operating_status
            sources[sid]["excerpt"] += f" 模拟经营状态：{operating_status}。"
    summary = {
        "kind": "SUPPLIER_BACKGROUND_FIXTURE",
        "reference": f"背景调查文件挡板 · {filename}",
        "supplier_name": supplier_name,
        "observed_at": observed_at,
        "verification": "SIMULATED",
        "excerpt": f"演练数据。已取得 {len(field_sources)} 项模拟记录。"
        + (f"缺少{'、'.join(BACKGROUND_LABELS[key] for key in missing)}。" if missing else "")
        + ("采集日期已过期或不可用。" if stale else ""),
    }
    return {
        "verification": "SIMULATED",
        "missing_fields": missing,
        "stale": stale,
        "expired_fields": expired,
        "field_sources": field_sources,
        **({"operating_status": operating_status} if operating_status else {}),
    }, {source_id: summary, **sources}


def supplier_operating_status_issue(profile: dict | None) -> str | None:
    if not profile or not (status := profile.get("operating_status")) or status == "待核验":
        return "经营状态待核验，须确认企业处于存续状态"
    if profile["stale"] or profile["verification"] == "PENDING_VERIFICATION":
        return "经营状态缺少有效核验依据，须重新确认存续状态"
    if normalize("NFKC", status).strip() not in ACTIVE_OPERATING_STATUSES:
        prefix = "模拟经营状态" if profile["verification"] == "SIMULATED" else "经营状态"
        return f"{prefix}为{status}，不符合存续要求"
    return None


async def capture_supplier_background(
    supplier_rows: Sequence[Supplier], *, online: bool, now: datetime | None = None
) -> tuple[list[dict], dict, list[str]]:
    now = now or datetime.now(UTC)
    suppliers = []
    sources = {}
    warnings = []
    fixture_name, fixture = "", {}
    seed_name, seed_fixture = "", {}
    demo_names = {row.name for row in supplier_rows if row.demo_data and not row.background}
    if not online and demo_names:
        fixture_name, fixture = await load_background_fixture()
        if (
            fixture is not None
            and not settings.supplier_background_fixture_path
            and demo_names - fixture.keys()
        ):
            seed_name, seed_fixture = await load_background_fixture(SEED_FIXTURE)
    for supplier in supplier_rows:
        source_id = f"supplier:{supplier.id}"
        background = supplier.background
        profile = {
            "id": str(supplier.id),
            "name": supplier.name,
            "active": supplier.active,
            "demo_data": supplier.demo_data,
            "background": background,
            "source": source_id,
        }
        use_fixture = not online and supplier.demo_data and not background
        selected_name, selected_fixture = fixture_name, fixture
        if seed_fixture and supplier.name in seed_fixture and supplier.name not in (fixture or {}):
            selected_name, selected_fixture = seed_name, seed_fixture
        if use_fixture and selected_fixture and (record := selected_fixture.get(supplier.name)):
            checks, evidence = fixture_evidence(
                record, selected_name, supplier.name, source_id, now
            )
            suppliers.append({**profile, **checks})
            sources.update(evidence)
            continue
        fixture_unavailable = use_fixture and fixture is None
        missing = [key for key in BACKGROUND_LABELS if not background or not background.get(key)]
        operating_status = (background or {}).get("operating_status")
        verified = bool(background and background.get("manually_verified"))
        stale = False
        if background:
            try:
                checked = datetime.fromisoformat(background["checked_at"])
                stale = checked > now or (now - checked).days > 365
            except (ValueError, KeyError, TypeError):
                stale = True
        if missing or not verified or stale:
            warnings.append(
                f"{supplier.name}：背景资料存在缺项、未经人工核验或已过期，需补充核验。"
            )
        suppliers.append(
            {
                **profile,
                "missing_fields": missing,
                "stale": stale,
                "verification": "MANUALLY_VERIFIED" if verified else "PENDING_VERIFICATION",
                **({"operating_status": operating_status} if operating_status else {}),
                **({"fixture_unavailable": True} if fixture_unavailable else {}),
            }
        )
        sources[source_id] = {
            "kind": "LOCAL_SUPPLIER_DOSSIER",
            "reference": (background or {}).get("source_reference", "供应商背景核验台账"),
            "supplier_name": supplier.name,
            "observed_at": (background or {}).get("checked_at"),
            "verification": "MANUAL" if verified else "UNVERIFIED",
            "missing_fields": missing,
            "stale": stale,
            **({"operating_status": operating_status} if operating_status else {}),
            "excerpt": (
                f"缺少{'、'.join(BACKGROUND_LABELS[key] for key in missing)}。"
                if missing
                else "背景字段已登记。"
            )
            + ("已有人工核验记录。" if verified else "尚无人工核验记录。")
            + ("核验日期已过期或不可用。" if stale else "")
            + ("本次无法读取背景调查文件挡板。" if fixture_unavailable else ""),
        }
        if operating_status:
            sources[source_id]["excerpt"] += f" 经营状态：{operating_status}。"
    return suppliers, sources, warnings
