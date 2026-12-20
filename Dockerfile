FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/models
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt "psycopg[binary]==3.3.10"
# Embedding model (2.3 GB). BAKE_MODEL=1 (default): baked into the image, containers start offline.
# BAKE_MODEL=0: smaller image; the model comes from the /models volume (an existing Hugging Face cache, see
# docker-compose.yml HF_CACHE) or is downloaded there on first start. Light mode (ASKAU_LIGHT=1) needs no model.
ARG BAKE_MODEL=1
RUN mkdir -p /models && if [ "$BAKE_MODEL" = "1" ]; then \
      python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-m3')"; \
    else echo "skipping model bake (BAKE_MODEL=$BAKE_MODEL)"; fi
COPY askau ./askau
COPY web ./web
COPY data ./data
ENV ASKAU_STATE_DIR=/app/state ASKAU_ENV=production
RUN useradd -r -u 10001 askau && mkdir -p /app/state && chown -R askau /app /models
VOLUME /app/state
USER askau
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/v1/health',timeout=3)"
CMD ["uvicorn", "askau.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
