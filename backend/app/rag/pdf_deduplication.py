import asyncio
import hashlib
import unicodedata
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeDocument
from app.rag.loader import ExtractedPage, clean_text, read_parse_cache
from app.rag.pdf_parser import extract_pdf

PDF_TEXT_SHA256 = "pdf_text_sha256"


def pdf_text_digest(pages: list[ExtractedPage], stats: dict) -> str | None:
    if (
        stats.get("ocr_status")
        or stats.get("reviewed_pages")
        or stats.get("pdf_fallback")
        or len(pages) != stats.get("physical_pages")
    ):
        # Incomplete or OCR-derived text is not strong enough to suppress a source PDF.
        return None
    text = unicodedata.normalize("NFC", " ".join(page.content for page in pages))
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode()).hexdigest() if normalized else None


def _legacy_digest(path: Path, stats: dict) -> str | None:
    if stats.get("ocr_status") or stats.get("reviewed_pages") or stats.get("pdf_fallback"):
        return None
    cached = read_parse_cache(path)
    if cached:
        return pdf_text_digest(
            [ExtractedPage(**page) for page in cached["pages"]], {**stats, **cached["stats"]}
        )
    raw, parsed = extract_pdf(path, maximum=1, min_pages=1, pages_per_worker=1)
    pages = [ExtractedPage(number, clean_text(value)) for number, value in raw]
    return pdf_text_digest([page for page in pages if page.content], {**stats, **parsed})


async def find_pdf_text_duplicate(
    session: AsyncSession, document: KnowledgeDocument, digest: str
) -> tuple[str, str] | None:
    docs = KnowledgeDocument
    fingerprint = docs.index_stats[PDF_TEXT_SHA256].astext
    eligible = (
        docs.collection_id == document.collection_id,
        docs.id != document.id,
        docs.mime_type == "application/pdf",
        docs.status == "READY",
    )
    known = (
        await session.execute(
            select(docs.id, docs.filename)
            .where(*eligible, fingerprint == digest)
            .order_by(docs.created_at, docs.id)
            .limit(1)
        )
    ).first()
    if known:
        return str(known.id), known.filename

    # Older indexed PDFs are fingerprinted lazily from their saved extraction or original file.
    no_fingerprint = ~docs.index_stats.has_key(PDF_TEXT_SHA256)
    older = await session.execute(
        select(docs.id, docs.filename, docs.index_version, docs.storage_path, docs.index_stats)
        .where(*eligible, no_fingerprint)
        .order_by(docs.created_at, docs.id)
    )
    for row in older:
        try:
            existing = await asyncio.to_thread(
                _legacy_digest, Path(row.storage_path), row.index_stats
            )
        except Exception:
            # A source that can no longer be read cannot be used to suppress another upload.
            continue
        saved = await session.scalar(
            update(docs)
            .where(*eligible, docs.id == row.id, docs.index_version == row.index_version)
            .values(index_stats=docs.index_stats.concat({PDF_TEXT_SHA256: existing}))
            .returning(docs.id)
        )
        await session.commit()
        if saved and existing == digest:
            return str(row.id), row.filename
    return None
