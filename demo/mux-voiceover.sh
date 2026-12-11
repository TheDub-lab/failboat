#!/usr/bin/env bash
# Put your recorded narration onto the silent demo video.
#
#   bash demo/mux-voiceover.sh main [audio-offset-seconds]
#   bash demo/mux-voiceover.sh peer [audio-offset-seconds]
#
# Expects demo/voiceover-main.wav or demo/voiceover-peer.wav.
# Writes demo/final-walkthrough.mp4 or demo/final-peer-linking.mp4.
set -euo pipefail
cd "$(dirname "$0")/.."

name="${1:-main}"
offset="${2:-0}"

case "$name" in
  main)
    video="demo/walkthrough.mp4"
    audio="demo/voiceover-main.wav"
    out="demo/final-walkthrough.mp4"
    ;;
  peer)
    video="demo/peer-linking.mp4"
    audio="demo/voiceover-peer.wav"
    out="demo/final-peer-linking.mp4"
    ;;
  *)
    echo "usage: $0 main|peer [audio-offset-seconds]" >&2
    exit 1
    ;;
esac

if [ ! -f "$audio" ]; then
  echo "Missing $audio — record your voice first (see demo/VOICEOVER.md)." >&2
  exit 1
fi

ffmpeg -y -loglevel warning \
  -i "$video" \
  -ss "$offset" -i "$audio" \
  -af "highpass=f=80,lowpass=f=9000,volume=1.2,aresample=48000" \
  -c:v copy -c:a aac -b:a 128k -shortest \
  "$out"

echo "Wrote $out"
