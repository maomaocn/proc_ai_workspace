import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.parse import urlsplit


class PublicPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ld = False
        self.skip = 0
        self.in_title = False
        self.in_heading = False
        self.title = []
        self.heading = []
        self.text = []
        self.scripts = []
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {"script", "style", "noscript"}:
            self.skip += 1
            self.ld = tag == "script" and values.get("type", "").lower() == "application/ld+json"
        if tag == "title":
            self.in_title = True
        if tag == "h1":
            self.in_heading = True
        if tag == "meta":
            self.meta[values.get("property", values.get("name", ""))] = values.get("content", "")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.skip = max(0, self.skip - 1)
            self.ld = False
        if tag == "title":
            self.in_title = False
        if tag == "h1":
            self.in_heading = False

    def handle_data(self, data):
        if self.ld:
            self.scripts.append(data)
        if self.in_title:
            self.title.append(data)
        if self.in_heading:
            self.heading.append(data)
        if not self.skip and data.strip():
            self.text.append(data.strip())


def decimal_price(value):
    try:
        text = str(value).strip()
        if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", text):
            return None
        amount = Decimal(text.replace(",", "")).quantize(Decimal("0.01"))
        return str(amount) if Decimal("0") < amount < Decimal("1000000000000") else None
    except (ValueError, InvalidOperation):
        return None


def walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def has_type(node, name):
    value = node.get("@type", [])
    return name in ([value] if isinstance(value, str) else value)


