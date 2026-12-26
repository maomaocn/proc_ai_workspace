"""Parse PDF page ranges in isolated spawn processes, preserving physical page numbers."""

import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from pypdf import PdfReader


def pdf_worker_count(page_count: int, maximum: int, min_pages: int, pages_per_worker: int) -> int:
    if page_count < min_pages or maximum == 1:
        return 1
    return min(
        maximum, os.cpu_count() or 1, page_count, max(2, math.ceil(page_count / pages_per_worker))
    )


def _extract_range(path: str, start: int, end: int) -> list[tuple[int, str]]:
    # Reader objects never cross a process boundary or get shared between threads.
    with PdfReader(path) as reader:
        return [(i + 1, reader.pages[i].extract_text() or "") for i in range(start, end)]


def extract_pdf(
    path: Path, maximum: int, min_pages: int, pages_per_worker: int
) -> tuple[list[tuple[int, str]], dict]:
    with PdfReader(path) as reader:
        count = len(reader.pages)
        if count == 0:
            raise ValueError("PDF has no pages")
        workers = pdf_worker_count(count, maximum, min_pages, pages_per_worker)
        if workers == 1:
            pages = [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
        else:
            pages = []
    if workers > 1:
        span = math.ceil(count / workers)
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            futures = [
                pool.submit(_extract_range, str(path), start, min(start + span, count))
                for start in range(0, count, span)
            ]
            try:
                for future in as_completed(futures):
                    pages.extend(future.result())
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
    pages.sort(key=lambda page: page[0])
    if [number for number, _ in pages] != list(range(1, count + 1)):
        raise ValueError("Incomplete or duplicate PDF pages")
    return pages, {"physical_pages": count, "pdf_workers": workers}
