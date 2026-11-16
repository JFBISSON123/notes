# Encoder settings: Magewell Ultra Encode SDI Plus

These are the values to enter in the encoder's Web UI (or apply with
`scripts/magewell.py apply`). Each value says why, so you can adjust it on site.

## What the device can and cannot do (checked against Magewell's specs and API docs)

| Item | Ultra Encode SDI Plus | Consequence |
|---|---|---|
| SDI input | SD/HD/3G-SDI, up to 2048x1080p60. No 12G, no 4K input | Satellite HD feed is fine (1080i/p, 720p) |
| HEVC | Main stream only, up to 32 Mbit/s (256 kbit/s minimum) | HEVC on all 3 paths, from the main stream |
| SDI audio in | 16 embedded channels, 24-bit | You choose which 8 go out |
| Audio out | AAC: 1 x 8-channel stream + up to 7 x 2-channel streams. Opus: stereo. 16 to 1024 kbit/s | 8 channels = 4 stereo tracks **or** 1 x 8-channel track |
| SRT | Caller and Listener (no Rendezvous). AES-128/192/256. Latency 30 to 8000 ms. Stream ID on Caller. SRT library 1.5.6 (firmware 2.5.62) | All 3 paths encrypted |
| Sessions | Max 6 streaming sessions; **only 1 SRT Listener** session | 2 Caller paths + 1 Listener path fits |
| Network | 1 x Gigabit Ethernet (PoE), Wi-Fi, USB 4G/5G modem. Per-session choice of network (`net-mode`) | Path 2 can leave over a different network |
| Redundancy | No SRT bonding / socket groups (Haivision main-backup) | Redundancy = independent paths, switched at the receive side |
| API | HTTP API `http://ENCODER/usapi?method=...` | Status, bitrate and session state. **No SRT RTT/loss stats** → measured on the receiver |

