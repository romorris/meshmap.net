#!/usr/bin/env python3
"""Download the public MeshCore map and write website/meshcore_nodes.json.

https://map.meshcore.io/api/v1/nodes needs no API key, but the payload is about
60 MB and Access-Control-Allow-Origin is only https://map.meshcore.dev, so a
browser on this map cannot read it. Run this on the host that serves MeshMap
(next to nginx). It keeps nodes heard within --max-age-days and atomically
replaces a slim JSON file nginx can serve same-origin.

Node roles follow the upstream map: 1 companion/client, 2 repeater,
3 room server, 4 sensor. Anything else is stored as 0.

Slim node fields: k public key, n name, t role, a latitude, o longitude,
h last heard (Unix seconds), and optional radio settings f/b/s/c
(MHz, kHz, spreading factor, coding rate).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone

UPSTREAM_URL = "https://map.meshcore.io/api/v1/nodes?binary=0"
SOURCE = "https://map.meshcore.io/api/v1/nodes"
USER_AGENT = "meshmap-meshcore-fetch/1.0 (+https://github.com/romorris/meshmap.net)"
DEFAULT_MAX_AGE_DAYS = 90
MAX_BYTES = 250_000_000
HEX = set("0123456789abcdef")


def parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def clean_name(name):
    if not isinstance(name, str):
        return ""
    chars = []
    for char in name:
        if char in "\n\r\t":
            chars.append(" ")
        elif ord(char) < 32:
            continue
        else:
            chars.append(char)
    return " ".join("".join(chars).split())[:80]


def compact_number(value):
    if value is None or not math.isfinite(value):
        return None
    rounded = round(value, 5)
    if abs(rounded - round(rounded)) < 1e-9:
        return int(round(rounded))
    return rounded


def radio_value(params, key):
    if not isinstance(params, dict) or key not in params:
        return None
    try:
        return compact_number(float(params[key]))
    except (TypeError, ValueError):
        return None


def slim_node(node, now, max_age_seconds):
    if not isinstance(node, dict):
        return None
    key = node.get("public_key")
    if not isinstance(key, str):
        return None
    key = key.strip().lower()
    if not 16 <= len(key) <= 128 or any(char not in HEX for char in key):
        return None
    try:
        lat = float(node.get("adv_lat"))
        lon = float(node.get("adv_lon"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon):
        return None
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        return None
    heard = (
        parse_time(node.get("last_advert"))
        or parse_time(node.get("updated_date"))
        or parse_time(node.get("inserted_date"))
    )
    if heard is None:
        return None
    if max_age_seconds is not None and (now - heard).total_seconds() > max_age_seconds:
        return None
    try:
        role = int(node.get("type"))
    except (TypeError, ValueError):
        role = 0
    if role not in (1, 2, 3, 4):
        role = 0
    item = {
        "k": key,
        "n": clean_name(node.get("adv_name")),
        "t": role,
        "a": round(lat, 5),
        "o": round(lon, 5),
        "h": int(heard.timestamp()),
    }
    params = node.get("params") if isinstance(node.get("params"), dict) else {}
    for field, param in (("f", "freq"), ("b", "bw"), ("s", "sf"), ("c", "cr")):
        number = radio_value(params, param)
        if number is not None:
            item[field] = number
    return item


def build_payload(raw_nodes, now, max_age_days):
    if isinstance(raw_nodes, dict):
        for key in ("nodes", "data", "result"):
            if isinstance(raw_nodes.get(key), list):
                raw_nodes = raw_nodes[key]
                break
    if not isinstance(raw_nodes, list):
        raise ValueError("MeshCore payload is not a list of nodes")
    max_age_seconds = None if max_age_days <= 0 else max_age_days * 86400
    slim = {}
    for node in raw_nodes:
        item = slim_node(node, now, max_age_seconds)
        if item:
            slim[item["k"]] = item
    nodes = sorted(slim.values(), key=lambda item: item["k"])
    digest = hashlib.sha256(
        json.dumps(nodes, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return {
        "v": 1,
        "source": SOURCE,
        "fetched": int(now.timestamp()),
        "maxAgeDays": int(max_age_days) if float(max_age_days).is_integer() else max_age_days,
        "count": len(nodes),
        "digest": digest,
        "nodes": nodes,
    }


def atomic_write(path, payload):
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    # Same shape as meshobserv's CreateTemp files (meshcore_nodes.json + random suffix),
    # so website/meshcore_nodes.json* in .gitignore covers the in-progress write.
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path), dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def fetch_upstream(url, timeout):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        length = response.headers.get("Content-Length")
        if length and length.isdigit() and int(length) > MAX_BYTES:
            raise RuntimeError(f"upstream payload is larger than {MAX_BYTES} bytes")
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise RuntimeError(f"upstream payload is larger than {MAX_BYTES} bytes")
        encoding = (response.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
    return json.loads(raw)


def acquire_lock(path):
    import fcntl

    digest = hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()
    lock_path = os.path.join(tempfile.gettempdir(), f"meshmap-meshcore-{digest}.lock")
    handle = open(lock_path, "a", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def self_test():
    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    recent = {
        "public_key": "A" * 64,
        "type": 2,
        "adv_name": " Palm \n Relay \x00",
        "adv_lat": 26.78451,
        "adv_lon": -80.2497,
        "last_advert": "2026-11-20T00:00:00.000Z",
        "params": {"freq": 910.525, "bw": 62.5, "sf": 7, "cr": 5},
    }
    old = dict(recent, public_key="B" * 64, last_advert="2020-01-01T00:00:00.000Z", type=1)
    bad = dict(recent, public_key="not-hex", adv_lat=999)
    payload = build_payload([recent, old, bad, "nope"], now, 90)
    assert payload["count"] == 1, payload["count"]
    node = payload["nodes"][0]
    assert node["k"] == "a" * 64
    assert node["n"] == "Palm Relay"
    assert node["t"] == 2
    assert node["a"] == 26.78451
    assert node["f"] == 910.525 and node["s"] == 7
    assert "\x00" not in node["n"]
    kept = build_payload([old], now, 0)
    assert kept["count"] == 1
    unknown = build_payload([dict(recent, type=9)], now, 90)
    assert unknown["nodes"][0]["t"] == 0
    print("self-test ok", file=sys.stderr)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", help="path to write meshcore_nodes.json")
    parser.add_argument("--url", default=UPSTREAM_URL, help="upstream nodes URL")
    parser.add_argument(
        "--max-age-days",
        type=float,
        default=DEFAULT_MAX_AGE_DAYS,
        help="drop nodes last heard longer ago than this (0 keeps all)",
    )
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--input", help="read upstream JSON from a file instead of the network")
    parser.add_argument("--self-test", action="store_true", help="run built-in checks and exit")
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if not args.output:
        parser.error("--output is required unless --self-test is set")
    if args.max_age_days < 0:
        parser.error("--max-age-days must be >= 0")
    lock = acquire_lock(args.output)
    if lock is None:
        print("meshcore fetch already running; leaving the existing file", file=sys.stderr)
        return 0
    try:
        if args.input:
            with open(args.input, encoding="utf-8") as handle:
                raw_nodes = json.load(handle)
        else:
            raw_nodes = fetch_upstream(args.url, args.timeout)
        payload = build_payload(raw_nodes, datetime.now(timezone.utc), args.max_age_days)
        if payload["count"] == 0:
            print("refusing to replace MeshCore nodes with an empty file", file=sys.stderr)
            return 1
        atomic_write(args.output, payload)
    finally:
        lock.close()
    age = "all ages" if args.max_age_days <= 0 else f"max age {args.max_age_days:g} days"
    print(f"meshcore: wrote {payload['count']} nodes ({age}) to {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        sys.exit(0)
    except Exception as exc:
        print(f"meshcore fetch failed: {exc}", file=sys.stderr)
        sys.exit(1)
