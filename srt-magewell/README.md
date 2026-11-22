# SRT contribution: Magewell Ultra Encode SDI Plus, HEVC + 8 audio channels, 3 paths

Ericsson satellite receiver → HD-SDI 1080i25 → **Magewell Ultra Encode SDI Plus** → HEVC + 8 channels of AAC
in MPEG-TS → **SRT (AES-256)** over 3 paths → decoders.
Built on the [Haivision SRT](https://github.com/Haivision/srt) recommendations
(latency vs RTT and loss, Caller/Listener roles, Stream ID convention, encryption,
`srt-live-transmit` for receiving and statistics).

```
Ericsson IRD ── HD-SDI 1080i25 ──► Ultra Encode SDI Plus   (HEVC 1080i25 12 Mb/s CBR, GOP 25; 4 x stereo AAC 256k)
                                      │
                                      ├─ P1 Primary   SRT Caller, Ethernet ──► receive site (Listener) ─► decoder / SRT gateway
                                      ├─ P2 Backup    SRT Caller, 4G/5G ─────► 2nd receiver (Listener) ─► decoder
                                      └─ P3 On-demand SRT Listener :8000 ◄──── any decoder with IP + port + passphrase (1 at a time)
```

## What is here

| File | What for |
|---|---|
| [docs/encoder-settings.md](docs/encoder-settings.md) | **Start here.** Every encoder setting with the reason, the 3 paths, bandwidth budget, what the device can't do |
| [docs/test-plan-wednesday.md](docs/test-plan-wednesday.md) | Step-by-step first test, and what to measure |
| [docs/monitoring.md](docs/monitoring.md) | Watching the encoder and the SRT links once live |
| `config/paths.example.json` | Your encoder + 3 paths in one file (copy to `paths.json`, never commit it) |
| `scripts/receive.sh` | Receive a path with Haivision `srt-live-transmit`: records the TS and logs SRT stats every second |
| `scripts/check_stream.py` | Checks a recording or live SRT URL: HEVC? 8 channels? levels per channel, channel order (tone test) |
| `scripts/srt_stats_watch.py` | Reads the SRT stats: RTT, loss, retransmits, drops, alerts, **recommended latency** for the link |
| `scripts/magewell.py` | Encoder API: `status`, `monitor` (alerts, CSV, webhook), `apply` (sets video, audio and the 3 SRT sessions; dry run by default) |
| `scripts/sim_sender.sh` | Stand-in for the encoder (HEVC + 8 test-tone channels over SRT) to rehearse receivers before the encoder is there |

Requirements on the receive/monitoring machine: Python 3.8+, `ffmpeg`, `srt-tools`
(`sudo apt install ffmpeg srt-tools`, or `brew install ffmpeg srt`). No Python packages.

## Key decisions (short version)

* **Source: Ericsson IRD, HD-SDI 1080i25, MPEG audio decoded to PCM.**
* **HEVC 1080i25, 12 Mbit/s CBR, GOP 25 (1 s).** Up to ~15 Mbit/s if bandwidth allows; more brings nothing for a satellite H.264 source.
* **8 audio channels as 4 stereo AAC tracks.** Works on every decoder, channel order can't
  swap. A single 8-channel AAC track is possible, but LFE must be off and channel order
  must be checked per decoder (both problems reproduced in testing).
* **Caller for P1/P2, Listener for P3.** Only one SRT Listener is allowed on this encoder,
  and it serves one decoder at a time. For many decoders, add an SRT gateway (next phase).
* **Latency starts at 800 / 1500 / 1000 ms**, then is set from measured RTT and loss
  (≥ 4 x RTT, Haivision multiplier table).
* **AES-256, a different passphrase per path.**
* The device has no SRT bonding, and the API has no SRT link stats, so redundancy is two
  independent Caller paths and link health is measured at the receivers.

## Tested here

On a bench machine (FFmpeg 6.1, libsrt 1.5.3) using the simulator in place of the encoder:
SRT Caller → `receive.sh` Listener with AES-256, HEVC 1080 + 4 stereo tracks: channel order
PASS, 0 loss/drops; auto-reconnect after the sender restarts; wrong passphrase is refused
(`BADSECRET`); `magewell.py status/monitor/apply` against a mock of the documented API.
**Not yet tested on the real encoder**: that is Wednesday's job.
