# Voiceover kit

The contest requires **your own voice** — no AI text-to-speech, no music you
don't own, and a runtime of two minutes or less. The two MP4s in this folder
are silent on purpose. Everything below is yours to read and record.

## Recommended workflow

1. Play the silent video muted on another screen (or a second monitor).
2. Record with a phone voice recorder in a quiet room — it usually sounds
   better than a laptop mic. If you prefer this machine's mic:

   ```bash
   # 75 seconds of audio from the built-in capture device
   arecord -f cd -c 1 -t wav -d 75 demo/voiceover-main.wav
   # for the peer clip: -d 40 demo/voiceover-peer.wav
   ```

3. Don't worry about perfect sync — the mux script trims to the video length.
   If your recording has leading silence, pass an offset (see below).
4. Read the script at a relaxed pace. Bold lines are the cue that something
   changes on screen. The pauses are already built into the footage.

## Clip 1 — `walkthrough.mp4` (72 seconds)

| Time | On screen | Say |
| --- | --- | --- |
| 0:00–0:08 | Site loads, network graph | "This is Failboat. An open agentic site: the agent network is public JSON, it runs in the browser, and the visitor picks the model provider." *(24 words)* |
| **0:08** | Key being entered | "I supply my own cloud key. It stays in my browser and goes only to the router I chose." *(18 words)* |
| **0:13** | First question streams | "First question. Two agents — a responder, then a reviewer. The badge says cloud, okay. The cloud model answered." *(20 words)* |
| **0:28** | Badge flips to local | "Now the cloud rejects the request with a 429. Watch the badge flip to local, primary-429. Same agents, same answer — just on my machine. The key was dropped from the retry." *(30 words)* |
| 0:50–1:00 | Trust panel | "The trust panel shows it: the key went only to my router, no private context was forwarded, no peer origin contacted." *(20 words)* |
| **1:00–1:12** | Preview mode | "On a static page, preview mode is honestly labelled and calls no model at all. Your agents, your keys, your hardware — even when the cloud disappears." *(26 words)* |

Total: about 138 words — comfortable at a normal pace.

## Clip 2 — `peer-linking.mp4` (35 seconds)

| Time | On screen | Say |
| --- | --- | --- |
| 0:00–0:05 | Failboat with peer URL | "A second site publishes an agent network as public JSON." *(9 words)* |
| **0:05** | Consent dialog | "Before my browser contacts it, Failboat names the origin and the purpose, and asks permission." *(16 words)* |
| **0:11** | Network loads | "Approved. The network is fetched and validated — it's now the active network." *(13 words)* |
| **0:15** | Peer answer streams | "It answers here, in my browser, on my router. The peer never receives my key." *(15 words)* |
| **0:25** | Trust panel | "Private context isn't forwarded. Deny an origin, or load the same network twice, and it fails closed with a visible error." *(21 words)* |

Total: about 74 words.

## Mux your audio

Name your recordings `demo/voiceover-main.wav` and
`demo/voiceover-peer.wav`, then:

```bash
bash demo/mux-voiceover.sh main
bash demo/mux-voiceover.sh peer
```

That writes `demo/final-walkthrough.mp4` and `demo/final-peer-linking.mp4`.

If your voice starts late, trim the leading silence by passing an offset in
seconds:

```bash
bash demo/mux-voiceover.sh main 0.7
```

## Before uploading

- [ ] Runtime ≤ 2:00 for each video.
- [ ] Voice is yours, audible, no AI narration.
- [ ] No copyrighted music or trademarks.
- [ ] Upload to YouTube (unlisted is fine) and paste the URL into Devpost.
- [ ] Upload `shot-2-failover.png` and `shot-4-peer-loaded.png` as screenshots.
