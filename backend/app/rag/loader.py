import json
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable, Set
from contextlib import suppress
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from app.core.config import settings
from app.core.errors import AppError
from app.rag.pdf_parser import extract_pdf
from app.rag.pdf_recovery import recognize_pages, recover_text_layer

# Across batch uploads, only one PDF process pool runs per API process.
_pdf_limit = threading.Semaphore(1)
PARSE_CACHE_VERSION = 5

SUPPORTED_TYPES: dict[str, set[str]] = {
    ".pdf": {"application/pdf"},
    ".txt": {"text/plain"},
    ".md": {"text/markdown", "text/plain", "application/octet-stream"},
}


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    content: str


def normalize_filename(filename: str | None) -> str:
    if not filename or "\x00" in filename:
        raise AppError(400, "VALIDATION_ERROR", "文件名无效")
    normalized = Path(filename).name.strip()
    if not normalized or len(normalized) > 255:
        raise AppError(400, "VALIDATION_ERROR", "文件名无效")
    return normalized


def validate_file(
    filename: str | None,
    content_type: str | None,
    content: bytes,
    max_bytes: int,
) -> tuple[str, str]:
    normalized_name = normalize_filename(filename)
    extension = Path(normalized_name).suffix.lower()
    allowed_mime_types = SUPPORTED_TYPES.get(extension)
    if allowed_mime_types is None:
        raise AppError(415, "UNSUPPORTED_MEDIA_TYPE", "仅支持 PDF、TXT 和 MD 文件")

    mime_type = (content_type or "application/octet-stream").split(";", maxsplit=1)[0].lower()
    if mime_type not in allowed_mime_types:
        raise AppError(415, "UNSUPPORTED_MEDIA_TYPE", "文件扩展名与 MIME 类型不匹配")
    if not content:
        raise AppError(400, "VALIDATION_ERROR", "上传文件不能为空")
    if len(content) > max_bytes:
        raise AppError(
            413,
            "FILE_TOO_LARGE",
            f"文件大小不能超过 {max_bytes // (1024 * 1024)}MB",
        )
    if extension == ".pdf" and not content.startswith(b"%PDF-"):
        raise AppError(415, "UNSUPPORTED_MEDIA_TYPE", "PDF 文件签名无效")
    return normalized_name, mime_type


def extract_pages(filename: str, content: bytes) -> list[ExtractedPage]:
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        return _extract_pdf(content)
    return _extract_text(content)


def _extract_pdf(content: bytes) -> list[ExtractedPage]:
    try:
        reader = PdfReader(BytesIO(content))
        pages = [
            ExtractedPage(page_number=index, content=clean_text(page.extract_text() or ""))
            for index, page in enumerate(reader.pages, start=1)
        ]
    except Exception as exc:
        raise AppError(422, "DOCUMENT_PARSE_FAILED", "PDF 文本解析失败") from exc
    pages = [page for page in pages if page.content]
    if not pages:
        raise AppError(422, "DOCUMENT_EMPTY", "PDF 文件没有可提取的文字层")
    return pages


def _extract_text(content: bytes) -> list[ExtractedPage]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(422, "DOCUMENT_PARSE_FAILED", "文本文件必须使用 UTF-8 编码") from exc
    cleaned = clean_text(text)
    if not cleaned:
        raise AppError(422, "DOCUMENT_EMPTY", "文档没有可索引文本")
    return [ExtractedPage(page_number=1, content=cleaned)]


