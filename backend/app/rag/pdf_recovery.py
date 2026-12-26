"""Bounded local OCR and additional recovery for suspicious PDF text."""

import json
import logging
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event

from app.core.config import settings
from app.rag.pdf_ocr_fields import (
    QuoteField,
    field_bounds,
    matches_original_value,
    normalized,
    padded_bounds,
    quote_fields,
)
from app.rag.pdf_visual_review import VisualReading

# One normal pass, one pass for uniform blocks and one with orientation detection.
PAGE_SEGMENTATION_MODES = ("3", "6", "1")
RENDER_SIZE = 2400
PADDLEOCR_PYTHON = Path("/opt/paddleocr/bin/python")
ENHANCED_PAGE_STRATEGIES = (
    ("TESSERACT_CONTRAST", "6", 1800, 2),
    ("TESSERACT_SPARSE", "11", 3000, 1),
)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrText:
    text: str
    layout: str = ""
    lines: tuple[tuple[str, tuple[int, int, int, int]], ...] = ()

    def bounds_for(self, line: str) -> tuple[int, int, int, int] | None:
        if not self.lines:
            return field_bounds(self.layout, line)
        line_key = normalized(line)
        matches = [box for text, box in self.lines if normalized(text) == line_key]
        return padded_bounds(matches[0]) if len(matches) == 1 else None


def run_tool(
    arguments: list[str],
    stopped: Event,
    *,
    page_deadline: float | None = None,
    timeout_seconds: int | None = None,
) -> str:
    timeout = timeout_seconds or settings.knowledge_ocr_tool_timeout_seconds
    deadline = time.monotonic() + timeout
    if page_deadline is not None:
        deadline = min(deadline, page_deadline)
    if stopped.is_set():
        raise InterruptedError("PDF recovery cancelled")
    if time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(arguments, timeout)
    with subprocess.Popen(
        arguments,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
    ) as process:
        try:
            while not stopped.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(arguments, timeout)
                try:
                    output, _ = process.communicate(timeout=min(0.25, remaining))
                except subprocess.TimeoutExpired:
                    continue
                if process.returncode:
                    raise subprocess.CalledProcessError(process.returncode, arguments)
                return output
            raise InterruptedError("PDF recovery cancelled")
        finally:
            if process.poll() is None:
                process.kill()


def recover_text_layer(path: Path, stopped: Event) -> list[tuple[int, str]]:
    output = run_tool(["pdftotext", "-layout", "-enc", "UTF-8", str(path.resolve()), "-"], stopped)
    return list(enumerate(output.removesuffix("\f").split("\f"), start=1))


def _render(
    path: Path,
    number: int,
    target: Path,
    size: int,
    stopped: Event,
    deadline: float,
    bounds: tuple[int, int, int, int] | None = None,
) -> None:
    area = []
    if bounds is not None:
        for flag, value in zip(("-x", "-y", "-W", "-H"), bounds, strict=True):
            area.extend((flag, str(value)))
    run_tool(
        [
            "pdftoppm",
            "-f",
            str(number),
            "-l",
            str(number),
            "-singlefile",
            "-scale-to",
            str(size),
            *area,
            "-gray",
            "-png",
            str(path.resolve()),
            str(target),
        ],
        stopped,
        page_deadline=deadline,
    )


def render_evidence(path: Path, page: int, scale: int, bounds: tuple[int, int, int, int]) -> bytes:
    with tempfile.TemporaryDirectory(prefix="pdf-evidence-") as temporary:
        target = Path(temporary) / "field"
        deadline = time.monotonic() + settings.knowledge_ocr_tool_timeout_seconds
        _render(path, page, target, scale, Event(), deadline, bounds)
        return target.with_suffix(".png").read_bytes()


