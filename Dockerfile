# One Dockerfile, two targets. The dataset is copied ONLY into the master image;
# worker images get the OCR stack but never see the images on disk.
#   docker build --target master -t ocr-master .
#   docker build --target worker -t ocr-worker .

FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY common/__init__.py common/protocol.py common/config.py ./common/

FROM base AS master
COPY master.py master_config.txt ./
COPY dataset ./dataset
EXPOSE 5000
CMD ["python", "master.py", "master_config.txt"]

FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY common/preprocessing.py common/ocr_engine.py ./common/
COPY eng.traineddata worker.py ./
COPY docker/worker_config.txt ./worker_config.txt
CMD ["python", "worker.py", "worker_config.txt"]
