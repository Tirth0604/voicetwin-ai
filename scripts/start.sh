#!/usr/bin/env sh
# One command to run everything locally on CPU: creates .env with random secrets on first run.
set -e
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
  cp .env.example .env
  key() { python3 -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(32)).decode())"; }
  sed -i.bak -e "s|^VT_JWT_SECRET=.*|VT_JWT_SECRET=$(key)|" -e "s|^VT_MASTER_KEY=.*|VT_MASTER_KEY=$(key)|" \
    -e "s|^VT_WORKER_TOKEN=.*|VT_WORKER_TOKEN=$(key)|" .env && rm -f .env.bak
  echo "Created .env (add GROQ_API_KEY there for faster answers; it works without one)."
fi
docker compose up -d --build
echo "Starting. First run downloads the voice and language models; open http://localhost:3000"
