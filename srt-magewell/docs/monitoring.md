# Monitoring the encoder once it is live

Two sides, because the Magewell API does not expose SRT link statistics:

| Where | Tool | Watches |
|---|---|---|
| Encoder | `scripts/magewell.py monitor` | SDI signal and format, each session's state (connected / connecting / auth error), bitrate per session, CPU temperature, encoder reachable |
| Each receiver | `scripts/receive.sh` + `scripts/srt_stats_watch.py --follow` | SRT RTT, packet loss, retransmits, **dropped packets** (= visible errors), receive buffer, bitrate |

## Encoder monitor

```bash
python3 magewell.py monitor --config ../config/paths.json \
   --every 5 --csv /var/log/magewell/encoder.csv --min-kbps 10000 \
   --webhook https://hooks.slack.com/services/...     # optional
```

Alerts (printed, and posted once to the webhook, with a "cleared" message when they end):
* encoder unreachable (network/power);
* SDI input: NO SIGNAL (satellite receiver lost lock or SDI cable);
* any enabled session not *connected* (receiver down, firewall, wrong passphrase = auth error);
* a connected session under `--min-kbps`;
* CPU at or above 85 °C (`--max-temp`).

`--once` does a single poll and exits 1 on alert, for cron or an existing NMS
(Nagios/Zabbix/PRTG "script check").

## SRT link monitor (receive side)

```bash
./receive.sh listener 9000 '<passphrase>' 800 /srv/capture       # or your decoder + srt-live-transmit relay
python3 srt_stats_watch.py /srv/capture/srtstats_*.jsonl --follow --min-mbps 10 --webhook https://...
```

What to watch:
* **RTT** creeping towards latency/4: raise latency.
* **Loss %** rising: raise latency (RTT multiplier table) and overhead.
* **Dropped > 0**: SRT could not recover packets in time = glitches on air. Act now.
* **msBuf** well under the latency: the buffer is draining (bandwidth problem).

## Running it permanently (next weeks)

* Run both monitors as services (systemd units or a small always-on box at the receive site).
* Keep CSV/JSON logs 30 days for incident review.
* Optional: Magewell Control Hub for central management of several encoders.
* Optional dashboard: feed the CSV/JSON lines to Grafana (via Telegraf/InfluxDB) for
  graphs of bitrate, RTT and loss per path.
