#!/usr/bin/env bash
# Simulates the Magewell Ultra Encode SDI Plus output so receivers can be
# rehearsed before the real encoder is on site.
#   HEVC 1080p video (colour bars + clock) and 8 audio channels, MPEG-TS over SRT, AES-256.
#   AUDIO_MODE=pairs (default): 4 stereo AAC-LC tracks (SDI 1/2, 3/4, 5/6, 7/8)
#   AUDIO_MODE=8ch            : 1 x 8-channel AAC-LC track, no LFE (Magewell use-lfe=0)
# Each audio channel N carries a tone of N x 250 Hz so check_stream.py can prove
# channel 1..8 arrive in the right order.
#
# Usage: sim_sender.sh <receiver_host> <port> <passphrase> [latency_ms] [seconds] [video_kbps]
set -euo pipefail
HOST=${1:?receiver host}; PORT=${2:?port}; PASS=${3:?passphrase (10-79 chars)}
LAT=${4:-500}; DUR=${5:-60}; VKBPS=${6:-12000}
STREAMID=${STREAMID:-'#!::r=satfeed,m=publish'}
# '#' would be read as a URL fragment, so percent-encode the stream ID
SID_ENC=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1],safe=""))' "$STREAMID")

inputs=""
for ch in 1 2 3 4 5 6 7 8; do
  inputs+=" -f lavfi -i sine=frequency=$((ch*250)):sample_rate=48000"
done
AUDIO_MODE=${AUDIO_MODE:-pairs}
if [ "$AUDIO_MODE" = "8ch" ]; then
  # 'octagonal' = 8 full-band channels, no LFE. A 7.1 layout would put channel 4
  # in the AAC LFE element, which only carries < ~120 Hz and destroys programme audio.
  FILTER="[1:a][2:a][3:a][4:a][5:a][6:a][7:a][8:a]join=inputs=8:channel_layout=octagonal[a1]"
  AMAP=(-map "[a1]"); AKBPS=1024; ACODEC=(-c:a aac -b:a 1024k -ar 48000)
else
  FILTER="[1:a][2:a]join=inputs=2:channel_layout=stereo[a1];[3:a][4:a]join=inputs=2:channel_layout=stereo[a2];[5:a][6:a]join=inputs=2:channel_layout=stereo[a3];[7:a][8:a]join=inputs=2:channel_layout=stereo[a4]"
  AMAP=(-map "[a1]" -map "[a2]" -map "[a3]" -map "[a4]"); AKBPS=1024
  ACODEC=(-c:a aac -b:a 256k -ar 48000)
fi

# shellcheck disable=SC2086
exec ffmpeg -hide_banner -loglevel warning -re \
  -f lavfi -i "testsrc2=size=1920x1080:rate=25,drawtext=text='SIM %{localtime}':fontsize=60:x=40:y=40:fontcolor=white:box=1:boxcolor=black" \
  $inputs -t "$DUR" \
  -filter_complex "$FILTER" -map 0:v "${AMAP[@]}" \
  -c:v libx265 -preset ultrafast -tune zerolatency -b:v "${VKBPS}k" -maxrate "${VKBPS}k" -bufsize "${VKBPS}k" \
     -g 25 -keyint_min 25 -pix_fmt yuv420p -x265-params "log-level=error:repeat-headers=1" \
  "${ACODEC[@]}" \
  -f mpegts -mpegts_flags +resend_headers -muxrate $(( (VKBPS + AKBPS) * 1100 )) \
  "srt://${HOST}:${PORT}?mode=caller&latency=$((LAT*1000))&passphrase=${PASS}&pbkeylen=32&pkt_size=1316&streamid=${SID_ENC}"
