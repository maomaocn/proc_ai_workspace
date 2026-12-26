FROM python:3.12-slim AS ocr-models
ADD --checksum=sha256:22a33e0ba6a21425ea4192da03bf4395c9a0c67902bd924b7328fc859073045d https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-OCRv5_server_det_infer.tar /tmp/det.tar
ADD --checksum=sha256:d99be2ffd348943ab52876179168be4fb5b14f5f0812f2ae4c76d89ec2ea750a https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-OCRv5_server_rec_infer.tar /tmp/rec.tar
RUN mkdir -p /opt/paddleocr-models \
    && tar -xf /tmp/det.tar -C /opt/paddleocr-models \
    && tar -xf /tmp/rec.tar -C /opt/paddleocr-models

FROM python:3.12-slim AS ocr-python

# PaddleX imports its own LangChain integrations. Keep the OCR runtime isolated.
ARG PADDLEOCR_INDEX_URL=https://pypi.org/simple
RUN python -m venv /opt/paddleocr \
    && /opt/paddleocr/bin/pip install --no-cache-dir --index-url "$PADDLEOCR_INDEX_URL" \
        "paddleocr==3.3.2" "paddlex==3.3.13" "paddlepaddle==3.2.0" \
        "numpy==1.26.4" "pandas==2.2.3"

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_RETRIES=5

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr \
        tesseract-ocr-chi-sim tesseract-ocr-eng tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY app/__init__.py ./app/__init__.py

RUN pip install --no-cache-dir ".[dev]" \
    && rm -rf /app/app

ARG DEBIAN_MIRROR=https://deb.debian.org
RUN sed -i "s|http://deb.debian.org|$DEBIAN_MIRROR|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends libgl1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ocr-python /opt/paddleocr /opt/paddleocr
COPY --from=ocr-models /opt/paddleocr-models /opt/paddleocr-models

COPY alembic.ini ./
COPY app ./app
COPY alembic ./alembic
COPY tests ./tests
COPY docker-entrypoint.sh ./

RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
