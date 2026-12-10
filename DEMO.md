# Demo and submission notes

## The two-minute demo

1. **0:00–0:15** — Show the site. "Your agents, your keys, your hardware. The
   network is described by public JSON and runs in the browser."
2. **0:15–0:40** — In the BYOK panel, enter a cloud key. Send a question.
   Point to the status panel: `served by cloud · ok`.
3. **0:40–1:10** — Clear the key (or point the primary at a dead endpoint) and
   send another question. Status flips to `local · no_primary_key` or
   `local · primary_429`. The answer still arrives.
4. **1:10–1:35** — Open the trust panel: key sent only to your router, no
   private context forwarded, no peer origins contacted.
5. **1:35–2:00** — Show `/status` and the repo: one command reproduces the
   whole setup.

## Reproducing without a real cloud key

Start the mock primary (returns 429) and a mock Ollama:

```bash
MOCK_CHAT_STATUS=429 uv run uvicorn scripts.mock_ollama:app --port 11435
uv run uvicorn scripts.mock_ollama:app --port 11434
FAILBOAT_PRIMARY_BASE_URL=http://127.0.0.1:11435/v1 \
  uv run uvicorn failboat.app:app --port 8000
```

Then open <http://localhost:8000/app/>. The chat will show `local · primary_429`.

## Public URL for judges

A static host cannot run the daemon, so the public site includes a clearly
labelled **Preview mode** that simulates streaming in the browser and contacts
no router. Enable it in the BYOK panel. This keeps the live site interactive
without pretending a model was called. The real failover is shown in the video
and reproduced by the repo's setup script.

For a fully live public deployment, put the daemon behind HTTPS and add the
site's origin to `FAILBOAT_ALLOWED_ORIGINS`.

## Judging criteria coverage

| Criterion | How this project addresses it |
| --- | --- |
| Technological implementation | Spec-shaped manifest + resolved 2-agent network, browser runtime, SSE streaming, BYOK, capability endpoint, fail-closed errors |
| Design | Coherent product UI: network graph, transcript, status, trust panel |
| Potential impact | Continuity when a cloud model is revoked, rate-limited, or unreachable; works with the user's own hardware |
| Quality of idea | A router-level failover is portable across every agent network and every client that speaks OpenAI's API |
