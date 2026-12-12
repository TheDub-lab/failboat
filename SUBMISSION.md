# Devpost submission — Open Agentic Web Challenge

Everything below is ready to paste. Replace the two bracketed placeholders.

## Title

**Failboat — your agents, your keys, your hardware**

## Tagline / short description

An open agentic site whose agents keep working when the cloud model does not:
a BYOK router that fails over from any cloud provider to a model running on
your own machine.

## Description

Personal agents are converging on a handful of closed platforms. If a provider
revokes a key, rate-limits you, or disappears, the agent stops working — and
the user has no say in where inference happens.

Failboat makes inference a replaceable part of the agent network instead of a
dependency on one company. It is an ordinary OpenAI-compatible endpoint that
tries the visitor's cloud router first and, on a timeout or failure, retries
the same request against the visitor's own Ollama model with **no credential
attached**. The agent network sees one router and cannot tell or care which
backend answered. Response headers make the decision observable.

The site itself follows the worldwide agentic web MVP profile: a public
`agent-manifest.json`, a resolved data-only two-agent network, browser-side
execution, visitor-selected BYOK, and a consent-gated protocol for loading a
network published by another origin. A peer network is fetched as public JSON
and runs in the caller's browser on the caller's router — the peer never
receives the key, private context is never forwarded, and invalid graphs,
denied origins, cycles, and over-budget work fail closed with visible errors.

The result is a web of agents that is portable across providers, hostable on
ordinary static pages, and resilient to exactly the failure mode this
challenge is about: losing access to an intelligent model you relied on.

## Live site

`https://thedub-lab.github.io/failboat/`

## Peer site

`https://thedub-lab.github.io/failboat-peer-site/transit`

## Demo video

`[PASTE YOUTUBE URL HERE]` — 72-second narrated walkthrough of cloud → local
failover. A 35-second companion clip covers peer linking.

## Screenshots

Upload `demo/shot-2-failover.png` and `demo/shot-4-peer-loaded.png`.

## Source code

- Main project: https://github.com/TheDub-lab/failboat
- Peer site: https://github.com/TheDub-lab/failboat-peer-site

## Built with

Python, FastAPI, httpx, JavaScript (ES modules), HTML, CSS, JSON, Server-Sent
Events, CORS, Ollama, GitHub Pages, OpenCode.

## Notes for the judges

- **Technological implementation:** spec-shaped manifest and resolved agent
  graph; browser runtime with streaming, validation, and typed errors; BYOK
  with key redaction; capability endpoint; fifteen automated Python tests and
  eight Node protocol tests.
- **Design:** a complete product surface — network graph, streaming
  transcript, live backend status, and a trust panel that shows exactly where
  the key went.
- **Potential impact:** agents keep working when a cloud model is revoked or
  unreachable. Anyone can reproduce it with one setup script and a small local
  model.
- **Quality of idea:** failover belongs in the router, so it benefits every
  agent network and every client that speaks the OpenAI API — not just this
  one site.
