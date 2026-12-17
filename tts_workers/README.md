# TTS workers
The app uses `zipvoice_worker.py` (CPU, started by `docker compose up`). The two engines below are optional
extras that need 8 GB or more of memory for Docker; add them to `VT_TTS_WORKERS` to use them.

Each engine runs in its own environment because their PyTorch/transformers pins conflict.

```bash
# Chatterbox Turbo (Python 3.11)
python -m venv .venv-cb && . .venv-cb/bin/activate
pip install chatterbox-tts "setuptools<81" fastapi uvicorn   # setuptools: Perth watermarker needs pkg_resources
VT_WORKER_TOKEN=... VT_DEVICE=cuda uvicorn chatterbox_worker:app --port 8101

# Qwen3-TTS (Python 3.12)
python -m venv .venv-qw && . .venv-qw/bin/activate
pip install qwen-tts fastapi uvicorn
VT_WORKER_TOKEN=... VT_DEVICE=cuda VT_QWEN_MODEL=Qwen/Qwen3-TTS-12Hz-1.7B-Base uvicorn qwen3_worker:app --port 8102
```
