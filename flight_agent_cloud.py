"""FlightAgent - hourly flight price watcher. Safe, won't crash."""
import json, os, re, ssl, datetime, urllib.request
import smtplib
from email.message import EmailMessage

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")
DATA_FILE = os.path.join(BASE, "data.json")
STATE_FILE = os.path.join(BASE, "state.json")
MAX_POINTS = 1500
MAX_ERRORS = 40

TRUSTED_SOURCES = {
    "google_flights": "flights.google.com", "kayak": "kayak.com",
    "skyscanner": "skyscanner.com", "expedia": "expedia.com",
    "american": "aa.com", "united": "united.com", "delta": "delta.com",
    "southwest": "southwest.com", "frontier": "frontier.com",
    "spirit": "spirit.com", "alaska": "alaskaair.com",
    "jetblue": "jetblue.com", "allegiant": "flyallegiant.com",
    "easyjet": "easyjet.com", "ryanair": "ryanair.com",
    "lufthansa": "lufthansa.com", "airfrance": "airfranceklm.com",
    "emirates": "emirates.com", "qatar": "qatarairways.com",
    "british_airways": "ba.com",
}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def read_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)


def fetch_prices(url, source_key):
    if source_key not in TRUSTED_SOURCES:
        return []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    except Exception as e:
        print("  fetch failed: %s" % e)
        return []
    found = re.findall(r'"(?:price|priceText)"\s*:\s*"(?:\\u0024|\$)\s*([\d,]+\.?\d*)"', html)
    if not found:
        found = re.findall(r'(?:\\u0024|\$)\s*([\d,]{2,7}\.\d{2})', html)
    out = []
    for p in found:
        try:
            v = float(p.replace(",", ""))
            if 15 <= v <= 5000:
                out.append(v)
        except Exception:
            pass
    return out


def telegram_send(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not (token and chat):
        return None
    try:
        req = urllib.request.Request(
            "https://api.telegram.org/bot%s/sendMessage" % token,
            data=json.dumps({"chat_id": chat, "text": text}).encode(),
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()
        return "telegram"
    except Exception as e:
        print("  telegram failed: %s" % e)
        return None


def email_send(cfg, subject, body):
    user = os.environ.get("SMTP_USER", "").strip()
    pwd = os.environ.get("SMTP_PASS", "").strip()
    if not (user and pwd):
        return None
    try:
        msg = EmailMessage()
        msg["From"] = user
        msg["To"] = user
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(cfg.get("smtp_host", "smtp.gmail.com"),
                          int(cfg.get("smtp_port", 587)), timeout=30) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(user, pwd)
            s.send_message(msg)
        return "email"
    except Exception as e:
        print("  email failed: %s" % e)
        return None


def main():
    cfg = read_json(CONFIG_FILE, {"routes": []})
    routes = cfg.get("routes") or []
    drop_pct = float(cfg.get("notify_on_drop_pct", 15))
    state = read_json(STATE_FILE, {})
    data = read_json(DATA_FILE, {"updated": None, "routes": [], "errors": []})
    errors = data.get("errors", [])

    # retry any undelivered alerts from last run
    for e in errors:
        if e.get("retry"):
            via = telegram_send(e["retry"]) or email_send(cfg, "FlightAgent retry", e["retry"])
            if via:
                e.pop("retry", None)
    data["errors"] = errors

    low_lines = []
    today = now()[:10]

    for cr in routes:
        name = str(cr.get("route", "flight")).strip()
        target = cr.get("target")
        baseline = cr.get("baseline_price")
        srcs = cr.get("sources", [])
        if not srcs and cr.get("url"):
            srcs = [{"name": "google_flights", "url": cr["url"], "label": "Google Flights"}]

        results = []
        all_prices = []
        for s in srcs:
            key, url = s.get("name", ""), s.get("url", "")
            if key not in TRUSTED_SOURCES or not str(url).startswith("http"):
                results.append({"key": key, "label": s.get("label", key), "price": None,
                                "status": "skipped"})
                continue
            prices = fetch_prices(url, key)
            if not prices:
                results.append({"key": key, "label": s.get("label", key), "price": None, "status": "error"})
                errors.append({"time": today, "kind": "check",
                               "detail": "%s [%s]: no fares readable" % (name, s.get("label", key))})
                continue
            p = min(prices)
            all_prices.append(p)
            results.append({"key": key, "label": s.get("label", key), "price": p, "status": "ok"})

        # keep prior history for this route
        prior = [r for r in data.get("routes", []) if r.get("name") == name]
        hist = prior[0].get("history", []) if prior else []

        if all_prices:
            best = min(all_prices)
            best_label = [r for r in results if r["price"] == best][0].get("label", "?")
            hist.append({"t": now()[:16], "p": best, "day": today, "src": best_label})
            low = min([h["p"] for h in hist])
            status = "cheap" if (target is not None and best <= float(target)) else "watching"
            data["routes"] = [r for r in data.get("routes", []) if r.get("name") != name]
            data["routes"].append({"name": name, "target": target, "price": best,
                                   "best_source": best_label, "low": low, "status": status,
                                   "prev": baseline, "sources": results,
                                   "history": hist[-MAX_POINTS:],
                                   "ignored_sources": [r.get("label") for r in results if r["status"] == "skipped"]})

            reasons = []
            if target is not None and best <= float(target):
                reasons.append("at or below your $%.0f target" % float(target))
            if baseline and best <= float(baseline) * (1 - drop_pct / 100.0):
                reasons.append("dropped to $%.0f" % best)
            if reasons:
                if state.get(name, {}).get("alerted_price") != best:
                    state.setdefault(name, {})["alerted_price"] = best
                    state[name]["alerted_at"] = now()
                    low_lines.append("BUY %s: $%.0f via %s - %s" %
                                     (name, best, best_label, " | ".join(reasons)))
        else:
            data["routes"] = [r for r in data.get("routes", []) if r.get("name") != name]
            data["routes"].append({"name": name, "target": target, "price": None,
                                   "status": "error", "sources": results, "history": hist,
                                   "last_error": "No trusted source returned a price"})

    write_json(STATE_FILE, state)
    data["updated"] = now()
    data["errors"] = errors[-MAX_ERRORS:]
    write_json(DATA_FILE, data)

    if low_lines:
        text = "FlightAgent LOW PRICE %s\n%s\nBook before it bounces back." % (now(), "\n".join(low_lines))
        via = telegram_send(text) or email_send(cfg, "FlightAgent: price alert", text)
        if not via:
            errors.append({"time": today, "kind": "message-send", "detail": "delivery failed", "retry": text})
            write_json(DATA_FILE, data)

    print("DONE: %d routes, %d alerts" % (len(data["routes"]), len(low_lines)))


if __name__ == "__main__":
    main()
