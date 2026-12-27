# ── TriageGraph backend ──────────────────────────────────────────────────────
FROM python:3.15-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first so code changes do not bust the layer cache.
COPY requirements.txt requirements-optional.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY data ./data

# Reports and the local incident-memory file live here.
RUN mkdir -p /app/reports /app/data
ENV TRIAGE_DATA_DIR=/app/data \
    TRIAGE_REPORTS_DIR=/app/reports

# Run as a non-root user.
RUN useradd --create-home --uid 10001 triage && chown -R triage:triage /app
USER triage

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health').read()"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
