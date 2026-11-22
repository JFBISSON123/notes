#!/usr/bin/env python3
"""Magewell Ultra Encode (Plus) helper: status, monitoring and applying the 3 SRT paths.

Uses the encoder's HTTP API (http://ENCODER/usapi?method=...), documented at
https://magewell.com/api-docs/ultra-encode-plus-api/ . Python 3.8+, no extra packages.

  magewell.py status  --config ../config/paths.json
  magewell.py monitor --config ../config/paths.json [--every 5] [--csv log.csv]
                      [--min-kbps 8000] [--webhook https://...]
  magewell.py apply   --config ../config/paths.json            # dry run: prints the calls
  magewell.py apply   --config ../config/paths.json --yes      # really sends them
  magewell.py raw     --config ../config/paths.json get-info   # any read method, prints JSON

`apply` only ever adds or updates the sessions named in the config; it never deletes.
Settings made in the Web UI are equally valid: the script is a convenience.
Some parameter details are not fully documented by Magewell (see docs/encoder-settings.md,
"API caveats"); check the dry-run output against your firmware before using --yes.
"""
import argparse
import csv
import hashlib
import http.cookiejar
import json
import sys
import time
import urllib.parse
import urllib.request

LIVE_STATE = {0: "ok", 22: "connected", 23: "connecting", 24: "waiting for connection",
              25: "authorizing", 27: "init", 28: "resolving DNS", 29: "address not set",
              30: "authentication error"}
RESULT_CODE = {0: "success", -1: "wrong password", 36: "wrong user/password",
               -9: "system busy", -10: "bad parameter", -14: "not found",
               -17: "login required", -35: "no signal", -44: "port in use",
               -46: "only one SRT listener allowed"}
SRT_TYPE = {"caller": 120, "listener": 121}
NET_MODE = {"mobile": 0, "ethernet": 1, "wifi": 2}


class Encoder:
    def __init__(self, host, user, password, timeout=5):
        self.base = f"http://{host}/usapi"
        self.user, self.password, self.timeout = user, password, timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def login(self):
        body = json.dumps({"id": self.user,
                           "pass": hashlib.md5(self.password.encode()).hexdigest()}).encode()
        req = urllib.request.Request(self.base + "?method=login", data=body,
                                     headers={"Content-Type": "application/json;charset=UTF-8"})
        r = json.load(self.opener.open(req, timeout=self.timeout))
        if r.get("result") != 0:
            raise RuntimeError(f"login failed: {r} ({RESULT_CODE.get(r.get('result'), '?')})")

    def call(self, method, **params):
        q = {"method": method, **{k.replace("_", "-"): v for k, v in params.items()}}
        url = self.base + "?" + urllib.parse.urlencode(q)
        r = json.load(self.opener.open(url, timeout=self.timeout))
        if r.get("result") == -17:  # session expired: log in again once
            self.login()
            r = json.load(self.opener.open(url, timeout=self.timeout))
        return r

    def url_for(self, method, **params):
        q = {"method": method, **{k.replace("_", "-"): v for k, v in params.items()}}
        return self.base + "?" + urllib.parse.urlencode(q)


def load_cfg(path):
    with open(path) as f:
        return json.load(f)


def encoder_from(cfg):
    e = cfg["encoder"]
    return Encoder(e["host"], e.get("user", "Admin"), e["password"])


def summarize(st):
    """Flatten get-status into the few fields an operator cares about."""
    sig = st.get("input-signal", {})
    sdi = sig.get("sdi", sig)  # Plus firmware nests per input; older firmware does not
    out = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "signal": "OK" if sdi.get("cx") and sdi.get("cy") else "NO SIGNAL",
        "format": f"{sdi.get('cx','?')}x{sdi.get('cy','?')}{'i' if sdi.get('interlaced') else 'p'}"
                  f"{sdi.get('frame-rate','')}",
        "audio": f"{sdi.get('sample-rate','?')}Hz ch-mask={sdi.get('channel-valid','?')}",
        "cpu_temp": st.get("cpu-temperature"),
        "sessions": [],
    }
    live = st.get("live-status", {})
    entries = live.get("live", []) if isinstance(live, dict) else live
    for s in entries or []:
        bps = s.get("main-inst-bps", s.get("cur-bps", 0)) or 0
        out["sessions"].append({
            "name": s.get("name", s.get("id")),
            "enabled": s.get("is-use", 1),
            "state": LIVE_STATE.get(s.get("result"), s.get("result")),
            "kbps": round(bps / 1000),
            "up_min": round((s.get("run-ms") or 0) / 60000, 1),
        })
    return out


