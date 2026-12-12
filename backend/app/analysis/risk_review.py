QUOTE_CHECK = "analysis:quote-check"
POLICY_CHECK = "analysis:policy-check"

BACKGROUND_LABELS = {
    "registration": "工商登记",
    "qualifications": "资质认证",
    "performance": "履约记录",
    "legal_risks": "司法风险",
}


def shortlisted_quotes(snapshot):
    candidates = {candidate["id"]: candidate for candidate in snapshot["candidates"]}
    for supplier in snapshot.get("supplier_review", {}).get("ranking", []):
        if not supplier["shortlisted"]:
            continue
        quotes = [candidates[cid] for cid in supplier["candidate_ids"] if cid in candidates]
        chosen = next(
            (quote for quote in quotes if quote["eligible"]), quotes[0] if quotes else None
        )
        yield supplier, chosen


def build_risk_review(snapshot):
    sources = snapshot["sources"]
    eligible = [candidate for candidate in snapshot["candidates"] if candidate["eligible"]]
    blockers = snapshot["blockers"]
    knowledge_approval = snapshot.get("approval_basis") == "KNOWLEDGE"
    knowledge_quotes = {quote["supplier"]: quote for quote in snapshot.get("knowledge_quotes", [])}
    sources[QUOTE_CHECK] = {
        "kind": "PROCUREMENT_CHECK",
        "reference": "本次知识库报价核对记录" if knowledge_approval else "本次报价校验记录",
        "excerpt": (
            f"已核对 {len(knowledge_quotes)} 家供应商的知识库报价，"
            f"{snapshot['approval_quote_count']} 家正式入围供应商符合报批条件。"
            if knowledge_approval
            else (
                f"已校验 {len(snapshot['candidates'])} 条登记报价，"
                f"{len(eligible)} 条符合提交条件，{len(blockers)} 项阻断。"
            )
        ),
        "eligible_quote_ids": [candidate["source"] for candidate in eligible],
        "blockers": blockers,
    }
    policy = snapshot["policy"]
    policy_ok = policy["has_sufficient_evidence"]
    sources[POLICY_CHECK] = {
        "kind": "PROCUREMENT_CHECK",
        "reference": "本次采购制度检索记录",
        "excerpt": (
            f"命中 {len(policy['hits'])} 个制度片段，"
            + ("已取得足够制度依据。" if policy_ok else "制度依据待核对。")
        ),
    }
    profiles = {supplier["id"]: supplier for supplier in snapshot["suppliers"]}
    items = []

    def add_item(level, title, detail, refs):
        items.append(
            {
                "level": level,
                "title": title,
                "detail": detail,
                "evidence_ids": list(dict.fromkeys(sid for sid in refs if sid in sources)),
            }
        )

    for row, quote in shortlisted_quotes(snapshot):
        profile = profiles.get(row.get("background_profile_id") or row.get("linked_supplier_id"))
        knowledge_quote = knowledge_quotes.get(row["name"])
        quote_source = (
            [quote["source"]]
            if quote
            else knowledge_quote["evidence_ids"]
            if knowledge_quote
            else [QUOTE_CHECK]
        )
        if profile is None:
            add_item(
                "MEDIUM",
                f"{row['name']} · 背景待核验",
                "已入围，未取得本次可引用的背景核验记录。",
                [*row["evidence_ids"][:1], *quote_source],
            )
        else:
            missing = [BACKGROUND_LABELS[key] for key in profile["missing_fields"]]
            details = []
            refs = [profile["source"]]
            simulated = profile["verification"] == "SIMULATED"
            if simulated:
                details.append("背景来自文件挡板，仅供演练，真实资料待核验")
                if operating_status := profile.get("operating_status"):
                    details.append(f"模拟经营状态为{operating_status}")
                refs.extend(profile["field_sources"].values())
            if profile.get("fixture_unavailable"):
                details.append("背景调查文件挡板不可读")
            if missing:
                label = "演练资料缺少" if simulated else "台账缺少"
                details.append(f"{label}{'、'.join(missing)}")
            if expired := profile.get("expired_fields"):
                details.append(f"{'、'.join(BACKGROUND_LABELS[key] for key in expired)}已过期")
            if profile["verification"] == "PENDING_VERIFICATION":
                details.append("尚无人工核验记录")
            if profile["verification"] == "KNOWLEDGE_RECORDED":
                details.append("经营状态来自知识库记载，采购执行前需复核有效性")
            if profile["stale"]:
                details.append("采集日期已过期或不可用" if simulated else "核验日期已过期或不可用")
            if details:
                add_item(
                    "MEDIUM",
                    f"{row['name']} · 背景待核验",
                    "，".join(details) + "。",
                    [*refs, *quote_source],
                )
        if not quote or not quote["eligible"]:
            detail = quote.get("ineligible_reason") if quote else None
            add_item(
                "MEDIUM",
                f"{row['name']} · 报价待核对",
                detail
                or (
                    "采购执行前须核对知识库报价的有效期、规格和实际供货量。"
                    if knowledge_quote
                    else "本次暂无满足提交条件的关联报价。"
                ),
                [*quote_source, QUOTE_CHECK],
            )

    for blocker in blockers:
        add_item("HIGH", "提交阻断", blocker, [QUOTE_CHECK])

    if blockers:
        level = "HIGH"
        detail = f"存在 {len(blockers)} 项提交阻断，需处理后重新生成报告。"
        basis = [QUOTE_CHECK]
    elif items or not policy_ok:
        level = "MEDIUM"
        pending = []
        if items:
            pending.append(f"有 {len(items)} 项入围供应商风险待核对")
        if not policy_ok:
            pending.append("采购制度依据待核对")
        detail = "报价校验无提交阻断，" + "，".join(pending) + "。"
        basis = [QUOTE_CHECK, *(sid for item in items for sid in item["evidence_ids"])]
        if not policy_ok:
            basis.append(POLICY_CHECK)
    else:
        level = "LOW"
        detail = "存在符合提交条件的报价，入围供应商背景及采购制度核验均已通过。"
        basis = [QUOTE_CHECK, POLICY_CHECK, *(q["source"] for q in eligible)]
        basis.extend(
            profile["source"]
            for row, _ in shortlisted_quotes(snapshot)
            if (
                profile := profiles.get(
                    row.get("background_profile_id") or row.get("linked_supplier_id")
                )
            )
        )
    return {
        "level": level,
        "basis": {"detail": detail, "evidence_ids": list(dict.fromkeys(basis))},
        "items": items,
    }
