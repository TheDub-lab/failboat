# Demo and submission notes

## Included assets

- `demo/walkthrough.mp4` — 72-second silent screen recording of the real site
  doing cloud → local failover. Add **your own voiceover**; the contest rules
  require a human voiceover and disallow AI-generated narration.
- `demo/shot-1-cloud.png` — first question, served by cloud.
- `demo/shot-2-failover.png` — second question after a 429, served by local.
- `demo/shot-3-preview.png` — public-page preview mode.
- `demo/shot-4-peer-loaded.png` — a network from a second origin loaded locally.
- `demo/shot-5-peer-answer.png` — that peer network answering on the caller's router.

The recording uses a deterministic mock cloud router: it answers the first
question, then returns 429 for the rest of the session. No real key is used.
The local answers come from a real `qwen2.5:1.5b` model running in Ollama.

## Voiceover script (timed to `walkthrough.mp4`)

Read at a normal pace; the pauses in the footage are deliberate.

**0:00–0:08 — introduce**
> "This is Failboat. It's an open agentic website: the agent network is public
> JSON, it runs in the browser, and the visitor chooses the model provider."

**0:08–0:13 — BYOK**
> "I supply my own cloud key. It stays in my browser and goes only to the
> router I chose — no peer site ever sees it."

**0:13–0:28 — cloud answer**
> "The first question runs through the network: a responder, then a reviewer.
> The badge says 'cloud, ok' — the cloud model answered both turns."

**0:28–0:50 — failover**
> "Now the cloud router starts rejecting requests with a 429. Watch the badge
> flip to 'local, primary-429'. The same agents keep answering, this time on
> my own machine. The key was dropped from the retried request entirely."

**0:50–1:00 — trust**
> "The trust panel shows what happened: the key went only to my router, no
> private context was forwarded, and no peer origin was contacted."

**1:00–1:12 — preview and close**
> "For a static public page, there's an honestly labelled preview mode that
> contacts no model at all. Your agents, your keys, your hardware — even when
> the cloud disappears."

## Optional companion clip: peer linking

`demo/peer-linking.mp4` shows a second site's network loading after explicit
consent and answering on the caller's local model. The published peer is at
`https://thedub-lab.github.io/failboat-peer-site/transit`; its source is
https://github.com/TheDub-lab/failboat-peer-site. To record it locally:

```bash
uv run uvicorn scripts.peer_site:app --port 8002 --host 127.0.0.1
# then run /tmp/opencode/browser/record-peer.js (Playwright)
```

Suggested narration over that clip:

> "Peer sites are published as public JSON. Before my browser contacts one, it
> tells me the origin and purpose and asks permission. Once approved, the
> network runs here — not on the peer's server — on my router and my key. The
> peer never receives the key, and private context is not forwarded. If I deny
> an origin, or try to load the same network twice, the runtime fails closed
> with a visible error."

## Reproducing the main recording

```bash
# Terminal 1: mock cloud that succeeds twice, then returns 429
MOCK_LABEL=CLOUD MOCK_FAIL_AFTER=2 MOCK_CHAT_STATUS=429 \
  uv run uvicorn scripts.mock_ollama:app --port 11435

# Terminal 2: Failboat pointed at that mock primary
FAILBOAT_PRIMARY_BASE_URL=http://127.0.0.1:11435/v1 \
  uv run uvicorn failboat.app:app --port 8000

# Open http://localhost:8000/app/, enter any key, and ask two questions.
```

For the fully real version, use an actual cloud key in place of the mock and
run `bash scripts/setup-local.sh` for the Ollama side.

## Reproducing without a real cloud key

Use the mock commands above. The chat will show `local · primary_429` on the
second question.

## Public URL for judges

A static host cannot run the daemon, so the public site includes a clearly
labelled **Preview mode** that simulates streaming in the browser and contacts
no router. Enable it in the BYOK panel. This keeps the live site interactive
without pretending a model was called. The real failover is shown in the
video and reproduced by the repo's setup script.

For a fully live public deployment, put the daemon behind HTTPS and add the
site's origin to `FAILBOAT_ALLOWED_ORIGINS`.

## Judging criteria coverage

| Criterion | How this project addresses it |
| --- | --- |
| Technological implementation | Spec-shaped manifest + resolved 2-agent network, browser runtime, SSE streaming, BYOK, capability endpoint, fail-closed errors |
| Design | Coherent product UI: network graph, transcript, status, trust panel |
| Potential impact | Continuity when a cloud model is revoked, rate-limited, or unreachable; works with the user's own hardware |
| Quality of idea | A router-level failover is portable across every agent network and every client that speaks OpenAI's API |
