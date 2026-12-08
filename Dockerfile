# Targets: api (default), rag, vision
FROM python:3.12-slim AS builder
WORKDIR /build
COPY requirements.txt requirements-vision.txt ./
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt

FROM builder AS vision-builder
RUN /venv/bin/pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
    --extra-index-url https://pypi.org/simple -r requirements-vision.txt

FROM python:3.12-slim AS runtime
RUN useradd --create-home --uid 10001 casefile
WORKDIR /app
ENV PATH=/venv/bin:$PATH PYTHONPATH=/app/backend:/app PYTHONUNBUFFERED=1
COPY --chown=casefile backend backend
COPY --chown=casefile services services
COPY --chown=casefile data data
COPY --chown=casefile models models

FROM runtime AS vision
COPY --from=vision-builder /venv /venv
USER casefile
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "services.vision_app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS rag
COPY --from=builder /venv /venv
USER casefile
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "services.rag_app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS api
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr ffmpeg && rm -rf /var/lib/apt/lists/*
COPY --from=builder /venv /venv
USER casefile
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["python", "-m", "casefile.cli", "serve", "--host", "0.0.0.0", "--port", "8000"]
