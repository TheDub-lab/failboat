# Failboat

**An OpenAI-compatible router that keeps your agents working when the cloud model doesn't.**

Failboat is a single endpoint that tries your cloud model first and, on a timeout or failure,
silently retries the same request against **your own local Ollama model** — with no key attached.
Your agent network sees one OpenAI-compatible router and doesn't need to know which backend answered.

It was built for the [Open Agentic Web Challenge](https://cognizant-agenticweb.devpost.com/):
agents should run on infrastructure the user controls, not depend on any one provider.

## Why

- **Continuity:** revoke a key, hit a rate limit, lose the network — agents keep running locally.
- **Portability:** it's an ordinary OpenAI-compatible `/v1` endpoint. It works with the nsDeploy
  browser runtime's BYOK profile and any other client that speaks that API.
- **Key hygiene:** the visitor's key is read from the request and forwarded **only** to the primary.
  It is never logged, stored, put in a URL, or sent to a peer site.
- **Honest failures:** if the local model also fails, you get a clear error — never a fake success.
  A stream that dies *after* the first token ends with an explicit error event (and `/status` shows `stream_interrupted`); it cannot be failed over, and the demo UI shows the answer as incomplete rather than finished.

## Quick start

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
uv run uvicorn failboat.app:app --reload --port 8000
```

Open <http://localhost:8000/app/> for the demo site, or hit `GET /status`.

### Install and configure Ollama

```bash
bash scripts/setup-local.sh   # installs (if needed), starts Ollama, pulls a small model
uv run uvicorn failboat.app:app --port 8000
```

The setup script prefers a project-local binary at `.tools/bin/ollama` (useful when
you don't have sudo) and keeps models in `.tools/models`. It also warms the model so
the first request isn't slow. On this machine we use `qwen2.5:1.5b` on CPU.

Ollama exposes an OpenAI-compatible API at `http://localhost:11434/v1` by default.
Failboat talks to it server-side, so you do **not** need to set `OLLAMA_ORIGINS`.
A cold model load can take several seconds; `FAILBOAT_LOCAL_FIRST_TOKEN_TIMEOUT`
defaults to 120s so the local path isn't cut short during startup.

## Configuration

All settings use the `FAILBOAT_` prefix and can be set in a `.env` file or the environment.

| Variable | Default | Purpose |
| --- | --- | --- |
| `FAILBOAT_PRIMARY_BASE_URL` | `https://api.openai.com/v1` | Cloud router base URL. Empty disables primary. |
| `FAILBOAT_PRIMARY_MODEL` | `gpt-4o-mini` | Reported model id for the cloud path. |
| `FAILBOAT_LOCAL_BASE_URL` | `http://localhost:11434/v1` | Ollama OpenAI-compatible base URL. |
| `FAILBOAT_LOCAL_MODEL` | `qwen2.5:1.5b` | Model used when failing over. |
| `FAILBOAT_FIRST_TOKEN_TIMEOUT` | `8` | Seconds allowed before the first cloud token. |
| `FAILBOAT_STREAM_IDLE_TIMEOUT` | `60` | Longest silence tolerated mid-stream. |
| `FAILBOAT_REQUEST_TIMEOUT` | `60` | Total wait for a non-streaming cloud response. |
| `FAILBOAT_LOCAL_FIRST_TOKEN_TIMEOUT` | `120` | Seconds allowed for a cold local model to load. |
| `FAILBOAT_CONNECT_TIMEOUT` | `3` | Connection timeout. |
| `FAILBOAT_FALLBACK_STATUSES` | `401,403,408,429,500,502,503,504` | Statuses that trigger failover. |
| `FAILBOAT_SKIP_PRIMARY_WITHOUT_KEY` | `true` | Go straight to local if no key is supplied. |
| `FAILBOAT_ALLOWED_ORIGINS` | localhost:5173, localhost:8000 | Browser origins allowed to call the router. |

Example:

```bash
FAILBOAT_PRIMARY_BASE_URL=https://api.openai.com/v1 \
FAILBOAT_LOCAL_MODEL=qwen2.5:1.5b \
uv run uvicorn failboat.app:app --port 8000
```

## Peer linking

A conforming agent site can load another site's published network into **your**
browser and run it on **your** router. In the demo UI, enter a peer URL such as:

```
http://127.0.0.1:8002/transit
```

The last path component is the network name; the preceding path is the site base
whose `agent-manifest.json` is fetched. Starting the included peer site:

```bash
uv run uvicorn scripts.peer_site:app --port 8002 --host 127.0.0.1
```

A published version is also available at:

```
https://thedub-lab.github.io/failboat-peer-site/transit
```

The runtime follows the spec's trust boundary:

- **Consent first** — a dialog names the origin and purpose before any fetch.
- **Exact name match** — a missing network fails visibly; it never picks another.
- **Caller-owned inference** — the peer inherits your router and model. No key is
  ever attached to a request sent to the peer origin, and peer router metadata
  cannot override yours.
- **Private context off** — no `sly_data` is forwarded across sites.
- **Bounded** — remote fetches, agent invocations, composition depth, and elapsed
  time are capped; invalid graphs, denied origins, cycles, and over-budget work
  fail closed with visible errors.

Pure protocol helpers live in `site/peer.js` and are covered by
`node --test tests/test_peer.mjs`.

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/v1/chat/completions` | OpenAI-compatible chat. Streams SSE. |
| `GET` | `/v1/models` | Declares both the cloud and local model ids. |
| `GET` | `/status` | Last backend, reason, counts. **Never contains keys.** |
| `GET` | `/health` | Probes both upstreams; `ready` reflects local availability. |
| `GET` | `/capabilities` | Local model size/tier for capability negotiation. |

Response headers `X-Served-By` (`cloud`, `local`, or `none`) and `X-Failboat-Reason`
(`ok`, `primary_429`, `primary_timeout`, `no_primary_key`, …) make the decision observable.

## Demo

1. Start Ollama with a small model and start Failboat.
2. In the demo site, enter a cloud key and ask a question → status shows **served by cloud**.
3. Remove the key (or set `FAILBOAT_PRIMARY_BASE_URL` to a dead URL) and ask again →
   status flips to **served by local**, and the answer still arrives.
4. Open the trust panel to see which backend answered and that no key was sent to a peer.

## Tests

Tests use a mock upstream, so they need neither a real key nor Ollama:

```bash
uv run pytest -q
```

They cover cloud success, failover on 429/timeout, credential stripping, no-key behavior,
client errors that must *not* fail over, and credential redaction from logs and status.

## Spec notes

Failboat implements the pluggable-inference and BYOK parts of the
[worldwide agentic web MVP spec](https://github.com/cognizant-ai-labs/agentic-web/blob/main/docs/worldwide_agentic_web_mvp_spec.md):

- The agent network is independent of the inference service — the router can change without
  changing the graph.
- A visitor-selected key stays in their browser and is attached only to requests sent to the
  selected router. A peer site cannot replace the router or receive the key.
- Private context is not forwarded by the router; the agent network controls that explicitly.
- Fail-closed: an unresolvable or failing backend produces a visible error, never a false success.