def parse_page(html, url, observed_at):
    page = PublicPage()
    page.feed(html)
    title = " ".join(page.title).strip()[:300] or urlsplit(url).hostname
    heading = " ".join(page.heading).strip()[:300] or title
    text = " ".join(page.text)
    nodes = []
    for script in page.scripts:
        try:
            nodes.extend(walk(json.loads(script)))
        except (ValueError, TypeError, RecursionError):
            continue
    identities = {node["@id"]: node for node in nodes if isinstance(node.get("@id"), str)}
    offers = []
    for product in nodes:
        if not has_type(product, "Product"):
            continue
        product_name = str(product.get("name", heading))[:300]
        raw_offers = product.get("offers", [])
        for offer in raw_offers if isinstance(raw_offers, list) else [raw_offers]:
            if not isinstance(offer, dict):
                continue
            if "@id" in offer:
                offer = {**identities.get(offer["@id"], {}), **offer}
            aggregate = has_type(offer, "AggregateOffer")
            price = decimal_price(offer.get("lowPrice" if aggregate else "price"))
            currency = str(offer.get("priceCurrency", "")).upper()
            if not price or not re.fullmatch("[A-Z]{3}", currency):
                continue
            seller = offer.get("seller", {})
            seller_name = seller.get("name") if isinstance(seller, dict) else str(seller)
            description = str(offer.get("description", ""))[:600]
            conditional = [
                key
                for key in ("eligibleQuantity", "eligibleCustomerType", "validForMemberTier")
                if offer.get(key)
            ]
            conditions = {
                key: offer[key]
                for key in (
                    "priceValidUntil",
                    "availability",
                    "shippingDetails",
                    "priceSpecification",
                    "eligibleQuantity",
                    "eligibleCustomerType",
                    "validForMemberTier",
                    "itemCondition",
                )
                if key in offer
            }
            offers.append(
                {
                    "product_name": product_name,
                    "specification": str(product.get("description", ""))[:1200],
                    "sku": str(product.get("sku", product.get("mpn", "")))[:100],
                    "seller": str(seller_name or urlsplit(url).hostname)[:200],
                    "unit_price": price,
                    "currency": currency,
                    "price_kind": "RANGE"
                    if aggregate
                    else "CONDITIONAL"
                    if conditional
                    else "EXACT",
                    "verification": "STRUCTURED_PAGE",
                    "conditions": conditions,
                    "excerpt": description or f"{product_name} {currency} {price}",
                }
            )
    # Some manufacturer stores publish structured product data outside JSON-LD. Parse the JSON
    # value only (never evaluate JavaScript), and require that its part number matches this URL.
    host = urlsplit(url).hostname or ""
    apple_part = re.search(r"/shop/product/([^/]+)/([^/?#]+)", urlsplit(url).path, re.I)
    if not offers and host in {"www.apple.com.cn", "apple.com.cn"} and apple_part:
        assignment = re.search(r"window\.pageLevelData\.PDPContent\s*=\s*", html)
        if assignment:
            try:
                data, _ = json.JSONDecoder().raw_decode(html[assignment.end() :])
                if isinstance(data, str):
                    data = json.loads(data)
                expected_part = "/".join(apple_part.groups()).upper()
                for node in walk(data):
                    if node.get("partNumber") != expected_part or "currentPrice" not in node:
                        continue
                    price = decimal_price(node["currentPrice"].get("raw_amount"))
                    currency = node.get("priceCurrency")
                    if not price or currency != "CNY":
                        continue
                    offers.append(
                        {
                            "product_name": heading,
                            "specification": f"Apple 商品编号 {expected_part}",
                            "sku": expected_part,
                            "seller": "Apple 中国官网",
                            "unit_price": price,
                            "currency": currency,
                            "price_kind": "EXACT",
                            "verification": "MANUFACTURER_PAGE_DATA",
                            "conditions": {
                                "refurbished": bool(node.get("refurbProduct")),
                                "tax_shipping_delivery": "NEEDS_REVIEW",
                            },
                            "excerpt": f"{expected_part} currentPrice.raw_amount={price}; "
                            f"priceCurrency={currency}",
                        }
                    )
            except (ValueError, TypeError, AttributeError, RecursionError):
                pass
    if not offers:
        price = decimal_price(page.meta.get("product:price:amount"))
        currency = page.meta.get("product:price:currency", "").upper()
        if price and re.fullmatch("[A-Z]{3}", currency):
            offers.append(
                {
                    "product_name": heading,
                    "specification": "商品页元数据；具体配置需人工核对",
                    "sku": "",
                    "seller": host,
                    "unit_price": price,
                    "currency": currency,
                    "price_kind": "EXACT",
                    "verification": "PRODUCT_META",
                    "conditions": {},
                    "excerpt": f"product:price:amount={price}; currency={currency}",
                }
            )
    # Text mentions may refer to accessories, subscriptions, trade-ins or installments. They are
    # retained as unverified mentions, never offered as a price for the primary page product.
    mentions = []
    if not offers:
        for match in re.finditer(
            r"(?:RMB|CNY|人民币|USD|EUR|GBP|￥)\s*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)",
            text,
            re.I,
        ):
            price = decimal_price(match.group(1))
            if not price:
                continue
            context = text[max(0, match.start() - 45) : match.end() + 45]
            currency = match.group().split()[0].upper()
            currency = next((c for c in ("USD", "EUR", "GBP") if c in currency), "CNY")
            kind = (
                "INSTALLMENT"
                if re.search(r"每月|分期|/月|monthly|per month", context, re.I)
                else "FROM"
                if re.search(r"起|\bfrom\b|starting", context, re.I)
                else "TEXT_REFERENCE"
            )
            mentions.append(
                {
                    "product_name": "商品归属未确认的网页价格文本",
                    "specification": "不能据此比较主商品单价",
                    "sku": "",
                    "seller": urlsplit(url).hostname,
                    "unit_price": price,
                    "currency": currency,
                    "price_kind": kind,
                    "verification": "VISIBLE_TEXT",
                    "conditions": {},
                    "excerpt": context,
                }
            )
            if len(mentions) >= 8:
                break
    unique = {}
    for offer in offers:
        key = (
            ":".join(
                str(offer[k])
                for k in ("sku", "product_name", "unit_price", "currency", "price_kind")
            )
            + url
        )
        offer.update(
            id="market:" + hashlib.sha256(key.encode()).hexdigest()[:24],
            source_url=url,
            page_title=title,
            observed_at=observed_at,
            content_sha256=hashlib.sha256(html.encode()).hexdigest(),
            comparison_status="NEEDS_SPECIFICATION_AND_TERMS_REVIEW",
        )
        unique[offer["id"]] = offer
    return {
        "title": title,
        "text": text[:30000],
        "offers": list(unique.values())[:8],
        "unverified_price_mentions": mentions,
    }
