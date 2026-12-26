from datetime import UTC, datetime

from app.analysis.evidence import stage_evidence
from app.analysis.report_claims import apply_evidence_findings
from app.analysis.risk_review import build_risk_review
from app.analysis.supplier_background import capture_supplier_background
from app.core.config import settings
from app.models.procurement import Supplier
from app.schemas.analysis import AgentAssessment

NOW = datetime(2026, 12, 9, tzinfo=UTC)
DEMO004 = "DEMO004 轻纸舟办公设备有限公司（虚构）"
DEMO001 = "DEMO001 澄页通办公设备有限公司（虚构）"
DEMO007 = "DEMO007 栩墨汇办公设备有限公司（虚构）"


async def test_offline_background_cites_status_expired_certificate_and_missing_field():
    suppliers = [
        Supplier(id="4", name=DEMO004, active=True, demo_data=True),
        Supplier(id="1", name=DEMO001, active=True, demo_data=True),
        Supplier(id="7", name=DEMO007, active=True, demo_data=True),
    ]
    profiles, sources, warnings = await capture_supplier_background(
        suppliers, online=False, now=NOW
    )
    assert not warnings
    assert profiles[0]["expired_fields"] == ["qualifications"]
    assert profiles[1]["missing_fields"] == ["performance"]
    assert sources["supplier:4:qualifications"]["valid_until"] == "2026-11-30"
    assert sources["supplier:4:qualifications"]["verification"] == "SIMULATED"
    assert "supplier:1:performance" not in sources
    assert profiles[2]["active"] and profiles[2]["operating_status"] == "吊销"
    assert sources["supplier:7:registration"]["operating_status"] == "吊销"
    assert "模拟经营状态：吊销" in sources["supplier:7:registration"]["excerpt"]

    sources.update({f"quote:{p['id']}": {"kind": "DEMO_QUOTE"} for p in profiles})
    snapshot = {
        "policy": {"hits": [], "has_sufficient_evidence": True},
        "suppliers": profiles,
        "blockers": [],
        "warnings": warnings,
        "risk_floor": "MEDIUM",
        "sources": sources,
        "candidates": [
            {"id": p["id"], "source": f"quote:{p['id']}", "eligible": True} for p in profiles
        ],
        "supplier_review": {
            "ranking": [
                {
                    "name": p["name"],
                    "shortlisted": True,
                    "linked_supplier_id": p["id"],
                    "candidate_ids": [p["id"]],
                    "evidence_ids": [],
                }
                for p in profiles
            ]
        },
    }
    review = snapshot["risk_review"] = build_risk_review(snapshot)
    assert review["level"] == "MEDIUM"
    assert "资质认证已过期" in review["items"][0]["detail"]
    assert "supplier:4:qualifications" in review["items"][0]["evidence_ids"]
    assert "演练资料缺少履约记录" in review["items"][1]["detail"]
    assert "supplier:1" in review["items"][1]["evidence_ids"]
    assert "模拟经营状态为吊销" in review["items"][2]["detail"]
    assert "supplier:7:registration" in review["items"][2]["evidence_ids"]

    context = stage_evidence("supplier_agent", snapshot, {})
    assessment = AgentAssessment(
        summary="供应商调查",
        findings=[],
        concerns=[],
        evidence_ids=["supplier:4"],
        risk_level="MEDIUM",
    )
    apply_evidence_findings("supplier_agent", assessment, context)
    assert "已从文件挡板读取 3 家" in assessment.findings[-1]
    assert all(
        set(profile["field_sources"].values()).issubset(assessment.evidence_ids)
        for profile in profiles
    )


async def test_fixture_uses_exact_name_and_never_applies_to_real_or_online_supplier():
    real = Supplier(id="1", name=DEMO004, active=True, demo_data=False)
    demo = Supplier(id="2", name=DEMO004, active=True, demo_data=True)
    different = Supplier(id="3", name=f"{DEMO004}分公司", active=True, demo_data=True)
    for supplier, online in [(real, False), (demo, True), (different, False)]:
        profiles, sources, _ = await capture_supplier_background([supplier], online=online, now=NOW)
        assert profiles[0]["verification"] == "PENDING_VERIFICATION"
        assert len(sources) == 1
        assert sources[profiles[0]["source"]]["kind"] == "LOCAL_SUPPLIER_DOSSIER"


async def test_invalid_fixture_stays_pending(monkeypatch, tmp_path):
    path = tmp_path / "fixture.json"
    path.write_text('{"invalid": true}', encoding="utf-8")
    monkeypatch.setattr(settings, "supplier_background_fixture_path", str(path))
    supplier = Supplier(id="4", name=DEMO004, active=True, demo_data=True)
    profiles, sources, _ = await capture_supplier_background([supplier], online=False, now=NOW)
    assert profiles[0]["fixture_unavailable"]
    assert profiles[0]["verification"] == "PENDING_VERIFICATION"
    assert "无法读取背景调查文件挡板" in sources["supplier:4"]["excerpt"]
