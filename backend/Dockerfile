FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# CPU torch first so `pip install .` doesn't pull the multi-GB CUDA build; the API itself runs
# small models (VAD, ECAPA, embeddings, reranker, local Whisper) that are fine on CPU
RUN pip install --no-cache-dir torch==2.15.0 torchaudio --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir .
COPY alembic.ini ./
COPY alembic ./alembic
RUN useradd -m vt && mkdir -p /data/storage /cache && chown vt /data/storage /cache
USER vt
ENV HF_HOME=/cache TORCH_HOME=/cache/torch
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
