"""Compare serial and bounded process PDF extraction, including process startup cost."""

import argparse
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.rag.pdf_parser import extract_pdf  # noqa: E402


def run(args):
    source = Path(args.source).expanduser().resolve()
    result = {"source": source.name, "runs": []}
    digests = set()
    for _ in range(args.repeats):
        for maximum in [1, args.workers]:
            before = time.perf_counter()
            pages, stats = extract_pdf(source, maximum, 40, 60)
            duration = time.perf_counter() - before
            digests.add(hashlib.sha256(json.dumps(pages).encode()).hexdigest())
            result["runs"].append(
                {"maximum": maximum, "duration_s": round(duration, 4), **stats}
            )
    result["identical_pages"] = len(digests) == 1
    serial = statistics.mean(
        row["duration_s"] for row in result["runs"] if row["maximum"] == 1
    )
    parallel = statistics.mean(
        row["duration_s"] for row in result["runs"] if row["maximum"] != 1
    )
    result["serial_mean_s"] = round(serial, 4)
    result["parallel_mean_s"] = round(parallel, 4)
    result["speedup"] = round(serial / parallel, 3)
    Path(args.output).write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["identical_pages"]:
        raise RuntimeError("serial and parallel page output differ")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--workers", type=int, choices=[2, 3, 4], default=4)
    parser.add_argument("--output", required=True)
    run(parser.parse_args())
