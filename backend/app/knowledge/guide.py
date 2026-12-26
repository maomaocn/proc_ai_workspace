"""Fast, extractive navigation over indexed text; no model calls or index writes."""

import re
import unicodedata

from app.schemas.knowledge import DocumentGuide, DocumentGuideEntry

MAX_ENTRIES = 120
_markdown = re.compile(r"^(#{1,6})\s+(.+?)(?:\s+#+)?$")
_chapter = re.compile(
    r"^(第[零〇一二三四五六七八九十百千万\d]+[章节篇部卷].{0,80}"
    r"|[一二三四五六七八九十百]+[、．.].{1,80})$"
)
_numbered = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)[.、．)）\s]\s*(\S.{1,78})$")


def clean(value: str) -> str:
    # PDF exports often use CJK radicals/fullwidth forms rather than searchable characters.
    return re.sub(
        r"[\u2e80-\u2fdf]", lambda match: unicodedata.normalize("NFKC", match[0]), value
    ).strip()


def compact(value: str, limit: int) -> str:
    value = " ".join(clean(value).split())
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def heading(line: str) -> tuple[str, int, bool] | None:
    line = unicodedata.normalize("NFKC", clean(line))
    if match := _markdown.match(line):
        title = match[2].strip()
        if 2 <= len(title) <= 100:
            return title, len(match[1]), True
    if len(line) > 100 or len(line) < 3:
        return None
    if _chapter.match(line):
        # A PDF's printed contents table may place its first subsection in a second column.
        title = re.split(r"\s+\d+[.、]\s*", line, maxsplit=1)[0]
        return title, 1, True
    if (match := _numbered.match(line)) and not re.search(r"[。；;]", line):
        return line, min(6, 2 + match[1].count(".")), False
    return None


def build_guide(document, chunks) -> DocumentGuide:
    chunks = sorted(chunks, key=lambda row: row.chunk_index)
    primary, numbered = [], []
    seen = set()
    overview = []
    for chunk in chunks:
        content = clean(chunk.content)
        if len(overview) < 3:
            text = compact(content, 260)
            if text and text not in overview:
                overview.append(text)
        for line in content.splitlines():
            found = heading(line)
            if not found:
                continue
            title, level, is_primary = found
            # Printed contents may append question counts absent from the body heading.
            identity = re.sub(r"[（(]\s*\d+\s*题\s*[）)]", "", title)
            key = "".join(identity.casefold().split())
            if key in seen:
                continue
            seen.add(key)
            entry = DocumentGuideEntry(
                title=title,
                level=level,
                page_number=chunk.page_number,
                chunk_id=chunk.id,
                chunk_index=chunk.chunk_index,
                excerpt=compact(content, 220),
            )
            (primary if is_primary else numbered).append(entry)
    # Prefer structural headings to numbered body lists or interview questions.
    entries = primary if primary else numbered
    mode = "HEADINGS"
    if not entries:
        mode = "EXCERPTS"
        # Spread a bounded selection across the document instead of showing only its first page.
        indexes = sample_indexes(len(chunks), 8)
        entries = [
            DocumentGuideEntry(
                title=compact(chunks[i].content.splitlines()[0], 64),
                level=1,
                page_number=chunks[i].page_number,
                chunk_id=chunks[i].id,
                chunk_index=chunks[i].chunk_index,
                excerpt=compact(chunks[i].content, 220),
            )
            for i in indexes
            if chunks[i].content.strip()
        ]
    total = len(entries)
    if total > MAX_ENTRIES:
        # Keep an even sample so late chapters remain discoverable in very long documents.
        entries = [entries[i] for i in sample_indexes(total, MAX_ENTRIES)]
    return DocumentGuide(
        document_id=document.id,
        filename=document.filename,
        index_version=document.index_version,
        mode=mode,
        overview=compact("\n".join(overview), 360),
        entries=entries,
        total_entries=total,
        truncated=total > MAX_ENTRIES,
    )


def sample_indexes(total: int, limit: int) -> list[int]:
    if total <= limit:
        return list(range(total))
    return [round(i * (total - 1) / (limit - 1)) for i in range(limit)]
