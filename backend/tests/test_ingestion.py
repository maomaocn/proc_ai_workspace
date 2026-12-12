from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.core.errors import AppError
from app.rag.chunker import chunk_pages, semantic_chunk_pages
from app.rag.loader import ExtractedPage, extract_pages, load_document
from app.rag.pdf_parser import extract_pdf, pdf_worker_count
from app.schemas.knowledge import IndexSettings


def make_pdf(path: Path, count: int = 44) -> None:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for i in range(count):
        page = writer.add_blank_page(width=600, height=800)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 40 700 Td (Procurement policy page {i + 1}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)


@pytest.mark.parametrize("mode", ["recursive", "fixed", "overlap", "paragraph", "legacy"])
def test_splitting_preserves_source_pages_and_size(mode: str) -> None:
    text = "\n\n".join(f"第{i}条采购规定：申请人应注明用途、数量和预算。" for i in range(30))
    pages = [ExtractedPage(2, text), ExtractedPage(9, text)]
    chunks = chunk_pages(pages, 150, 30, mode)
    assert len(chunks) > 2
    assert all(0 < len(chunk.content) <= 150 for chunk in chunks)
    assert {chunk.page_number for chunk in chunks} == {2, 9}
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert chunk.content in text


def test_fixed_and_overlap_have_different_window_boundaries() -> None:
    text = "".join(chr(0x4E00 + i) for i in range(240))
    fixed = chunk_pages([ExtractedPage(1, text)], 100, 20, "fixed")
    overlap = chunk_pages([ExtractedPage(1, text)], 100, 20, "overlap")
    assert fixed[1].content == text[100:200]
    assert overlap[1].content == text[80:180]
    assert overlap[0].content[-20:] == overlap[1].content[:20]


def test_paragraph_boundaries_survive_cleaning_and_splitting() -> None:
    pages = extract_pages("policy.md", b"first paragraph\r\n\r\nsecond   paragraph")
    assert pages[0].content == "first paragraph\n\nsecond paragraph"
    chunks = chunk_pages(pages, 100, 20, "paragraph")
    assert [chunk.content for chunk in chunks] == ["first paragraph", "second paragraph"]


