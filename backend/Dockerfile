FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# CPU torch first so `pip install .` doesn't pull the multi-GB CUDA build; the API itself runs
# small models (VAD, ECAPA, embeddings, reranker, local Whisper) that are fine on CPU
RUN pip install --no-cache-dir torch==2.15.0 torchaudio --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
# dependencies before the code, so a code change doesn't download them all again
RUN python -c "import tomllib; print(*tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies'], sep='\\n')" > /tmp/r.txt \
    && pip install --no-cache-dir -r /tmp/r.txt
COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic
RUN useradd -m vt && mkdir -p /data/storage /cache && chown vt /data/storage /cache
USER vt
ENV HF_HOME=/cache TORCH_HOME=/cache/torch NUMBA_CACHE_DIR=/cache/numba
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
