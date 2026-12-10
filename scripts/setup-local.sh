#!/usr/bin/env bash
# Set up a real local model for the Failboat demo.
# Safe to re-run. Prefers the project-local Ollama binary, then PATH, then
# Ollama's official installer (which needs sudo).
set -euo pipefail

cd "$(dirname "$0")/.."
MODEL="${FAILBOAT_LOCAL_MODEL:-qwen2.5:1.5b}"
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11434}"
export OLLAMA_MODELS="${OLLAMA_MODELS:-$PWD/.tools/models}"

if [ -x .tools/bin/ollama ]; then
  OLLAMA=.tools/bin/ollama
elif command -v ollama >/dev/null 2>&1; then
  OLLAMA=ollama
else
  echo "Ollama not found. Review the installer first:"
  echo "  curl -fsSL https://ollama.com/install.sh | less"
  curl -fsSL https://ollama.com/install.sh | sh
  OLLAMA=ollama
fi

if ! curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Starting ollama serve in the background (log: /tmp/failboat-ollama.log)"
  nohup env OLLAMA_HOST="$OLLAMA_HOST" OLLAMA_MODELS="$OLLAMA_MODELS" \
    "$OLLAMA" serve >/tmp/failboat-ollama.log 2>&1 &
fi

echo "Pulling $MODEL (small enough for CPU / low-VRAM machines)..."
"$OLLAMA" pull "$MODEL"

echo "Warming up the model (first load takes a few seconds)..."
"$OLLAMA" run "$MODEL" "Say ready." >/dev/null

echo
echo "Ready. Now run:"
echo "  uv run uvicorn failboat.app:app --port 8000"
echo "and open http://localhost:8000/app/"
