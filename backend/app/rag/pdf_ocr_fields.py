"""Recognize simple quote fields and anchor repairs to the original OCR line."""

import csv
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from io import StringIO

FIELD_KINDS = {
    "可供数量": "stock",
    "供货数量": "stock",
    "库存数量": "stock",
    "单价": "price",
    "报价单价": "price",
    "人民币单价": "price",
    "交货期": "delivery",
    "交期": "delivery",
    "交付周期": "delivery",
}
STOCK_UNITS = r"台|件|套|个|盒|箱|支|把|张|只|批|辆|份|本|部|组"
DELIVERY_UNITS = r"工作日|自然日|小时|天|日|周|月"
VALID_VALUES = {
    "stock": re.compile(rf"\d+(?:{STOCK_UNITS})"),
    "price": re.compile(
        r"(?:(?:¥|CNY|RMB|人民币)\d[\d,]*(?:\.\d{1,2})?元?|\d[\d,]*(?:\.\d{1,2})?元)"
    ),
    "delivery": re.compile(rf"\d+个?(?:{DELIVERY_UNITS})"),
}
NUMBER = re.compile(r"^(?:¥|CNY|RMB|人民币)?(\d[\d,]*(?:\.\d+)?)")
FOREIGN_CURRENCY = re.compile(r"USD|美元|HKD|港币|EUR|欧元|JPY|日元", re.IGNORECASE)
END_UNITS = {
    "stock": re.compile(rf"(?:{STOCK_UNITS})$"),
    "price": re.compile("元$"),
    "delivery": re.compile(rf"(?:{DELIVERY_UNITS})$"),
}


def normalized(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


@dataclass(frozen=True)
class QuoteField:
    index: int
    label: str
    kind: str
    prefix: str
    value: str
    suffix: str

    @property
    def valid(self) -> bool:
        return bool(VALID_VALUES[self.kind].fullmatch(normalized(self.value)))


def quote_fields(text: str) -> list[QuoteField]:
    fields = []
    for index, line in enumerate(text.splitlines()):
        prefix = re.match(r"^(\s*[^：:]+)[：:]\s*", line)
        if not prefix or (label := normalized(prefix[1])) not in FIELD_KINDS:
            continue
        value = re.split(r"[（(；;。]|[，,](?!\d)", line[prefix.end() :], maxsplit=1)[0]
        suffix = line[prefix.end() + len(value) :]
        compact = normalized(value)
        if FIELD_KINDS[label] == "price" and FOREIGN_CURRENCY.search(compact):
            continue
        if NUMBER.match(compact) and not re.search(r"[—–~～至到-]", compact):
            fields.append(QuoteField(index, label, FIELD_KINDS[label], prefix[0], value, suffix))
    return fields


def field_bounds(layout: str, original_line: str) -> tuple[int, int, int, int] | None:
    """Use Tesseract's word geometry for a uniquely matching text line."""
    reader = csv.DictReader(StringIO(layout), delimiter="\t", quoting=csv.QUOTE_NONE)
    lines: dict[tuple, list[dict]] = {}
    bounds = {}
    for row in reader:
        key = tuple(row.get(name) for name in ("block_num", "par_num", "line_num"))
        try:
            if row["level"] == "4":
                bounds[key] = tuple(int(row[name]) for name in ("left", "top", "width", "height"))
            elif row["level"] == "5" and row.get("text"):
                lines.setdefault(key, []).append(row)
        except (KeyError, TypeError, ValueError):
            continue
    matches = [
        bounds[key]
        for key, words in lines.items()
        if key in bounds
        and normalized("".join(word["text"] for word in words)) == normalized(original_line)
    ]
    if len(matches) != 1:
        return None
    return padded_bounds(matches[0])


def padded_bounds(bounds: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    left, top, width, height = bounds
    x, y = max(0, left - 24), max(0, top - 20)
    return x, y, left + width + 24 - x, top + height + 20 - y


def matches_original_value(original: QuoteField, candidate: QuoteField) -> bool:
    left, right = normalized(original.value), normalized(candidate.value)
    left_unit, right_unit = (
        END_UNITS[original.kind].search(left),
        END_UNITS[original.kind].search(right),
    )
    same_unit = not left_unit or bool(right_unit and left_unit[0] == right_unit[0])
    left_number, right_number = NUMBER.match(left), NUMBER.match(right)
    if not left_number or not right_number or re.search(r"\d", left[left_number.end() :]):
        return False
    left_value, right_value = left_number[1], right_number[1]
    return same_unit and Decimal(left_value.replace(",", "")) == Decimal(
        right_value.replace(",", "")
    )
