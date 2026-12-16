#!/usr/bin/env python3
"""
FlightAgent cloud checker — runs hourly inside GitHub Actions.
Reads config.json, tries to read a real fare for each route,
and writes the result back into data.json (the file your site's
charts read from).

IMPORTANT BEHAVIOR: if a check FAILS (site blocked the read), the
previous price / stats / history are KEPT — this script never wipes
your chart data.
"""
import json
import re
import datetime
import urllib.parse
import urllib.request

CONFIG = "config.json"
DATA = "data.json"


def load(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return fallback


def prior_for(routes, name):
    for r in routes:
        if r.get("name") == name:
            return r
    return None


def try_read_price(route):
    """Try to read one fare from Google Flights.
    Returns (price:int or None, detail:str)."""
    q = "Flights from %s to %s on %s" % (
        route.get("from", ""), route.get("to", ""), route.get("date", ""))
    if route.get("retdate"):
        q += " and returning %s" % route["retdate"]
    url = "https://www.google.com/travel/flights/search?" + urllib.parse.urlencode({"q": q})
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Accept-Language": "en-IN,en;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", "ignore")
        m = re.search(r"₹\s?([0-9][0-9,]{2,})", html)
        if m:
            return int(m.group(1).replace(",", "")), "price read from Google Flights"
        return None, "no price found in page (site likely blocked the read)"
    except Exception as e:
        return None, str(e)


def main():
    config = load(CONFIG, {"routes": []})
    data = load(DATA, {"routes": [], "errors": []})
    old_routes = data.get("routes", [])
    errors = []
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M") + " UTC"

    new_routes = []
    for route in config.get("routes", []):
        name = route.get("name") or "%s to %s on %s" % (route.get("from"), route.get("to"), route.get("date"))
        price, detail = try_read_price(route)

        prior = prior_for(old_routes, name)

        if price is not None:
            hist = list((prior or {}).get("history", []))
            hist.append({"t": now, "p": price, "src": "Google Flights"})
            hist = hist[-30:]
            prices = [h["p"] for h in hist if h.get("p") is not None]
            entry = {
                "name": name,
                "date": route.get("date"),
                "target": route.get("target"),
                "price": price,
                "low": min(prices),
                "high": max(prices),
                "avg": round(sum(prices) / len(prices)),
                "status": "watching",
                "best_source": "Google Flights",
                "sources": [{"label": "Google Flights", "price": price, "status": "ok"}],
                "history": hist,
            }
            # optional email alert when price hits target
            tgt = route.get("target")
            if tgt is not None and price <= int(tgt):
                entry["status"] = "cheap"
        else:
            # KEEP-PRIOR FIX: a failed check preserves the last good
            # price / stats / chart instead of wiping them.
            keep = prior or {}
            entry = {
                "name": name,
                "date": route.get("date"),
                "target": route.get("target"),
                "price": keep.get("price"),
                "low": keep.get("low"),
                "high": keep.get("high"),
                "avg": keep.get("avg"),
                "status": "error",
                "best_source": keep.get("best_source", ""),
                "sources": keep.get("sources", []),
                "history": keep.get("history", []),
                "last_error": "No price readable from sites yet",
            }
            errors.append({"name": name, "detail": detail, "time": now})

        new_routes.append(entry)

    # keep any routes that exist in old data but are no longer in config
    for old in old_routes:
        if not any(n.get("name") == old.get("name") for n in new_routes):
            new_routes.append(old)

    data = {
        "updated": now,
        "routes": new_routes,
        "errors": errors,
    }
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print("Wrote %s with %d routes, %d check errors." % (DATA, len(new_routes), len(errors)))


if __name__ == "__main__":
    main()
