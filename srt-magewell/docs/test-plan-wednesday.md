# Wednesday 18 Nov test plan (first version)

Goal: prove HEVC video + 8 audio channels arrive correctly, encrypted, over the 3 SRT
paths, and measure the real links so latency can be set properly for operation.

## Bring

* Encoder on latest firmware, SDI from the satellite receiver, Ethernet.
* 4G/5G USB modem for path 2 (if available).
* A receive machine (Linux or Mac laptop is enough) with `ffmpeg` and `srt-tools`
  (`sudo apt install ffmpeg srt-tools` or `brew install ffmpeg srt`), plus this folder.
* The real decoder(s) you want to feed.
* Ideally a 1 kHz / channel-ident tone on SDI channels 1-8 (from the satellite receiver's
  test mode, a tone generator or an SDI embedder). If you have nothing, use the live
  programme and listen per channel.

## 0. Rehearsal (before Wednesday, no encoder needed)

On the receive machine, two terminals:

```bash
cd srt-magewell/scripts
./receive.sh listener 9000 'Rehearsal-Passphrase-01' 500 ./capture
./sim_sender.sh 127.0.0.1 9000 'Rehearsal-Passphrase-01' 500 30     # other terminal
python3 check_stream.py capture/rx_*.ts --tones                      # expect RESULT: PASS
python3 srt_stats_watch.py capture/srtstats_*.jsonl
```

Point the simulator at the receive site's public IP to rehearse the firewall rule too.

## 1. Encoder basics

1. Ericsson IRD: SDI output 1080i25, every audio pair going to the encoder set to decoded PCM, 48 kHz.
   Web UI of the encoder: Status page shows 1920x1080i 25 and the audio channels present.
2. Apply the video and audio settings from `encoder-settings.md` (4 stereo tracks).
3. `python3 magewell.py status --config ../config/paths.json` should show the input format.

## 2. Path 1 (Caller → receive site)

1. Receive site: `./receive.sh listener 9000 '<P1 passphrase>' 800 ./capture`
   (UDP 9000 forwarded to this machine if behind NAT).
2. Encoder: add SRT Caller session P1 with the settings table, enable it.
3. Encoder status shows *connected*; receiver prints "Accepted SRT source connection".
4. Let it run 10 minutes or more, then:
   `python3 check_stream.py capture/rx_*.ts` → HEVC + 8 channels, levels per channel.
5. `python3 srt_stats_watch.py capture/srtstats_*.jsonl` → note worst RTT, loss %,
   retransmits, **dropped must be 0**, and the recommended latency.

## 3. Path 2 (Caller over 4G/5G)

Same as path 1 to a second port (e.g. 9001) or a second machine, `net-mode` = mobile,
latency 1500. Run at least 15 minutes. Cellular RTT and loss change a lot, so this
measurement matters most. Test failover: pull the Ethernet cable and confirm path 2 stays up.

## 4. Path 3 (encoder Listener, a decoder calls in)

1. Encoder site: forward UDP 8000 to the encoder (only needed if the decoder is outside the LAN).
2. Receiver: `./receive.sh caller ENCODER_IP:8000 '<P3 passphrase>' 1000 ./capture`
3. Try a wrong passphrase: the connection must be refused.
4. Connect the real decoder the same way.

## 5. Audio channel test (do once per decoder type)

With a tone or ident on each SDI channel 1-8, check on the decoder output that SDI 1 comes
out on channel 1, ..., SDI 8 on channel 8. On the receive machine with test tones of
N x 250 Hz: `python3 check_stream.py capture/rx_*.ts --tones`.
If you try the 1 x 8-channel option: LFE **off**, and check channel 4 is full-band.

## 6. Decoder picture check

On each real decoder: picture correct, no combing / half-height (interlaced HEVC support),
lip-sync OK, no audio clicks. If interlaced HEVC is not handled, switch encoder Deinterlace
on and repeat.

## 7. Monitoring dry run

`python3 magewell.py monitor --config ../config/paths.json --csv encoder.csv --min-kbps 10000`
and on the receiver `python3 srt_stats_watch.py capture/srtstats_*.jsonl --follow --min-mbps 10`.
Unplug SDI for 10 s: the encoder monitor must alert NO SIGNAL and clear afterwards.

## Record for each path

| Path | Worst RTT | Loss % | Retransmits | Dropped | Recommended latency | Decoder OK? |
|---|---|---|---|---|---|---|
| P1 | | | | | | |
| P2 | | | | | | |
| P3 | | | | | | |

These numbers set the final latency and overhead for full operation.