def cmd_status(enc, a, cfg):
    enc.login()
    s = summarize(enc.call("get-status"))
    print(f"{s['time']}  input {s['signal']} {s['format']}  audio {s['audio']}  "
          f"CPU {s['cpu_temp']}°C")
    for x in s["sessions"]:
        print(f"  {x['name']:<16} {'on ' if x['enabled'] else 'off'} {x['state']:<24} "
              f"{x['kbps']:>6} kbit/s  up {x['up_min']} min")
    return 0


def cmd_raw(enc, a, cfg):
    enc.login()
    print(json.dumps(enc.call(a.method), indent=2))
    return 0


def post(url, text):
    try:
        req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        print(f"  (webhook failed: {e})", file=sys.stderr)


def cmd_monitor(enc, a, cfg):
    active = {}  # alert key -> first seen
    writer = None
    if a.csv:
        fh = open(a.csv, "a", newline="")
        writer = csv.writer(fh)
        if fh.tell() == 0:
            writer.writerow(["time", "signal", "format", "cpu_temp", "session", "state", "kbps"])
    logged_in = False
    while True:
        alerts = []
        try:
            if not logged_in:
                enc.login(); logged_in = True
            s = summarize(enc.call("get-status"))
        except Exception as e:
            logged_in = False
            s = None
            alerts.append(f"encoder unreachable: {e}")
        if s:
            if s["signal"] != "OK":
                alerts.append("SDI input: NO SIGNAL")
            if s["cpu_temp"] and float(s["cpu_temp"]) >= a.max_temp:
                alerts.append(f"CPU temperature {s['cpu_temp']}°C")
            line = [f"{s['time']} in {s['signal']} {s['format']} {s['cpu_temp']}°C"]
            for x in s["sessions"]:
                line.append(f"{x['name']}:{x['state']}:{x['kbps']}k")
                if x["enabled"] and x["state"] not in ("connected", "ok"):
                    alerts.append(f"{x['name']} is {x['state']}")
                if x["enabled"] and x["state"] == "connected" and a.min_kbps \
                        and x["kbps"] < a.min_kbps:
                    alerts.append(f"{x['name']} bitrate {x['kbps']} kbit/s < {a.min_kbps}")
                if writer:
                    writer.writerow([s["time"], s["signal"], s["format"], s["cpu_temp"],
                                     x["name"], x["state"], x["kbps"]])
            if writer:
                fh.flush()
            print("  ".join(line))
        now = time.time()
        for al in alerts:
            if al not in active:
                active[al] = now
                print(f"ALERT {al}")
                if a.webhook:
                    post(a.webhook, f"Magewell {cfg['encoder']['host']}: {al}")
        for al in list(active):
            if al not in alerts:
                print(f"CLEARED {al}")
                if a.webhook:
                    post(a.webhook, f"Magewell {cfg['encoder']['host']}: cleared - {al}")
                del active[al]
        if a.once:
            return 1 if alerts else 0
        time.sleep(a.every)