@pytest.mark.parametrize(
    "kwargs", [{"chunk_size": 99}, {"chunk_overlap": 700}, {"split_mode": "unknown"}]
)
def test_invalid_split_settings_fail(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        IndexSettings(**kwargs)


@pytest.mark.asyncio
async def test_semantic_splitting_uses_topic_change_and_preserves_page() -> None:
    class Provider:
        async def embed_documents(self, texts):
            assert len(texts) == 3
            return [[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]]

    chunks = await semantic_chunk_pages(
        [ExtractedPage(7, "采购需要审批。采购需要预算。食堂供应午餐。")], 100, 0.65, Provider()
    )
    assert [chunk.content for chunk in chunks] == ["采购需要审批。采购需要预算。", "食堂供应午餐。"]
    assert all(chunk.page_number == 7 for chunk in chunks)


def test_parallel_pdf_matches_serial_and_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings

    path = tmp_path / "pages.pdf"
    make_pdf(path)
    serial, serial_stats = extract_pdf(path, maximum=1, min_pages=2, pages_per_worker=20)
    parallel, stats = extract_pdf(path, maximum=2, min_pages=2, pages_per_worker=20)
    assert parallel == serial
    assert [page for page, _ in parallel] == list(range(1, 45))
    assert serial_stats["pdf_workers"] == 1
    assert stats["pdf_workers"] <= 2
    monkeypatch.setattr(settings, "knowledge_pdf_workers", 1)
    first, _ = load_document("pages.pdf", path)
    again, cached = load_document("pages.pdf", path)
    assert first == again
    assert cached["parse_cache_hit"] is True


def test_scan_only_pdf_fails_explicitly(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=600, height=800)
    writer.write(path)
    for _ in range(2):
        with pytest.raises(AppError) as exc:
            load_document("scan.pdf", path)
        assert exc.value.code == "DOCUMENT_EMPTY"


def test_ocr_retries_only_missing_pdf_pages(tmp_path, monkeypatch):
    from pypdf.generic import DecodedStreamObject, NameObject

    from app.core.config import settings
    from app.rag import loader, pdf_recovery

    path = tmp_path / "mixed.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    scan = writer.add_blank_page(width=300, height=300)
    stream = DecodedStreamObject()
    stream.set_data(b"0 0 10 10 re f")
    scan[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    monkeypatch.setattr(
        loader, "extract_pdf", lambda *_args: ([(1, "原生文字"), (2, "")], {"physical_pages": 2})
    )
    monkeypatch.setattr(settings, "knowledge_ocr_engine", "tesseract")
    monkeypatch.setattr(pdf_recovery.shutil, "which", lambda name: name)
    calls = []

    def run_tool(arguments, stopped, *, page_deadline=None):
        calls.append(arguments)
        if arguments[0] == "tesseract" and arguments[arguments.index("--psm") + 1] == "6":
            Path(arguments[2]).with_suffix(".txt").write_text("可供数量：30 台", encoding="utf-8")
        return ""

    monkeypatch.setattr(pdf_recovery, "run_tool", run_tool)
    pages, stats = load_document(path.name, path)
    assert [(page.page_number, page.content) for page in pages] == [
        (1, "原生文字"),
        (2, "可供数量：30 台"),
    ]
    assert stats["ocr_pages"] == [2] and stats["ocr_attempts"] == 2
    assert len(calls) == 3 and calls[0][1:5] == ["-f", "2", "-l", "2"]
    assert load_document(path.name, path)[1]["parse_cache_hit"]


def test_ocr_exhausts_three_standard_and_two_enhanced_attempts(tmp_path, monkeypatch):
    from threading import Event

    from app.core.config import settings
    from app.rag import pdf_recovery

    monkeypatch.setattr(settings, "knowledge_ocr_engine", "tesseract")
    monkeypatch.setattr(pdf_recovery.shutil, "which", lambda name: name)
    monkeypatch.setattr(pdf_recovery, "run_tool", lambda *_args, **_kwargs: "")
    pages, stats = pdf_recovery.recognize_pages(tmp_path / "empty.pdf", [1], Event())
    assert pages == {} and stats["ocr_status"] == "FAILED"
    assert stats["ocr_standard_attempts"] == 3
    assert stats["ocr_enhanced_attempts"] == 2
    assert [event["result"] for event in stats["ocr_trace"]] == ["NO_TEXT"] * 5
    assert [event["strategy"] for event in stats["ocr_trace"][-2:]] == [
        "TESSERACT_CONTRAST",
        "TESSERACT_SPARSE",
    ]


@pytest.mark.parametrize("first_read", ["42台", "42人台", None])
def test_paddle_ocr_first_with_bounded_image_fallback(tmp_path, monkeypatch, first_read):
    import json
    import subprocess
    from threading import Event

    from app.core.config import settings
    from app.rag import pdf_recovery

    python = tmp_path / "paddle-python"
    python.touch()
    monkeypatch.setattr(settings, "knowledge_ocr_engine", "paddleocr")
    monkeypatch.setattr(pdf_recovery, "PADDLEOCR_PYTHON", python)
    monkeypatch.setattr(pdf_recovery.shutil, "which", lambda name: name)
    renders = []

    def run_tool(arguments, stopped, *, page_deadline=None, timeout_seconds=None):
        if arguments[0] == str(python):
            assert timeout_seconds == settings.knowledge_paddleocr_timeout_seconds
            if first_read is None:
                raise subprocess.TimeoutExpired(arguments, timeout_seconds)
            lines = [
                ["单价：3190元", [25, 90, 150, 35]],
                [f"可供数量：{first_read}", [25, 130, 190, 35]],
            ]
            Path(arguments[-1]).write_text(json.dumps(lines), encoding="utf-8")
        elif arguments[0] == "pdftoppm":
            renders.append(arguments)
        elif arguments[arguments.index("--psm") + 1] in {"6", "13"}:
            Path(arguments[2]).with_suffix(".txt").write_text("可供数量：42台", encoding="utf-8")
        return ""

    monkeypatch.setattr(pdf_recovery, "run_tool", run_tool)
    pages, stats = pdf_recovery.recognize_pages(tmp_path / "mixed.pdf", [3], Event())
    assert pages[3].endswith("可供数量：42台")
    assert stats["ocr_primary_engine"] == "paddleocr"
    strategies = [row["strategy"] for row in stats["ocr_trace"]]
    if first_read == "42台":
        assert strategies == ["PADDLEOCR"]
    elif first_read == "42人台":
        assert strategies == ["PADDLEOCR", "TESSERACT_FIELD_LINE"]
        assert stats["ocr_trace"][-1]["result"] == "FIELD_RECOVERED"
        assert "-x" in renders[-1] and "单价：3190元" in pages[3]
    else:
        assert strategies == ["PADDLEOCR", "TESSERACT_PSM_3", "TESSERACT_PSM_6"]
        assert stats["ocr_trace"][0]["result"] == "TimeoutExpired"
    assert stats["ocr_engine_fallback"] is (first_read is None)


@pytest.mark.parametrize("candidate, resolves", [("42台", True), ("43台", False)])
def test_ocr_repairs_anchored_field_without_replacing_conflicting_value(
    tmp_path, monkeypatch, candidate, resolves
):
    from threading import Event

    from app.core.config import settings
    from app.rag import pdf_recovery

    monkeypatch.setattr(settings, "knowledge_ocr_engine", "tesseract")
    layout = (
        "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\ttext\n"
        "4\t1\t1\t1\t100\t200\t350\t55\t\n"
        "5\t1\t1\t1\t100\t200\t350\t55\t可供数量:42人台\n"
    )
    commands = []

    def run_tool(arguments, stopped, *, page_deadline=None):
        commands.append(arguments)
        if arguments[0] == "tesseract":
            output = Path(arguments[2])
            enhanced = arguments[arguments.index("--psm") + 1] == "13"
            text = f"可供数量：{candidate}" if enhanced else "单价：3190元\n可供数量: 42人台"
            output.with_suffix(".txt").write_text(text, encoding="utf-8")
            if not enhanced:
                output.with_suffix(".tsv").write_text(layout, encoding="utf-8")
        return ""

    monkeypatch.setattr(pdf_recovery.shutil, "which", lambda name: name)
    monkeypatch.setattr(pdf_recovery, "run_tool", run_tool)
    pages, stats = pdf_recovery.recognize_pages(tmp_path / "quote.pdf", [3], Event())
    value = candidate if resolves else "42人台"
    assert pages == {3: f"单价：3190元\n可供数量: {value}"}
    assert stats["ocr_standard_attempts"] == stats["ocr_enhanced_attempts"] == 1
    assert stats["ocr_suspect_pages"] == ([] if resolves else [3])
    assert [event["result"] for event in stats["ocr_trace"]] == [
        "SUSPECT_FIELD",
        "FIELD_RECOVERED" if resolves else "FIELD_CONFLICT",
    ]
    assert commands[2][1:5] == ["-f", "3", "-l", "3"]
    assert "-x" in commands[2] and "-y" in commands[2]
    assert stats["ocr_trace"][-1]["original_value"] == "42人台"
    assert stats["ocr_trace"][-1]["corrected_value" if resolves else "candidate_value"] == candidate


@pytest.mark.parametrize(
    "label, original, optical, visual, status",
    [
        ("可供数量", "42台", "43台", "43台", None),
        ("可供数量", "42人台", "42台", "42台", "FIELD_RECOVERED"),
        ("可供数量", "42人台", "42台", "43台", "FIELD_CONFLICT"),
        ("可供数量", "308", "30台", "30台", "FIELD_CONFLICT"),
        ("单价", "3,190元元", "3190元", "3180元", "FIELD_CONFLICT"),
        ("交货期", "5个个工作日", "5个工作日", "5个自然日", "FIELD_CONFLICT"),
        ("交货期", "5个个工作日", "5个工作日", None, "MODEL_UNAVAILABLE"),
    ],
)
def test_visual_ocr_requires_image_agreement_without_changing_quote_values(
    tmp_path, monkeypatch, label, original, optical, visual, status
):
    import subprocess
    from threading import Event

    from app.core.config import settings
    from app.rag import pdf_recovery

    monkeypatch.setattr(settings, "model_provider", "ollama")
    monkeypatch.setattr(settings, "knowledge_ocr_engine", "tesseract")
    monkeypatch.setattr(pdf_recovery.shutil, "which", lambda name: name)
    cropped = []
    visual_calls = []

    def render(_path, number, target, _size, _stopped, _deadline, bounds=None):
        if bounds:
            cropped.append((number, bounds))
            target.with_suffix(".png").write_bytes(b"original crop")

    def recognize(_target, mode, _languages, _threshold, _stopped, _deadline):
        if mode == "13":
            return pdf_recovery.OcrText(f"{label}：{optical}")
        line = f"{label}：{original}"
        return pdf_recovery.OcrText(line, lines=((line, (30, 90, 160, 35)),))

    def read_visual(target, field, _stopped, _deadline):
        assert field == label
        assert target.with_suffix(".png").read_bytes() == b"original crop"
        visual_calls.append(field)
        if visual is None:
            raise subprocess.TimeoutExpired(["visual-review"], 1)
        return visual

    monkeypatch.setattr(pdf_recovery, "_render", render)
    monkeypatch.setattr(pdf_recovery, "_recognize", recognize)
    monkeypatch.setattr(pdf_recovery, "_read_visual_field", read_visual)
    pages, stats = pdf_recovery.recognize_pages(tmp_path / "mixed.pdf", [3], Event())
    checks = [row for row in stats["ocr_trace"] if row["strategy"] == "OLLAMA_FIELD_REVIEW"]
    expected = optical if status == "FIELD_RECOVERED" else original
    assert pages[3] == f"{label}：{expected}"
    if status is None:
        assert not cropped and not visual_calls and not checks
        return
    assert visual_calls == [label]
    (row,) = checks
    assert row["result"] == status and row["page"] == 3 and row["field"] == label
    assert row["candidate_value"] == optical and row.get("model_value") == visual
    assert row["crop"]["bounds"] == list(cropped[0][1])
    assert stats["ocr_suspect_pages"] == ([] if status == "FIELD_RECOVERED" else [3])


def test_pdf_auto_workers_are_bounded() -> None:
    assert pdf_worker_count(20, 4, 40, 60) == 1
    assert pdf_worker_count(50, 4, 40, 60) <= 2
    assert pdf_worker_count(1000, 4, 40, 60) <= 4


def test_ocr_skips_reviewed_pages_and_preserves_coverage_for_other_pages(tmp_path, monkeypatch):
    from pypdf.generic import DecodedStreamObject, NameObject

    from app.core.config import settings
    from app.rag import loader

    path = tmp_path / "scan.pdf"
    writer = PdfWriter()
    for _ in range(2):
        page = writer.add_blank_page(width=300, height=300)
        stream = DecodedStreamObject()
        stream.set_data(b"0 0 10 10 re f")
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    calls = []

    def recognize_pages(_path, page_numbers, _stopped):
        calls.append(page_numbers)
        return (
            {number: f"识别结果 {number}" for number in page_numbers},
            {"ocr_status": "RECOVERED", "ocr_pages": page_numbers},
        )

    monkeypatch.setattr(loader, "recognize_pages", recognize_pages)
    monkeypatch.setattr(settings, "knowledge_ocr_engine", "tesseract")
    pages, stats = load_document(path.name, path, reviewed_pages={1})
    assert pages == [ExtractedPage(2, "识别结果 2")]
    assert stats["physical_pages"] == 2
    assert load_document(path.name, path, reviewed_pages={1})[1]["parse_cache_hit"]
    # A cache that omitted page 1 cannot serve a run without its confirmed text.
    pages, stats = load_document(path.name, path)
    assert [page.page_number for page in pages] == [1, 2]
    assert not stats["parse_cache_hit"]
    assert calls == [[2], [1, 2]]
    monkeypatch.setattr(settings, "knowledge_ocr_engine", "paddleocr")
    pages, stats = load_document(path.name, path, reviewed_pages={1})
    assert [page.page_number for page in pages] == [2]
    assert not stats["parse_cache_hit"] and calls[-1] == [2]
    assert load_document(path.name, path, reviewed_pages={1})[1]["parse_cache_hit"]


def test_pdf_recovery_subprocess_timeout_and_cancellation(monkeypatch):
    import subprocess
    import sys
    from threading import Event, Timer

    from app.core.config import settings
    from app.rag.pdf_recovery import run_tool

    cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
    monkeypatch.setattr(settings, "knowledge_ocr_tool_timeout_seconds", 0.05)
    with pytest.raises(subprocess.TimeoutExpired):
        run_tool(cmd, Event())

    monkeypatch.setattr(settings, "knowledge_ocr_tool_timeout_seconds", 10)
    cancelled = Event()
    timer = Timer(0.05, cancelled.set)
    timer.start()
    try:
        with pytest.raises(InterruptedError):
            run_tool(cmd, cancelled)
    finally:
        timer.cancel()


def test_pdf_control_characters_are_removed_before_embedding_and_sql() -> None:
    pages = extract_pages("policy.txt", "采购\x00审批\x0b制度\n\n预算\x7f规则".encode())
    assert pages[0].content == "采购审批制度\n\n预算规则"
