#!/usr/bin/env python3
"""Watch the SRT statistics written by receive.sh (srt-live-transmit -pf json).

The Magewell API reports session state and bitrate but not SRT link statistics
(RTT, loss, retransmits), so the receiver is where SRT health is measured.

Prints one line every --every seconds and raises alerts based on Haivision's
SRT deployment guidance:
  * latency should be at least 4 x RTT (3-4 x is the bare minimum);
  * the RTT multiplier must grow with packet loss (see recommended_latency());
  * any *dropped* packet (not recovered in time) is a visible/audible error;
  * bitrate falling under --min-mbps means the encoder or link is in trouble.

Usage:
  srt_stats_watch.py capture/srtstats_*.jsonl [--follow] [--min-mbps 10]
                     [--webhook https://...]   (JSON POST on each new alert)
"""
import argparse
import json
import sys
import time
import urllib.request

# Haivision SRT Deployment Guide: RTT multiplier vs. worst-case packet loss.
LOSS_TABLE = [(1, 3), (3, 4), (7, 6), (10, 8), (12, 8), (20, 10), (25, 13), (30, 14)]


def recommended_latency(rtt_ms, loss_pct):
    mult = 20
    for max_loss, m in LOSS_TABLE:
        if loss_pct <= max_loss:
            mult = m
            break
    # never go under 4 x RTT, and never under SRT's 120 ms default
    return max(120, round(max(mult, 4) * rtt_ms))


def follow(path, live):
    with open(path) as f:
        while True:
            line = f.readline()
            if not line:
                if not live:
                    return
                time.sleep(0.5)
                continue
            line = line.strip().rstrip(",")
            if line.startswith("{"):
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


def post(url, payload):
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:  # monitoring must never crash on a webhook failure
        print(f"  (webhook failed: {e})", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("statsfile")
    ap.add_argument("--follow", action="store_true", help="keep reading as the file grows")
    ap.add_argument("--every", type=int, default=10, help="summary interval in seconds")
    ap.add_argument("--min-mbps", type=float, default=0.0, help="alert under this bitrate")
    ap.add_argument("--webhook", help="URL to POST alerts to (Slack/Teams/ntfy etc.)")
    a = ap.parse_args()

    last_print = 0.0
    prev = None
    worst_rtt = 0.0
    alerts_seen = set()
    tot = {"pkts": 0, "lost": 0, "drop": 0, "retx": 0}
    for s in follow(a.statsfile, a.follow):
        rcv, link = s.get("recv", {}), s.get("link", {})
        rtt = float(link.get("rtt", 0))
        worst_rtt = max(worst_rtt, rtt)
        latency = float(rcv.get("msTsbPdDelay", 0))
        # srt-live-transmit counters are per reporting interval
        for k, f in (("pkts", "packets"), ("lost", "packetsLost"),
                     ("drop", "packetsDropped"), ("retx", "packetsRetransmitted")):
            tot[k] += int(rcv.get(f, 0))
        mbps = float(rcv.get("mbitRate", 0))
        loss_pct = 100.0 * tot["lost"] / max(1, tot["pkts"])
        alerts = []
        if latency and rtt and latency < 4 * rtt:
            alerts.append(f"latency {latency:.0f} ms < 4 x RTT ({rtt:.0f} ms)")
        if int(rcv.get("packetsDropped", 0)):
            alerts.append(f"{rcv['packetsDropped']} packets DROPPED (unrecovered)")
        if a.min_mbps and prev is not None and mbps < a.min_mbps:
            alerts.append(f"bitrate {mbps:.2f} Mbit/s < {a.min_mbps}")
        prev = s
        now = time.time()
        for al in alerts:
            key = al.split()[0] + al.split()[-1]
            print(f"ALERT {s.get('timepoint','')} {al}")
            if a.webhook and key not in alerts_seen:
                post(a.webhook, {"text": f"SRT ALERT {s.get('timepoint','')}: {al}"})
            alerts_seen.add(key)
        if a.follow and now - last_print >= a.every:
            last_print = now
            print(f"{s.get('timepoint','')} {mbps:6.2f} Mbit/s  RTT {rtt:6.1f} ms "
                  f"(worst {worst_rtt:.1f})  buf {rcv.get('msBuf',0)} ms  "
                  f"loss {loss_pct:.3f}%  retx {tot['retx']}  dropped {tot['drop']}")
    # end of file (not following): final report
    loss_pct = 100.0 * tot["lost"] / max(1, tot["pkts"])
    print("\n== Session summary ==")
    print(f"  packets {tot['pkts']}  lost {tot['lost']} ({loss_pct:.3f}%)  "
          f"retransmitted {tot['retx']}  dropped (unrecovered) {tot['drop']}")
    print(f"  worst RTT {worst_rtt:.1f} ms")
    print(f"  recommended SRT latency for this link: "
          f"{recommended_latency(worst_rtt, loss_pct)} ms "
          f"(Haivision RTT multiplier for {loss_pct:.2f}% loss)")
    sys.exit(1 if tot["drop"] else 0)


if __name__ == "__main__":
    main()