def plan_calls(cfg, ch_base, existing):
    """Return the list of (method, params) that applies the config."""
    calls = []
    v = cfg["video"]
    calls.append(("set-video", dict(stream=0, codec=1 if v["codec"] == "hevc" else 0,
                                    is_auto=1 if v.get("follow_input", True) else 0,
                                    kbps=v["kbps"], gop=v["gop_frames"],
                                    is_vbr=0 if v.get("cbr", True) else 1)))
    au = cfg["audio"]
    if au["mode"] == "pairs":
        calls.append(("set-audio-stream-count", {"audio-stream-count": 4}))
        for i in range(4):
            calls.append(("set-audio", dict(stream=i, channels=2, kbps=au["kbps_per_stereo_track"],
                                            ch0=2 * i + ch_base, ch1=2 * i + 1 + ch_base,
                                            use_lfe=0)))
        audio_mask = 0b1111
    else:
        calls.append(("set-audio-stream-count", {"audio-stream-count": 1}))
        p = dict(stream=0, channels=8, kbps=au["kbps_8ch_track"], use_lfe=0)
        p.update({f"ch{i}": i + ch_base for i in range(8)})
        calls.append(("set-audio", p))
        audio_mask = 0b1
    listeners = [p for p in cfg["paths"] if p["type"] == "listener"]
    if len(listeners) > 1:
        sys.exit("The Ultra Encode allows only ONE SRT Listener session.")
    for p in cfg["paths"]:
        if not 10 <= len(p["passphrase"]) <= 79:
            sys.exit(f"{p['name']}: SRT passphrase must be 10-79 characters")
        params = {"type": SRT_TYPE[p["type"]], "name": p["name"], "stream-index": 0,
                  "port": p["port"], "latency": p["latency_ms"],
                  "bandwidth": p.get("overhead_pct", 25), "aes": p.get("aes", 32),
                  "ase-word": p["passphrase"], "audio-streams": audio_mask}
        if p["type"] == "caller":
            params.update({"url": p["host"], "net-mode": NET_MODE[p.get("net", "ethernet")]})
            if p.get("stream_id"):
                params["stream-id"] = p["stream_id"]
        else:
            params["max-connection"] = 1
        if p["name"] in existing:
            calls.append(("set-server", {"id": existing[p["name"]], **params}))
        else:
            calls.append(("add-server", params))
    return calls


def cmd_apply(enc, a, cfg):
    existing = {}
    if a.yes or a.check_existing:
        enc.login()
        settings = enc.call("get-settings")
        for s in settings.get("stream-server", []) or []:
            existing[s.get("name")] = s.get("id")
        cap = enc.call("get-info").get("codec-cap", {})
        print("Encoder codec-cap (check audio-chmap for channel numbering):")
        print(json.dumps({k: cap.get(k) for k in ("audio-streams", "audio-channels",
                                                   "audio-chmap", "audio-kbps")}, indent=2))
    calls = plan_calls(cfg, a.ch_base, existing)
    for method, params in calls:
        shown = {k: ("********" if k == "ase-word" else val) for k, val in params.items()}
        print(f"{method}: {shown}")
        if a.yes:
            r = enc.call(method, **{k.replace("-", "_"): val for k, val in params.items()})
            code = r.get("result")
            print(f"   -> {code} {RESULT_CODE.get(code, '')}")
            if code != 0:
                print("Stopping at the first error. Nothing after this call was sent.")
                return 1
    if not a.yes:
        print("\nDry run only. Re-run with --yes to send these calls to the encoder.")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["status", "monitor", "apply", "raw"])
    ap.add_argument("method", nargs="?", default="get-info", help="for raw: API method")
    ap.add_argument("--config", default="../config/paths.json")
    ap.add_argument("--every", type=float, default=5)
    ap.add_argument("--once", action="store_true", help="monitor: one poll, exit 1 on alert")
    ap.add_argument("--csv")
    ap.add_argument("--min-kbps", type=int, default=0)
    ap.add_argument("--max-temp", type=float, default=85)
    ap.add_argument("--webhook")
    ap.add_argument("--yes", action="store_true", help="apply: really send the calls")
    ap.add_argument("--check-existing", action="store_true",
                    help="apply dry run: also read the encoder to update existing sessions")
    ap.add_argument("--ch-base", type=int, choices=[0, 1], default=0,
                    help="apply: numbering of SDI source channels in set-audio ch0..ch7")
    a = ap.parse_args()
    cfg = load_cfg(a.config)
    enc = encoder_from(cfg)
    fn = {"status": cmd_status, "monitor": cmd_monitor, "apply": cmd_apply, "raw": cmd_raw}
    try:
        sys.exit(fn[a.command](enc, a, cfg))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
