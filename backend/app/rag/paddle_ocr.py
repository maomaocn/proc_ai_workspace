"""Run one page in the isolated PaddleOCR interpreter."""

import json
import os
import sys
from pathlib import Path


def main() -> None:
    image, output = map(Path, sys.argv[1:])
    os.environ.update(
        PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    from paddleocr import PaddleOCR

    models = Path("/opt/paddleocr-models")
    pipeline = PaddleOCR(
        text_detection_model_name="PP-OCRv5_server_det",
        text_detection_model_dir=str(models / "PP-OCRv5_server_det_infer"),
        text_recognition_model_name="PP-OCRv5_server_rec",
        text_recognition_model_dir=str(models / "PP-OCRv5_server_rec_infer"),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        text_det_limit_side_len=960,
        text_det_limit_type="max",
        device="cpu",
        cpu_threads=1,
        enable_mkldnn=False,
    )
    (page,) = pipeline.predict(str(image))
    lines = [
        (text, [int(left), int(top), int(right - left), int(bottom - top)])
        for text, (left, top, right, bottom) in zip(
            page["rec_texts"], page["rec_boxes"], strict=True
        )
        if text.strip()
    ]
    output.write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
