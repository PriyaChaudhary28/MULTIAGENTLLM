FROM python:3.11-slim

# ---------- System dependencies ----------
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
    && rm -rf /var/lib/apt/lists/*

# ---------- Working directory ----------
WORKDIR /app

# ---------- Install Python dependencies first (layer cache) ----------
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ---------- Copy application source ----------
COPY . .

# ---------- Create non-root user for security ----------
RUN useradd --no-create-home --shell /bin/false appuser \
    && mkdir -p /app/faiss_index \
    && chown -R appuser:appuser /app

USER appuser

# ---------- Ports ----------
# 8000 — FastAPI application
# 8001 — Prometheus metrics endpoint
EXPOSE 8000 8001

# ---------- Healthcheck ----------
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

# ---------- Entry point ----------
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "info"]
