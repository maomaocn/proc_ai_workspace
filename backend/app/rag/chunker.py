"""Page-aware character and local embedding based splitting strategies."""

import math
import re
from dataclasses import dataclass

from app.rag.embedding import EmbeddingProvider
from app.rag.loader import ExtractedPage


@dataclass(frozen=True)
class TextChunk:
    index: int
    content: str
    page_number: int | None


def _windows(text: str, size: int, overlap: int = 0) -> list[str]:
    parts = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        parts.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return parts


def _recursive_units(text: str, size: int, separators: list[str]) -> list[str]:
    if len(text) <= size:
        return [text]
    if not separators:
        return _windows(text, size)
    separator, *rest = separators
    if separator not in text:
        return _recursive_units(text, size, rest)
    # Keep the delimiter so sentences and paragraph boundaries survive splitting.
    units = re.split(f"(?<={re.escape(separator)})", text)
    return [unit for piece in units if piece for unit in _recursive_units(piece, size, rest)]


def _recursive(text: str, size: int, overlap: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for unit in _recursive_units(text, size, ["\n\n", "\n", "。", "！", "？", "；", "，", " "]):
        if current and len(current) + len(unit) > size:
            parts.append(current)
            # A full-size unit must not be inflated past the configured maximum.
            carry = min(overlap, max(0, size - len(unit)))
            current = current[-carry:] if carry else ""
        current += unit
    if current:
        parts.append(current)
    return parts


def _chunks(pages: list[tuple[ExtractedPage, list[str]]]) -> list[TextChunk]:
    chunks = []
    for page, parts in pages:
        seen = set()
        for part in parts:
            content = part.strip()
            if not content or content in seen:
                continue
            seen.add(content)
            chunks.append(TextChunk(len(chunks), content, page.page_number))
    return chunks


def chunk_pages(
    pages: list[ExtractedPage],
    chunk_size: int = 700,
    overlap: int = 100,
    mode: str = "recursive",
) -> list[TextChunk]:
    if not 100 <= chunk_size <= 4000 or not 0 <= overlap < chunk_size:
        raise ValueError("chunk_size must be 100..4000 and overlap must be smaller than chunk_size")
    results = []
    for page in pages:
        if mode == "recursive":
            parts = _recursive(page.content, chunk_size, overlap)
        elif mode == "fixed":
            parts = _windows(page.content, chunk_size)
        elif mode == "overlap":
            parts = _windows(page.content, chunk_size, overlap)
        elif mode == "paragraph":
            parts = [
                part
                for paragraph in re.split(r"\n\s*\n", page.content)
                for part in _windows(paragraph, chunk_size)
            ]
        elif mode == "legacy":
            parts = _legacy(page.content, chunk_size, overlap)
        else:
            raise ValueError("Unsupported synchronous split mode")
        results.append((page, parts))
    return _chunks(results)


def _legacy(text: str, size: int, overlap: int) -> list[str]:
    parts = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            lower = start + int(size * 0.7)
            for separator in ("\n", "。", "；", ";", "！", "？", " "):
                position = text.rfind(separator, lower, end)
                if position >= lower:
                    end = position + len(separator)
                    break
        parts.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return parts


async def semantic_chunk_pages(
    pages: list[ExtractedPage],
    size: int,
    threshold: float,
    provider: EmbeddingProvider,
) -> list[TextChunk]:
    by_page = [
        (
            page,
            [
                part
                for sentence in re.split(r"(?<=[。！？.!?])|\n\s*\n", page.content)
                if sentence.strip()
                for part in _windows(sentence.strip(), size)
            ],
        )
        for page in pages
    ]
    # One bounded, batched provider call avoids a separate HTTP round-trip for every sentence.
    sentences = [part for _, parts in by_page for part in parts]
    vectors = await provider.embed_documents(sentences)
    offset = 0
    result = []
    for page, parts in by_page:
        merged: list[str] = []
        current = ""
        for i, sentence in enumerate(parts):
            changed = i > 0 and _cosine(vectors[offset + i - 1], vectors[offset + i]) < threshold
            if current and (changed or len(current) + len(sentence) > size):
                merged.append(current)
                current = ""
            current += sentence
        if current:
            merged.append(current)
        result.append((page, merged))
        offset += len(parts)
    return _chunks(result)


def _cosine(left: list[float], right: list[float]) -> float:
    norm = math.sqrt(sum(x * x for x in left) * sum(x * x for x in right))
    return sum(x * y for x, y in zip(left, right, strict=True)) / norm if norm else 0.0