def clean_text(value: str) -> str:
    # PDF text may contain NUL/control characters rejected by PostgreSQL UTF-8 text.
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def read_parse_cache(path: Path) -> dict | None:
    try:
        return json.loads(path.with_suffix(path.suffix + ".pages.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_pdf_page(path: Path, page_number: int) -> tuple[str, str]:
    cached = read_parse_cache(path)
    if cached and page_number <= cached["stats"].get("physical_pages", 0):
        value = next(
            (row["content"] for row in cached["pages"] if row["page_number"] == page_number), ""
        )
        return value, "OCR" if page_number in cached["stats"].get("ocr_pages", []) else "PDF"
    with PdfReader(path) as reader:
        if page_number > len(reader.pages):
            raise AppError(404, "NOT_FOUND", "原始 PDF 没有该页")
        return clean_text(reader.pages[page_number - 1].extract_text() or ""), "PDF"


def load_document(
    filename: str,
    path: Path,
    stopped: threading.Event | None = None,
    on_recovery: Callable[[], None] | None = None,
    *,
    reviewed_pages: Set[int] = frozenset(),
) -> tuple[list[ExtractedPage], dict]:
    """Blocking parser; called in a thread, never on the ASGI event loop.

    Uploaded files are immutable UUID paths. Reindexing reuses their cleaned original pages.
    Cache files store page extraction results and are deleted together with the source file.
    """
    stopped = stopped or threading.Event()
    cached = read_parse_cache(path)
    vision_model = settings.effective_ocr_vision_model
    trace = (cached or {}).get("stats", {}).get("ocr_trace", [])
    options = [
        settings.knowledge_ocr_enabled,
        settings.knowledge_ocr_languages,
        settings.knowledge_ocr_max_pages,
        settings.knowledge_ocr_tool_timeout_seconds,
        settings.knowledge_ocr_page_timeout_seconds,
    ]
    if (
        cached
        and cached.get("parser_version") == PARSE_CACHE_VERSION
        and cached.get("ocr_options") == options
        and set(cached.get("ocr_excluded_pages", ())).issubset(reviewed_pages)
        and cached["stats"].get("ocr_status") not in {"FAILED", "UNAVAILABLE", "PARTIAL"}
        and not cached["stats"].get("ocr_engine_fallback")
        and (
            not cached["stats"].get("ocr_status")
            or cached.get("ocr_engine", "tesseract") == settings.knowledge_ocr_engine
        )
        and (
            cached.get("ocr_vision_model", "") == vision_model
            or not any(attempt.get("result") == "SUSPECT_FIELD" for attempt in trace)
        )
        and not any(attempt.get("model_failure") for attempt in trace)
        and (cached["pages"] or reviewed_pages)
    ):
        return [ExtractedPage(**page) for page in cached["pages"]], {
            **cached["stats"],
            "parse_cache_hit": True,
        }
    stats = {"pdf_workers": 0}
    try:
        if Path(filename).suffix.lower() == ".pdf":
            with _pdf_limit:
                pages, stats = _pdf_pages(path, stopped, on_recovery, reviewed_pages)
        else:
            pages = _extract_text(path.read_bytes())
            stats["physical_pages"] = 1
    except AppError:
        raise
    except Exception as exc:
        raise AppError(422, "DOCUMENT_PARSE_FAILED", "文档解析失败，请检查文件内容") from exc
    saved = {
        "parser_version": PARSE_CACHE_VERSION,
        "ocr_options": options,
        "ocr_engine": settings.knowledge_ocr_engine,
        "ocr_vision_model": vision_model,
        "ocr_excluded_pages": sorted(reviewed_pages),
        "pages": [asdict(page) for page in pages],
        "stats": stats,
    }
    # Save even partial results for review, but rerun incomplete OCR during reindex.
    if not stopped.is_set():
        cache = path.with_suffix(path.suffix + ".pages.json")
        with (
            suppress(OSError),
            tempfile.NamedTemporaryFile(
                dir=path.parent, delete=False, mode="w", encoding="utf-8"
            ) as stream,
        ):
            temporary = Path(stream.name)
            try:
                json.dump(saved, stream, ensure_ascii=False)
                stream.flush()
                temporary.replace(cache)
            finally:
                temporary.unlink(missing_ok=True)
    if not pages and not reviewed_pages:
        raise AppError(
            422,
            "DOCUMENT_EMPTY",
            "文档没有可索引文本，可查看原始 PDF 并校准页面",
            {"index_stats": stats},
        )
    return pages, {**stats, "parse_cache_hit": False}


def _pdf_pages(
    path: Path,
    stopped: threading.Event,
    on_recovery: Callable[[], None] | None,
    reviewed_pages: Set[int],
) -> tuple[list[ExtractedPage], dict]:
    if stopped.is_set():
        raise InterruptedError("PDF parsing cancelled")
    try:
        raw, stats = extract_pdf(
            path,
            settings.knowledge_pdf_workers,
            settings.knowledge_pdf_min_pages,
            settings.knowledge_pdf_pages_per_worker,
        )
    except Exception as primary_error:
        if not settings.knowledge_ocr_enabled:
            raise
        if on_recovery:
            on_recovery()
        try:
            raw = recover_text_layer(path, stopped)
        except (OSError, subprocess.SubprocessError):
            raise primary_error from None
        stats = {"physical_pages": len(raw), "pdf_workers": 0, "pdf_fallback": True}
    texts = {number: clean_text(text) for number, text in raw}
    missing = [
        number for number, text in texts.items() if not text and number not in reviewed_pages
    ]
    if missing and settings.knowledge_ocr_enabled and not stopped.is_set():
        try:
            with PdfReader(path) as reader:
                missing = [n for n in missing if reader.pages[n - 1].get_contents() is not None]
        except Exception:
            pass  # Poppler may still be able to read the rendered pages.
        if missing:
            if on_recovery:
                on_recovery()
            recovered, ocr_stats = recognize_pages(path, missing, stopped)
            stats.update(ocr_stats)
            texts.update({number: clean_text(text) for number, text in recovered.items()})
    return [ExtractedPage(number, text) for number, text in texts.items() if text], stats