Sources: [specs](https://magewell.com/tech-specs/ultra-encode-sdi-plus),
[product page](https://magewell.com/products/ultra-encode-sdi-plus),
[Plus API](https://magewell.com/api-docs/ultra-encode-plus-api/),
[Haivision SRT](https://github.com/Haivision/srt) (`docs/apps/srt-live-transmit.md`,
`docs/features/access-control.md`, `docs/API/configuration-guidelines.md`).

## The source (confirmed by JF, 16 Nov)

Ericsson satellite decoder (IRD) → **HD-SDI 1080i25**, decoded from H.264, with the
satellite's **MPEG audio decoded and embedded** in the SDI.

What this means for the settings:
* **1080i25 = 25 frames / 50 fields per second.** GOP = 25 frames (1 s). Follow input,
  so the encoder sends 1080i25 HEVC with no scaling or frame-rate change.
* **The picture has already been through H.264 on the satellite**, typically at 6-12 Mbit/s.
  12 Mbit/s HEVC gives the re-encode more room than the source had, so the generation loss
  stays invisible. There is no gain going above ~15 Mbit/s for this source.
* **Audio must leave the Ericsson as decoded PCM.** MPEG-1 Layer II (the usual DVB audio)
  is normally decoded to PCM, but Ericsson IRDs can also pass compressed audio through
  (SMPTE 337) on an SDI pair. A passthrough pair would be AAC-encoded as noise. On the
  IRD's audio output page, every pair going to the Magewell should say decoded/PCM.
* Set the IRD's SDI audio to 48 kHz (standard for SDI, matches the encoder).
* If the satellite service only carries 1 or 2 stereo programmes, the other SDI pairs
  are silent; `check_stream.py` flags silent channels so you can tell "silent at source"
  from "lost on the way".

## Before you start

* Update to the latest firmware (2.5.62 at the time of writing). It brings SRT 1.5.6
  and the audio mono/Opus options.
* Set the encoder clock (NTP) so encoder and receiver logs line up.
* Note the satellite receiver's SDI output format (resolution, i/p, frame rate) and
  what is on SDI audio channels 1 to 16.

## Video (main stream)

| Setting | Value | Why |
|---|---|---|
| Codec | **H.265 / HEVC** | Asked for; about 40% less bitrate than H.264 for the same quality |
| Resolution / frame rate | **Follow input** | No scaling = no quality loss. 1080i stays 1080i |
| Bitrate | **12 Mbit/s, CBR** | Contribution quality for 1080 HEVC. The satellite feed is already compressed, so give the re-encode more bits than the source had. Go to 15-20 Mbit/s if every path has the bandwidth (see budget below) |
| Rate control | **CBR** | SRT and Haivision both recommend a constant rate: predictable bandwidth, overhead and buffers |
| GOP | **25 frames = 1 second** for the 1080i25 source | Fast recovery and fast decoder join after an error. 2 s at most |
| Profile | Main (the only HEVC profile listed by Magewell) | |
| Deinterlace | **Off** for the first test | Keeps native 1080i25 (50 fields/s, smooth motion for sport). If a decoder shows combing or half-height pictures, it does not handle interlaced HEVC: switch Deinterlace on, which gives 1080p25 (motion less smooth, but plays everywhere) (test step 6) |
| Timecode in SEI | On if the decoders use it | Free, helps lining up recordings |
| Captions CEA-608/708 | On if the satellite feed carries them | |

## Audio: 8 channels

**Recommended: 4 stereo AAC tracks** (SDI 1/2, 3/4, 5/6, 7/8), AAC-LC, 48 kHz, 256 kbit/s each.

* Every SRT/TS decoder handles stereo AAC tracks, and channel order cannot get mixed up.
  Tested end to end with `scripts/sim_sender.sh` + `check_stream.py --tones`: PASS.
* Web UI: Audio stream count 4. Stream 1 = 2 channels from SDI 1+2, stream 2 = SDI 3+4,
  stream 3 = SDI 5+6, stream 4 = SDI 7+8. In each SRT session, tick audio streams 1 to 4.

**Alternative: 1 x 8-channel AAC track** at 1024 kbit/s (the maximum), only if your
decoder needs one 8-channel track. Two traps, both seen in testing here:

1. **Turn LFE off** (`use-lfe = 0`). With LFE on, channel 4 becomes the AAC LFE channel,
   which only carries very low frequencies. In the bench test, a 1 kHz tone on channel 4
   arrived at -71 dBFS (silent).
2. **Channel order is decoder-dependent** for 8-channel AAC. Even FFmpeg 6.1 rotated
   channels 1-3 in the bench test. Run the tone test (test plan step 5) with *your*
   decoder and remap on the encoder (`ch0..ch7`) if needed.

Firmware 2.5.62 also mentions "mono selection for audio sessions". If your decoder wants
8 separate mono tracks, check the Web UI for it, but 4 stereo tracks is the safe default.

Audio delay: leave `audio-sync-offset` at 0 and only correct it if lip-sync is measured off.

## The 3 SRT paths

| | Path 1 Primary | Path 2 Backup | Path 3 On-demand |
|---|---|---|---|
| Encoder mode | **SRT Caller** | **SRT Caller** | **SRT Listener** (port 8000) |
| Goes to | Main receive site: decoder or SRT gateway in Listener mode | Second receiver (another site, or same site on another port) | Any decoder that has IP + port + passphrase calls in |
| Network (`net-mode`) | Ethernet | 4G/5G modem (or Wi-Fi), so it survives an Ethernet/ISP failure | Ethernet |
| Latency | **800 ms** to start | **1500 ms** (cellular RTT moves a lot) | **1000 ms** |
| Overhead (bandwidth) | 25% | 25% (50% if the cellular link shows > 3% loss) | 25% |
| Encryption | AES-256 | AES-256 | AES-256 |
| Passphrase | own, 16+ random characters | own | own, the one you give out |
| Stream ID | `#!::r=satfeed,m=publish,u=p1` | `#!::r=satfeed,m=publish,u=p2` | (not used on Listener) |

Why Caller for paths 1 and 2: the receive site keeps a fixed address and one firewall rule
(UDP port forward to the listener), and the encoder can sit behind any NAT or on a cellular
modem with no inbound port. This is the setup Haivision's `srt-live-transmit` guide recommends.

Path 3 is how "any decoder with the access information" connects: the decoder is SRT
Caller to `ENCODER_PUBLIC_IP:8000` with the passphrase. Limits: **one decoder at a time**,
and the encoder's site needs a UDP 8000 port forward. To serve several decoders, send
path 1 to an SRT gateway (Haivision SRT Gateway, or open source such as MediaMTX) and let
decoders pull from it, each with its own passphrase/stream ID. That is the plan for the
"full operation" phase.

Latency rules (Haivision): at least 4 x RTT, more when there is loss
(RTT multiplier 3 at ≤1% loss, 4 at ≤3%, 6 at ≤7%, 8 at ≤12%, 10 at ≤20%).
SRT uses the higher of the sender's and receiver's latency. Set the same value at
both ends to keep it clear. After the first test, `srt_stats_watch.py` prints the
recommended latency for the link it measured.

## Bandwidth budget (per path)

| | Mbit/s |
|---|---|
| HEVC video | 12.0 |
| Audio 4 x 256 kbit/s | 1.0 |
| MPEG-TS + SRT/UDP/IP headers (~7%) | 0.9 |
| **Stream** | **~13.9** |
| SRT retransmission headroom (25% overhead) | 3.5 |
| **Peak per path** | **~17.4** |

Haivision's advice is to keep the stream at or under about 75% of the measured available
bandwidth, so plan **≥ 20 Mbit/s of upload per path**. If paths 1 and 3 share the same
Ethernet uplink, that is ≥ 40 Mbit/s up. Path 2 on cellular needs ~20 Mbit/s of
*sustained* upload; if the modem cannot hold that, put path 2 on the sub stream instead
(H.264 1080, 6-8 Mbit/s; Magewell's HEVC is main-stream only).

## Security

* AES-256 on every path. Passphrases 16+ random characters (SRT allows 10-79), different per path.
* Change the encoder's Admin password, and do not expose its web/API port (80) to the internet.
* Only path 3 needs an inbound port on the encoder side. Close it when not in use.
* Keep `config/paths.json` out of git (already in `.gitignore`).

## API caveats (for `magewell.py apply`)

Magewell's API pages do not fully document a few details. The script prints every call
in dry-run mode first so you can compare with your firmware:

* `set-audio ch0..ch7`: whether SDI channels are numbered from 0 or 1 (`--ch-base`).
  `apply` prints `codec-cap.audio-chmap` from the encoder to help decide. The tone test settles it.
* SRT Caller `url`: documented as the destination address; the script sends the host name/IP only.
* The `set-video` parameters follow the documented names (`codec`, `is-auto`, `kbps`, `gop`, `is-vbr`).

Configuring in the Web UI is just as good for Wednesday; use the script once the
values are final, so the setup can be re-applied identically.
