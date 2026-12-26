"""Answer supplier-specific queries from cited company sections."""

import asyncio
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, tuple_
from sqlalchemy.orm import selectinload

from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.rag.loader import read_parse_cache
from app.rag.supplier_documents import (
    extract_facts,
    normalized,
    pdf_price_records,
    structured_records,
)
from app.schemas.knowledge import SearchHit, SearchResponse

SUPPLIER_CODE = re.compile(r"(?<![a-z0-9])demo\d+(?![a-z0-9])", re.I)
FIELD_QUESTIONS = {
    "delivery": re.compile(r"交货|交付|交期|到货|工作日"),
    "price": re.compile(r"报价|价格|单价|多少钱"),
    "stock": re.compile(r"可供|库存|数量|有货|多少[台件套]"),
    "warranty": re.compile(r"保修|质保"),
}


@dataclass(frozen=True)
class QuotationSection:
    name: str
    excerpt: str
    fields: dict
    chunk: KnowledgeChunk
    score: float
    excerpt_offset: int | None = None

    def citation(self) -> SearchHit:
        start = self.excerpt_offset
        if start is None:
            start = self.chunk.content.index(self.excerpt)
        # The original document viewer uses JavaScript string offsets (UTF-16 code units).
        offset = len(self.chunk.content[:start].encode("utf-16-le")) // 2
        return SearchHit(
            document_id=self.chunk.document_id,
            collection_id=self.chunk.document.collection_id,
            filename=self.chunk.document.filename,
            chunk_id=self.chunk.id,
            page_number=self.chunk.page_number,
            snippet=self.excerpt,
            score=self.score,
            excerpt_start=offset,
            excerpt_end=offset + len(self.excerpt.encode("utf-16-le")) // 2,
        )


async def _pdf_price_sections(session, candidates, query_key) -> list[QuotationSection]:
    documents = {}
    for chunk, score in candidates:
        document = chunk.document
        if document.mime_type == "application/pdf" and not document.index_stats.get(
            "reviewed_pages"
        ):
            documents.setdefault(document.id, (document, score))
    prices = defaultdict(list)
    for document_id, (document, score) in documents.items():
        cache = await asyncio.to_thread(read_parse_cache, Path(document.storage_path))
        for price in pdf_price_records(cache, query_key):
            prices[document_id, price.page_number].append((price, score))
    if not prices:
        return []
    chunks = await session.scalars(
        select(KnowledgeChunk)
        .join(KnowledgeDocument)
        .where(
            KnowledgeDocument.status == "READY",
            tuple_(KnowledgeChunk.document_id, KnowledgeChunk.page_number).in_(list(prices)),
        )
        .options(selectinload(KnowledgeChunk.document))
        .order_by(KnowledgeChunk.chunk_index)
    )
    records = []
    for chunk in chunks:
        for price, score in prices[chunk.document_id, chunk.page_number]:
            excerpt = price.fact["excerpt"]
            if (offset := price.offset_in(chunk.content)) is not None:
                records.append(
                    QuotationSection(
                        price.name, excerpt, {"price": price.fact}, chunk, score, offset
                    )
                )
    return records


async def supplier_response(session, query, candidates, top_k, source) -> SearchResponse | None:
    codes = {
        code.casefold() for code in SUPPLIER_CODE.findall(unicodedata.normalize("NFKC", query))
    }
    query_key = normalized(query).casefold()
    requested_fields = [key for key, pattern in FIELD_QUESTIONS.items() if pattern.search(query)]
    explicit_company = bool(requested_fields and re.search(r"(?:有限公司|股份公司)", query_key))
    if not codes and "公司" not in query_key:
        return None

    matched: dict[str, list[QuotationSection]] = defaultdict(list)
    for chunk, score in candidates:
        stats = chunk.document.index_stats or {}
        if chunk.page_number in stats.get("ocr_pages", []) and str(
            chunk.page_number
        ) not in stats.get("page_review_ids", {}):
            continue
        for name, excerpt, columns in structured_records(chunk.content):
            name_key = normalized(name).casefold().removesuffix("(虚构)")
            code = SUPPLIER_CODE.match(unicodedata.normalize("NFKC", name).strip())
            company = name_key[code.end() :] if code else name_key
            if codes:
                if not code or code[0].casefold() not in codes:
                    continue
            elif name_key not in query_key and (len(company) < 4 or company not in query_key):
                continue
            text = excerpt.strip()
            matched[name_key].append(
                QuotationSection(name, text, extract_facts(text, columns), chunk, score)
            )

    if not codes and "price" in requested_fields:
        priced_documents = {
            record.chunk.document_id
            for records in matched.values()
            for record in records
            if "price" in record.fields
        }
        pdf_candidates = [
            (chunk, score)
            for chunk, score in candidates
            if chunk.document_id not in priced_documents
        ]
        for record in await _pdf_price_sections(session, pdf_candidates, query_key):
            matched[normalized(record.name).casefold()].append(record)

    if not matched and not (codes or explicit_company):
        return None

    answers = []
    hits = []
    for records in list(matched.values())[:top_k]:
        if len(hits) >= top_k:
            break
        requested = requested_fields
        if "price" in requested:
            prices = {}
            for record in records:
                if fact := record.fields.get("price"):
                    prices.setdefault(Decimal(fact["value"]), record)
            if len(prices) > 1:
                conflicting = list(prices.values())[: top_k - len(hits)]
                descriptions = [
                    f"《{record.chunk.document.filename}》{record.fields['price']['excerpt']}"
                    for record in conflicting
                ]
                if len(conflicting) < len(prices):
                    descriptions.append(f"共 {len(prices)} 种记载")
                answers.append(
                    f"{records[0].name}的单价在所选资料中有不同记载：{'；'.join(descriptions)}。"
                )
                hits.extend(record.citation() for record in conflicting)
                requested = [key for key in requested_fields if key != "price"]
                if len(hits) >= top_k or not requested:
                    continue
        resolved = [
            key
            for key in requested
            if len({Decimal(r.fields[key]["value"]) for r in records if key in r.fields}) == 1
        ]
        if not resolved and requested != requested_fields:
            continue
        record = max(
            records,
            key=lambda r: (sum(key in r.fields for key in resolved), r.score, len(r.excerpt)),
        )
        hits.append(record.citation())
        location = f"根据《{record.chunk.document.filename}》中{record.name}的档案"
        if not requested_fields:
            answers.append(f"{location}：\n{record.excerpt}")
            continue
        evidence = [record.fields[key]["excerpt"] for key in resolved if key in record.fields]
        if evidence:
            answers.append(f"{location}，{'；'.join(evidence)}。")

    return SearchResponse(
        hits=hits,
        answer="\n\n".join(answers)
        if answers
        else "当前知识库未检索到该供应商问题的明确原文依据。",
        source=source,
        has_sufficient_evidence=bool(answers),
    )
