#!/usr/bin/env bash
# Receive one SRT path with Haivision's srt-live-transmit, record the TS and log
# SRT statistics (RTT, loss, retransmits, buffer) once per second as JSON lines.
# Install: Ubuntu/Debian `sudo apt install srt-tools`, macOS `brew install srt`.
#
# Listener (encoder is SRT Caller, paths 1 and 2):
#   receive.sh listener <port> <passphrase> [latency_ms] [out_dir]
# Caller (encoder is SRT Listener, path 3):
#   receive.sh caller <encoder_ip:port> <passphrase> [latency_ms] [out_dir]
#
# Also forwards the stream to UDP 127.0.0.1:5000 when FORWARD_UDP=1, so VLC/ffplay
# can watch it live:  ffplay udp://127.0.0.1:5000
set -euo pipefail
MODE=${1:?listener|caller}; ADDR=${2:?port or ip:port}; PASS=${3:?passphrase}
LAT=${4:-500}; OUT=${5:-./capture}
mkdir -p "$OUT"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
COMMON="latency=${LAT}&passphrase=${PASS}&pbkeylen=32"
if [ "$MODE" = listener ]; then
  SRC="srt://:${ADDR}?mode=listener&${COMMON}"
else
  SRC="srt://${ADDR}?mode=caller&${COMMON}"
fi
echo "Receiving $MODE $ADDR, latency ${LAT} ms -> $OUT/rx_$STAMP.ts (stats: $OUT/srtstats_$STAMP.jsonl)"
if [ "${FORWARD_UDP:-0}" = 1 ]; then
  # srt-live-transmit has one output, so tee the file and the UDP preview
  srt-live-transmit -a:yes -pf json -s 1000 -statsout "$OUT/srtstats_$STAMP.jsonl" \
      "$SRC" file://con | tee "$OUT/rx_$STAMP.ts" | \
      ffmpeg -v error -f mpegts -i - -c copy -f mpegts "udp://127.0.0.1:5000?pkt_size=1316"
else
  exec srt-live-transmit -a:yes -pf json -s 1000 -statsout "$OUT/srtstats_$STAMP.jsonl" \
      "$SRC" "file://con" > "$OUT/rx_$STAMP.ts"
fi
