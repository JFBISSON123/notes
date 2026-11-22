#!/usr/bin/env python3
"""Check an SRT/MPEG-TS contribution feed from the Magewell Ultra Encode.

Works on a recorded .ts file or directly on an SRT URL, for example
  srt://ENCODER_IP:8000?mode=caller&passphrase=...&pbkeylen=32&latency=500000
(ffmpeg/ffprobe take latency in microseconds).

It reports:
  * every stream in the TS (codec, profile, resolution, frame rate, scan type,
    audio channels, layout, sample rate, bitrate);
  * PASS/FAIL against the target profile: HEVC video + 8 audio channels;
  * the level of each audio channel (RMS and peak dBFS), flagging silent ones;
  * with --tones: which test tone (N x 250 Hz) arrives on each channel, to prove
    that SDI channel 1..8 arrive as channel 1..8 at the decoder (channel order).

Needs only ffmpeg/ffprobe on the PATH and Python 3.8+. No extra packages.
"""
import argparse
import json
import math
import struct
import subprocess
import sys

SR = 48000


def probe(src, timeout):
    cmd = ["ffprobe", "-v", "error", "-show_streams", "-show_format",
           "-of", "json", src]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        sys.exit("ffprobe failed: " + out.stderr.strip())
    return json.loads(out.stdout)


def read_audio(src, stream_index, seconds, channels, timeout):
    """Decode `seconds` of one audio stream to 32-bit float, all channels."""
    cmd = ["ffmpeg", "-v", "error", "-i", src, "-map", f"0:{stream_index}",
           "-t", str(seconds), "-ac", str(channels), "-ar", str(SR),
           "-f", "f32le", "-acodec", "pcm_f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, timeout=timeout).stdout
    n = len(raw) // 4
    samples = struct.unpack(f"<{n}f", raw[:n * 4])
    return [samples[c::channels] for c in range(channels)]


def db(x):
    return -120.0 if x <= 1e-6 else 20 * math.log10(x)


def goertzel_power(xs, freq):
    k = 2 * math.cos(2 * math.pi * freq / SR)
    s1 = s2 = 0.0
    for x in xs:
        s0 = x + k * s1 - s2
        s2, s1 = s1, s0
    return s1 * s1 + s2 * s2 - k * s1 * s2


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help=".ts file or srt:// URL")
    ap.add_argument("--channels", type=int, default=8,
                    help="expected audio channels in total (default 8)")
    ap.add_argument("--seconds", type=float, default=3.0,
                    help="audio to analyse (default 3 s)")
    ap.add_argument("--tones", action="store_true",
                    help="identify the N x 250 Hz test tone on each channel")
    ap.add_argument("--silence-db", type=float, default=-60.0,
                    help="RMS below this is reported as silent (default -60 dBFS)")
    ap.add_argument("--timeout", type=int, default=60)
    a = ap.parse_args()

    info = probe(a.source, a.timeout)
    streams = info.get("streams", [])
    ok = True
    print("== Streams ==")
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    for s in video:
        print(f"  #{s['index']} video {s.get('codec_name')} {s.get('profile','')} "
              f"{s.get('width')}x{s.get('height')} {s.get('r_frame_rate')} "
              f"field_order={s.get('field_order','?')} pix_fmt={s.get('pix_fmt')}")
    for s in audio:
        print(f"  #{s['index']} audio {s.get('codec_name')} {s.get('profile','')} "
              f"{s.get('channels')}ch {s.get('channel_layout','')} "
              f"{s.get('sample_rate')} Hz lang={s.get('tags',{}).get('language','-')}")
    br = info.get("format", {}).get("bit_rate")
    if br:
        print(f"  overall bitrate ~ {int(br)/1e6:.2f} Mbit/s")

    print("\n== Target check ==")
    if not video:
        print("  FAIL no video stream"); ok = False
    elif video[0].get("codec_name") != "hevc":
        print(f"  FAIL video is {video[0].get('codec_name')}, expected hevc"); ok = False
    else:
        print("  PASS video is HEVC")
    total_ch = sum(int(s.get("channels", 0)) for s in audio)
    if total_ch < a.channels:
        print(f"  FAIL {total_ch} audio channels found, expected {a.channels}"); ok = False
    else:
        print(f"  PASS {total_ch} audio channels in {len(audio)} track(s)")

    print("\n== Audio channels ==")
    found_order = []
    ch_no = 0
    for s in audio:
        nch = int(s.get("channels", 0))
        if not nch:
            continue
        chans = read_audio(a.source, s["index"], a.seconds, nch, a.timeout)
        for c, xs in enumerate(chans):
            ch_no += 1
            if not xs:
                print(f"  ch{ch_no}: no samples decoded"); ok = False
                continue
            rms = math.sqrt(sum(x * x for x in xs) / len(xs))
            peak = max(abs(x) for x in xs)
            line = (f"  ch{ch_no} (track #{s['index']} ch{c+1}): "
                    f"RMS {db(rms):6.1f} dBFS  peak {db(peak):6.1f} dBFS")
            if db(rms) < a.silence_db:
                line += "  SILENT"
            if a.tones:
                seg = xs[:SR]  # 1 s is plenty for Goertzel
                powers = {n: goertzel_power(seg, n * 250) for n in range(1, 9)}
                best = max(powers, key=powers.get)
                found_order.append(best)
                line += f"  tone {best*250} Hz = source ch{best}"
                if best != ch_no:
                    line += "  <-- MISMATCH"
            print(line)

    if a.tones:
        print()
        if found_order == list(range(1, len(found_order) + 1)):
            print("  PASS channel order 1..%d is preserved" % len(found_order))
        else:
            print("  FAIL channel order is", found_order,
                  "- remap on the encoder (set-audio ch0..ch7) or the decoder")
            ok = False

    print("\nRESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
