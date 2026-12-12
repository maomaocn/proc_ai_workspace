"""Parse supplier quotation sections while retaining their original evidence."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from app.core.delivery import delivery_fact

QUOTE_FIELD_CONTINUATION = re.compile(
    r"[ \t]*(?:(?:供货|商品|采购)?品类|(?:企业|工商)?(?:经营|登记)状态|"
    r"(?:人民币|报价)?单价|报价详情|可供数量|供货数量|可用数量|库存(?:数量)?|"
    r"交期|交货期|交付周期|保修(?:期限)?|质保)[ \t]*[：:]"
)
UNIT_PRICE = re.compile(
    r"(?:人民币|CNY|单价|报价)\s*[：:￥¥]?\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)\s*元"
)
PDF_SECTION = re.compile(
    r"(?m)^(?:(?:#{1,6}[ \t]+)?"
    r"(?:供应商(?:名称|[ \t]*[A-ZＡ-Ｚ])?|公司名称|企业名称)[ \t]*[：:][ \t]*"
    r"(?P<supplier>[^\n；;]+)|[一二三四五六七八九十]+、[^\n]+|#{1,6}[ \t]+[^\n]+)"
)


@dataclass(frozen=True)
class PdfPrice:
    name: str
    page_number: int
    page_text: str
    offset: int
    fact: dict

    def offset_in(self, chunk: str) -> int | None:
        start = self.page_text.find(chunk)
        offset = self.offset - start
        if start >= 0 and offset >= 0 and chunk.startswith(self.fact["excerpt"], offset):
            return offset
        return None


def normalized(name):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name)).strip()


def company_heading(heading):
    value = re.sub(
        r"^(?:[A-Z一二三四五六七八九十0-9]+[：:、.．]\s*|供应商(?:名称)?[：:]\s*|公司名称[：:]\s*)",
        "",
        heading,
    ).strip()
    return value if len(value) >= 4 and re.search(r"(?:公司|（虚构）|\(虚构\))$", value) else None


def structured_records(text):
    """Read explicit company sections and tables; retain the original excerpt for every field."""
    records = []
    headings = list(re.finditer(r"(?m)^#{1,6}\s+([^\n]+)", text))
    named = list(
        re.finditer(r"(?m)^(?:供应商(?:名称)?|公司名称|企业名称)\s*[：:]\s*([^\n；;]+)", text)
    )
    for index, match in enumerate(headings):
        name = company_heading(match[1])
        if name:
            end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
            end = next(
                (
                    m.start()
                    for m in named
                    if match.end() <= m.start() < end and normalized(m[1]) != normalized(name)
                ),
                end,
            )
            records.append((name, text[match.start() : end], {}))
    header = None
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if any(c in {"供应商", "供应商名称", "公司名称", "企业名称"} for c in cells):
            header = cells
        elif (
            header
            and len(cells) == len(header)
            and not all(re.fullmatch(r"[:\- ]+", c) for c in cells)
        ):
            values = dict(zip(header, cells, strict=True))
            name = next(
                values[k] for k in header if k in {"供应商", "供应商名称", "公司名称", "企业名称"}
            )
            if name and name not in {"合计", "总计", "待补充", "-"}:
                records.append((name, line, values))
    for index, match in enumerate(named):
        end = named[index + 1].start() if index + 1 < len(named) else len(text)
        end = next(
            (heading.start() for heading in headings if match.end() <= heading.start() < end), end
        )
        # OCR often puts each labelled field in its own paragraph. Keep those fields
        # with this supplier, stopping at the next supplier, heading or unrelated paragraph.
        for gap in re.finditer(r"\n(?:[ \t]*\n)+", text[match.end() : end]):
            if not QUOTE_FIELD_CONTINUATION.match(text, match.end() + gap.end(), end):
                end = match.end() + gap.start()
                break
        records.append((match[1].strip(), text[match.start() : end], {}))
    return records


def extract_facts(text, columns):
    facts = {}
    patterns = {
        "price": UNIT_PRICE,
        "stock": r"(?:可供数量|可供|可用数量|库存|仅有)\s*[：:]?\s*(\d+)\s*(?:台|件|个|套)",
        "warranty": r"(\d+)\s*年(?:模拟)?(?:保修|质保)",
    }
    for key, pattern in patterns.items():
        matches = {}
        for match in re.finditer(pattern, text):
            matches.setdefault(match[1].replace(",", ""), match[0])
        if len(matches) == 1:
            value, excerpt = next(iter(matches.items()))
            facts[key] = {
                "value": value,
                "excerpt": excerpt,
            }
    if fact := delivery_fact(text):
        days, excerpt = fact
        facts["delivery"] = {"value": str(days), "excerpt": excerpt}
    aliases = {
        "price": ("单价/元", "单价（元）", "人民币单价", "单价/CNY"),
        "stock": ("测试可用数量", "可供数量", "库存", "可用库存"),
        "delivery": ("交期", "交付周期"),
        "warranty": ("保修", "质保", "保修期限"),
    }
    for key, names in aliases.items():
        value = next((columns[n] for n in names if n in columns), None)
        if value and (
            match := re.fullmatch(r"(\d+(?:\.\d{1,2})?)\s*(个工作日|工作日|年|台|件)?", value)
        ):
            if key == "delivery" and ("工作日" not in value or Decimal(match[1]) <= 0):
                continue
            if key == "warranty" and "年" not in value:
                continue
            if key == "stock" and Decimal(match[1]) != Decimal(match[1]).to_integral_value():
                continue
            facts[key] = {"value": match[1], "excerpt": text.strip()}
            if key == "stock" and match[2] in {"台", "件"}:
                facts[key]["unit"] = match[2]
    if re.search(r"(?:USD|美元|港币|HKD|欧元|EUR)", text):
        facts.pop("price", None)  # No implicit currency conversion or multi-currency comparison.
    return facts


def pdf_price_records(cache: dict | None, query_key: str | None = None) -> list[PdfPrice]:
    """Follow supplier headings across PDF text pages and keep each price on its own page."""
    cache = cache or {}
    stats = cache.get("stats", {})
    pages = cache.get("pages", [])
    if stats.get("ocr_status") or stats.get("pdf_fallback"):
        return []
    if [page["page_number"] for page in pages] != list(
        range(1, stats.get("physical_pages", 0) + 1)
    ):
        return []
    prices = []
    name = None
    for page in pages:
        text = page["content"]
        start = 0
        for section in [*PDF_SECTION.finditer(text), None]:
            end = section.start() if section else len(text)
            if name and (query_key is None or normalized(name).casefold() in query_key):
                fragment = text[start:end]
                if fact := extract_facts(fragment, {}).get("price"):
                    offset = start + fragment.index(fact["excerpt"])
                    prices.append(PdfPrice(name, page["page_number"], text, offset, fact))
            if section:
                label = section["supplier"]
                name = company_heading(label) if label else None
                start = section.end()
    return prices
