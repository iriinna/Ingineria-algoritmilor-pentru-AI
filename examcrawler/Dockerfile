FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EXAMCRAWLER_HOME=/app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-ron \
        tesseract-ocr-eng \
        poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt pyproject.toml README.md ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install chromium

COPY config ./config
COPY examcrawler ./examcrawler
COPY examples ./examples
RUN pip install --no-cache-dir --no-deps .

RUN mkdir -p /app/data /app/logs /app/reports

ENTRYPOINT ["python", "-m", "examcrawler"]
CMD ["--help"]
