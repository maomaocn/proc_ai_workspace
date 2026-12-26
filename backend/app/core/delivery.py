import re
import unicodedata
from decimal import Decimal

MAX_DELIVERY_WORKDAYS = 3650
_WORKDAYS = (
    r"(?<![\d.．])(?:\d+\s*(?:个?\s*工作日\s*)?[-－–—~～至到]\s*)?"
    r"(\d{1,4})\s*个?\s*工作日"
)
_DELIVERY = re.compile(
    r"(?:交货期|交付周期|交期|交货|交付|到货)"
    r"(?:要求|时间|日期)?\s*[:：]?\s*(?:不超过|不得超过|不晚于|最长|最迟|最多|为|≤)?\s*"
    + _WORKDAYS
    + r"|"
    + _WORKDAYS
    + r"\s*(?:以内|内)?\s*(?:可(?:以)?|完成|保证|必须)?\s*(?:交货|交付|到货)"
)


def delivery_fact(text: str | None) -> tuple[int, str] | None:
    if not text:
        return None
    days = {
        int(match[1] or match[2]): match[0]
        for match in _DELIVERY.finditer(text)
        if not re.search(r"(?:约|预计)\s*$", text[: match.start()])
        and not re.match(r"\s*(?:左右|上下)", text[match.end() :])
    }
    if len(days) == 1 and 0 < (value := next(iter(days))) <= MAX_DELIVERY_WORKDAYS:
        return value, days[value]
    return None


def delivery_workdays(text: str | None) -> int | None:
    fact = delivery_fact(unicodedata.normalize("NFKC", text) if text else text)
    return fact[0] if fact else None


def quote_delivery_workdays(evidence: dict | None) -> int | None:
    terms = (evidence or {}).get("terms")
    return delivery_workdays(terms) if isinstance(terms, str) else None


def delivery_issue(days: int | Decimal | None, limit: int | None) -> str | None:
    if limit is None:
        return None
    if days is None:
        return f"交期待核对，需确认能在 {limit} 个工作日内交货"
    if days > limit:
        return f"交期 {days} 个工作日，超过 {limit} 个工作日上限"
    return None
