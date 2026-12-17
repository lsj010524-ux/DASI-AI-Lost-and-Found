FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 DASI_HOST=0.0.0.0 DASI_DATA_DIR=/tmp/dasi-data
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-local.txt
ADD dasi-source.tar.gz /app/
RUN python tools/fetch_model.py || (echo "Model unavailable. Using rule-based fallback." && rm -rf /app/models/minilm)
COPY *.py ./
USER 10001
CMD ["python","run.py"]
