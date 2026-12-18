#!/bin/bash
cd "$(dirname "$0")/.."
. .venv/bin/activate
while true; do
  running=$(pgrep -f "crawler/crawl.py" >/dev/null && echo 1 || echo 0)
  python -m askau.ingest.build --snapshot snapshot --out data > logs/build.log 2>&1
  python -m askau.retrieval.index build --data data > logs/index.log 2>&1
  echo "$(date -u +%H:%M) cycle done running=$running $(grep -c . data/chunks.jsonl)" >> logs/pipeline.log
  [ "$running" = "0" ] && break
  sleep 30
done
echo "FINAL DONE" >> logs/pipeline.log