def _read_output(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def _recognize(
    target: Path, mode: str, languages: str, threshold: int | None, stopped: Event, deadline: float
) -> OcrText:
    output = target.with_name(f"{target.name}-ocr")
    text_file = output.with_suffix(".txt")
    layout_file = output.with_suffix(".tsv")
    for file in (text_file, layout_file):
        file.unlink(missing_ok=True)
    # TXT and TSV are produced by one engine call so geometry costs no extra OCR attempt.
    tuning = ["-c", f"thresholding_method={threshold}"] if threshold is not None else []
    run_tool(
        [
            "tesseract",
            str(target.with_suffix(".png")),
            str(output),
            "-l",
            languages,
            "--psm",
            mode,
            *tuning,
            "txt",
            "tsv",
        ],
        stopped,
        page_deadline=deadline,
    )
    text = _read_output(text_file).strip()
    return OcrText(text if any(char.isalnum() for char in text) else "", _read_output(layout_file))


def _recognize_paddle(target: Path, stopped: Event, deadline: float) -> OcrText:
    output = target.with_suffix(".json")
    output.unlink(missing_ok=True)
    run_tool(
        [
            str(PADDLEOCR_PYTHON),
            str(Path(__file__).with_name("paddle_ocr.py")),
            str(target.with_suffix(".png")),
            str(output),
        ],
        stopped,
        page_deadline=deadline,
        timeout_seconds=settings.knowledge_paddleocr_timeout_seconds,
    )
    lines = tuple(
        (text, (left, top, width, height))
        for text, (left, top, width, height) in json.loads(output.read_text(encoding="utf-8"))
    )
    text = "\n".join(line for line, _ in lines)
    return OcrText(text if any(char.isalnum() for char in text) else "", lines=lines)


def _read_visual_field(target: Path, label: str, stopped: Event, deadline: float) -> str:
    raw = run_tool(
        [
            sys.executable,
            "-m",
            "app.rag.pdf_visual_review",
            str(target.with_suffix(".png")),
            label,
        ],
        stopped,
        page_deadline=deadline,
        timeout_seconds=settings.knowledge_ocr_vision_timeout_seconds,
    )
    return VisualReading.model_validate_json(raw).value.strip()


def _review_field(
    target: Path,
    field: QuoteField,
    candidate: QuoteField | None,
    stopped: Event,
    deadline: float,
    record: dict,
) -> str | None:
    """Accept a format repair only when both original-image readings support it."""
    started = time.monotonic()
    local_conflict = candidate is not None and not matches_original_value(field, candidate)
    try:
        seen = _read_visual_field(target, field.label, stopped, deadline)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        seen = ""
        record["model_failure"] = type(exc).__name__
    record["duration_ms"] = round((time.monotonic() - started) * 1000)
    if seen:
        record["model_value"] = seen
    visual = replace(field, value=seen)
    if local_conflict or (visual.valid and not matches_original_value(field, visual)):
        record["result"] = "FIELD_CONFLICT"
    elif "model_failure" in record:
        record["result"] = "MODEL_UNAVAILABLE"
    elif not visual.valid or candidate is None:
        record["result"] = "MODEL_UNCERTAIN"
    elif not matches_original_value(candidate, visual):
        record["result"] = "FIELD_CONFLICT"
    else:
        value = candidate.value.strip()
        record.update(result="FIELD_RECOVERED", corrected_value=value[:80])
        return value
    return None


def _recognize_page(
    path: Path,
    number: int,
    temporary: Path,
    stopped: Event,
    trace: list,
    *,
    paddle: bool,
    tesseract: bool,
) -> str:
    deadline = time.monotonic() + settings.knowledge_ocr_page_timeout_seconds
    languages = settings.knowledge_ocr_languages
    vision_model = settings.effective_ocr_vision_model
    # Using the configured Chinese model alone for a Chinese-labelled line reduces
    # competition with the Latin model on characters next to numbers.
    field_languages = "chi_sim" if "chi_sim" in languages.split("+") else languages
    output = OcrText("")

    def active() -> bool:
        return not stopped.is_set() and time.monotonic() < deadline

    def render(target, size, phase, bounds=None):
        try:
            _render(path, number, target, size, stopped, deadline, bounds)
        except (OSError, subprocess.SubprocessError) as exc:
            trace.append(
                {"page": number, "phase": phase, "strategy": "RENDER", "result": type(exc).__name__}
            )
            return False
        return True

    def attempt(target, strategy, mode, phase, lang=languages, threshold=None):
        started = time.monotonic()
        result = OcrText("")
        try:
            result = (
                _recognize_paddle(target, stopped, deadline)
                if mode is None
                else _recognize(target, mode, lang, threshold, stopped, deadline)
            )
            outcome = "RECOVERED" if result.text else "NO_TEXT"
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            outcome = type(exc).__name__
        record = {
            "page": number,
            "phase": phase,
            "strategy": strategy,
            "operation": "OCR",
            "result": outcome,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
        trace.append(record)
        return result, record

    base = temporary / "page"
    scale = RENDER_SIZE
    if active() and render(base, scale, "STANDARD"):
        modes = [("PADDLEOCR", None)] if paddle else []
        if tesseract:
            available_modes = PAGE_SEGMENTATION_MODES[: 3 - len(modes)]
            modes.extend((f"TESSERACT_PSM_{mode}", mode) for mode in available_modes)
        for strategy, mode in modes:
            if not active():
                break
            output, record = attempt(base, strategy, mode, "STANDARD")
            if output.text:
                if any(not field.valid for field in quote_fields(output.text)):
                    record["result"] = "SUSPECT_FIELD"
                break

    conflict_lines = set()
    for index, (strategy, mode, size, threshold) in enumerate(ENHANCED_PAGE_STRATEGIES):
        if not tesseract or not active():
            break
        field = next(
            (
                value
                for value in quote_fields(output.text)
                if not value.valid and value.index not in conflict_lines
            ),
            None,
        )
        if output.text and field is None:
            break
        lines = output.text.splitlines()
        bounds = output.bounds_for(lines[field.index]) if field else None
        target = temporary / f"enhanced-{index}"
        if bounds:
            if not render(target, scale, "ENHANCED", bounds):
                continue
            strategy = "TESSERACT_FIELD_LINE" if index == 0 else "TESSERACT_FIELD_CONTRAST"
            result, record = attempt(
                target, strategy, "13", "ENHANCED", field_languages, threshold if index else None
            )
        else:
            if not render(target, size, "ENHANCED"):
                continue
            result, record = attempt(target, strategy, mode, "ENHANCED", languages, threshold)

        if field is None:
            if result.text:
                output, scale = result, size
                if any(not value.valid for value in quote_fields(output.text)):
                    record["result"] = "SUSPECT_FIELD"
            continue

        record.update(field=field.label, original_value=field.value.strip()[:80])
        if not bounds:
            record["result"] = "FIELD_UNLOCATED"
            continue
        candidates = [value for value in quote_fields(result.text) if value.label == field.label]
        candidate = candidates[0] if len(candidates) == 1 and candidates[0].valid else None
        if vision_model and active():
            record["result"] = "FIELD_RECHECKED" if candidate else "FIELD_UNRESOLVED"
            visual_record = {
                "page": number,
                "phase": "ENHANCED",
                "strategy": "OLLAMA_FIELD_REVIEW",
                "operation": "VISION_REVIEW",
                "model": vision_model,
                "field": field.label,
                "original_value": field.value.strip()[:80],
                "crop": {"scale": scale, "bounds": list(bounds)},
            }
            if candidate:
                visual_record["candidate_value"] = candidate.value.strip()[:80]
            value = _review_field(target, field, candidate, stopped, deadline, visual_record)
            trace.append(visual_record)
            if value is None:
                conflict_lines.add(field.index)
                continue
        elif candidate is None:
            record["result"] = "FIELD_UNRESOLVED"
            continue
        elif not matches_original_value(field, candidate):
            record.update(result="FIELD_CONFLICT", candidate_value=candidate.value.strip()[:80])
            conflict_lines.add(field.index)
            continue
        elif vision_model:
            record.update(result="FIELD_UNRESOLVED", candidate_value=candidate.value.strip()[:80])
            continue
        else:
            value = candidate.value.strip()
            record.update(result="FIELD_RECOVERED", corrected_value=value[:80])
        lines[field.index] = f"{field.prefix}{value}{field.suffix}"
        output = replace(output, text="\n".join(lines))

    if (
        not stopped.is_set()
        and not active()
        and (not output.text or any(not field.valid for field in quote_fields(output.text)))
    ):
        trace.append({"page": number, "strategy": "PAGE_DEADLINE", "result": "TimeoutExpired"})
    return output.text


def recognize_pages(
    path: Path, page_numbers: list[int], stopped: Event
) -> tuple[dict[int, str], dict]:
    pages: dict[int, str] = {}
    trace = []
    status = "UNAVAILABLE"
    prefer_paddle = settings.knowledge_ocr_engine == "paddleocr"
    paddle = prefer_paddle and PADDLEOCR_PYTHON.is_file()
    tesseract = shutil.which("tesseract") is not None
    selected_pages = page_numbers[: settings.knowledge_ocr_max_pages]
    if prefer_paddle and not paddle:
        trace.extend(
            {"page": number, "strategy": "PADDLEOCR", "result": "ENGINE_UNAVAILABLE"}
            for number in selected_pages
        )
    if shutil.which("pdftoppm") and (paddle or tesseract):
        status = "FAILED"
        with tempfile.TemporaryDirectory(prefix="pdf-ocr-") as temporary:
            for number in selected_pages:
                if stopped.is_set():
                    break
                text = _recognize_page(
                    path,
                    number,
                    Path(temporary),
                    stopped,
                    trace,
                    paddle=paddle,
                    tesseract=tesseract,
                )
                if text:
                    pages[number] = text
        if pages:
            status = "RECOVERED" if len(pages) == len(page_numbers) else "PARTIAL"
    attempts = [event for event in trace if event.get("operation") == "OCR"]
    standard = sum(event["phase"] == "STANDARD" for event in attempts)
    enhanced = len(attempts) - standard
    fallback = prefer_paddle and (
        not paddle
        or any(
            event["strategy"] == "PADDLEOCR"
            and event["result"] not in {"RECOVERED", "SUSPECT_FIELD"}
            for event in attempts
        )
    )
    logger.info(
        "knowledge.pdf_recovery",
        extra={
            "event_data": {
                "document_id": path.stem,
                "status": status,
                "attempts": len(attempts),
                "enhanced_attempts": enhanced,
                "recovered_pages": len(pages),
            }
        },
    )
    return pages, {
        "ocr_status": status,
        "ocr_attempts": len(attempts),
        "ocr_standard_attempts": standard,
        "ocr_enhanced_attempts": enhanced,
        "ocr_primary_engine": settings.knowledge_ocr_engine,
        "ocr_engine_fallback": fallback,
        "ocr_pages": sorted(pages),
        "ocr_suspect_pages": [
            number
            for number, text in pages.items()
            if any(not field.valid for field in quote_fields(text))
        ],
        "ocr_unreadable_pages": [number for number in page_numbers if number not in pages],
        "ocr_trace": trace,
    }
