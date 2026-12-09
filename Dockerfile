FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FUTURES_DATA_DIR=/app/data \
    MAX_SCAN_SYMBOLS=50 \
    WORKER_SCAN_INTERVAL_SEC=15

WORKDIR /app
COPY . /app
RUN python -m pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir requests beautifulsoup4 urllib3

RUN mkdir -p /app/data
VOLUME ["/app/data"]
CMD ["python", "worker.py"]
