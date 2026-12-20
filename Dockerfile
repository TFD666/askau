FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/models
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt "psycopg[binary]==3.3.10"
# bake the embedding model into the image so containers start without network
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-m3')"
COPY askau ./askau
COPY web ./web
COPY data ./data
ENV ASKAU_STATE_DIR=/app/state ASKAU_ENV=production
RUN useradd -r -u 10001 askau && mkdir -p /app/state && chown -R askau /app
VOLUME /app/state
USER askau
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/v1/health',timeout=3)"
CMD ["uvicorn", "askau.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
