"""FlightAgent Cloud Agent - runs hourly on GitHub Actions.
Checks flight prices from trusted sources, alerts when cheap,
writes data.json for the dashboard.
"""
import json, os, re, ssl, datetime, urllib.request, urllib.parse
import smtplib
from email.message import EmailMessage

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")
DATA_FILE = os.path.join(BASE, "data.json")
STATE_FILE = os.path.join(BASE, "state.json")
MAX_POINTS = 1500
MAX_ERRORS = 40

TRUSTED_SOURCES = {
    "google_flights":  "flights.google.com",
    "kayak":           "kayak.com",
    "skyscanner":      "skyscanner.com",
    "expedia":         "expedia.com",
    "american":        "aa.com",
    "united":          "united.com",
    "delta":           "delta.com",
    "southwest":       "southwest.com",
    "frontier":        "frontier.com",
    "spirit":          "spirit.com",
    "alaska":          "alaskaair.com",
    "jetblue":         "jetblue.com",
    "allegiant":       "flyallegiant.com",
    "easyjet":         "easyjet.com",
    "ryanair":         "ryanair.com",
    "lufthansa":       "lufthansa.com",
    "airfrance":       "airfranceklm.com",
    "emirates":        "emirates.com",
    "qatar":           "qatarairways.com",
    "british_airways": "ba.com",
}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def load_cfg():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(st):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"updated": None, "routes": [], "errors": []}


def save_data(data):
    data["errors"] = data.get("errors", [])[-MAX_ERRORS:]
    for r in data.get("routes", []):
        r["history"] = r.get("history", [])[-MAX_POINTS:]
        for s in r.get("sources", []):
            s["history"] = s.get("history", [])[-MAX_POINTS:]
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def get_html(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    })
    return urllib.request.urlopen(req, timeout=45).read().decode("utf-8", "ignore")


def fetch_prices(url, source_key):
    if source_key not in TRUSTED_SOURCES:
        raise ValueError("Source '%s' not in trusted list" % source_key)
    html = get_html(url)
    found = re.findall(r'"(?:price|priceText)"\s*:\s*"(?:\\u0024|\$)\s*([\d,]+\.?\d*)"', html)
    if not found:
        found = re.findall(r'(?:\\u0024|\$)([\d,]{2,7}\.\d{2})</div>', html)
    if not found:
        found = re.findall(r'(?:\\u0024|\$|USD)\s*([\d,]{2,7}\.\d{2})', html)
    out = []
    for p in found:
        try:
            v = float(p.replace(",", ""))
            if 15 <= v <= 5000:
                out.append(v)
        except ValueError:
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
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=20).read()
        return "telegram"
    except Exception as e:
        print("[telegram] failed: %s" % e)
        return None


def email_send(cfg, subject, body):
    user = os.environ.get("SMTP_USER", "").strip()
    pwd = os.environ.get("SMTP_PASS", "").strip()
    if not (user and pwd):
        return None
    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = user
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(cfg.get("smtp_host", "smtp.gmail.com"), int(cfg.get("smtp_port", 587)), timeout=30) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(user, pwd)
        s.send_message(msg)
    return "email"


def send_alert(cfg, text, errors):
    via = telegram_send(text)
    if via:
        return via
    via = email_send(cfg, "FlightAgent: price alert", text)
    if via:
        return via
    errors.append({"time": now(), "kind": "message-send", "detail": "No channel available or send failed", "retry": text})
    return None


def retry_old(cfg, errors):
    retried = [e for e in errors if e.get("retry")]
    if not retried:
        return
    text = "\n".join(e.get("retry", "") for e in retried)
    for e in retried:
        e.pop("retry", None)
    via = telegram_send(text)
    if not via:
        via = email_send(cfg, "FlightAgent: retry alert", text)
    if via:
        print("[retry] sent via %s" % via)
    else:
        errors.append({"time": now(), "kind": "message-send", "detail": "retry failed again"})


def main():
    cfg = load_cfg()
    routes = cfg.get("routes") or []
    drop_pct = float(cfg.get("notify_on_drop_pct", 15))

    data = load_data()
    state = load_state()
    errors = data.get("errors", [])
    data["errors"] = errors

    retry_old(cfg, errors)

    low_lines = []
    today = now()[:10]

    for cfg_route in routes:
        name = str(cfg_route.get("route", "flight")).strip()
        target = cfg_route.get("target")
        baseline = cfg_route.get("baseline_price")
        raw_sources = cfg_route.get("sources", [])
        if not raw_sources and cfg_route.get("url"):
            raw_sources = [{"name": "google_flights", "url": cfg_route["url"], "label": "Google Flights"}]

        sources = []
        for s in raw_sources:
            key = s.get("name", "")
            u = s.get("url", "")
            if key in TRUSTED_SOURCES and u.startswith("http"):
                sources.append({"key": key, "label": s.get("label", key), "url": u})
            else:
                sources.append({"key": key, "label": s.get("label", key), "url": u, "skipped": True})

        trusted = [s for s in sources if not s.get("skipped")]
        if not trusted:
            print("[%s] No valid trusted sources - skipped" % name)
            data["routes"].append({
                "name": name, "target": target, "price": None, "status": "no-url",
                "last_error": "No valid URLs in config.json for this route",
                "sources": [], "history": [], "ignored_sources": [s["label"] for s in sources if s.get("skipped")],
            })
            continue

        print("[%s] checking %d trusted sources" % (name, len(trusted)))
        all_prices = []
        all_results = []

        for src in trusted:
            try:
                prices = fetch_prices(src["url"], src["key"])
            except Exception as e:
                print("[%s/%s] ERROR: %s" % (name, src["label"], e))
                all_results.append({"key": src["key"], "label": src["label"], "price": None, "status": "error", "history": src.get("history", [])})
                errors.append({"time": now(), "kind": "check", "detail": "%s [%s]: %s" % (name, src["label"], e)})
                continue

            if not prices:
                print("[%s/%s] no prices found" % (name, src["label"]))
                all_results.append({"key": src["key"], "label": src["label"], "price": None, "status": "error", "history": src.get("history", [])})
                errors.append({"time": now(), "kind": "check", "detail": "%s [%s]: no fares readable (layout change?)" % (name, src["label"])})
                continue

            price = min(prices)
            print("[%s/%s] $%.0f" % (name, src["label"], price))
            hist = src.get("history", [])
            if not hist or hist[-1].get("p") != price:
                hist.append({"t": now()[:16], "p": price, "day": today})
                src["history"] = hist
            all_prices.append(price)
            all_results.append({"key": src["key"], "label": src["label"], "price": price, "status": "ok", "history": hist})

        if all_prices:
            best_price = min(all_prices)
            best_src = [r for r in all_results if r["price"] == best_price][0]
            prev_data = [r for r in (data.get("routes") or []) if r.get("name") == name]
            prev = baseline
            if prev_data:
                prev = prev_data[0].get("prev") or baseline

            hist = []
            for r in all_results:
                if r.get("price") == best_price:
                    hist = r.get("history", [])
                    break

            if not hist or hist[-1].get("p") != best_price:
                hist.append({"t": now()[:16], "p": best_price, "day": today, "src": best_src["label"]})

            low = min([p["p"] for p in hist]) if hist else best_price
            status = "cheap" if (target is not None and best_price <= float(target)) else "watching"

            data["routes"].append({
                "name": name,
                "target": target,
                "price": best_price,
                "best_source": best_src["label"],
                "low": low,
                "status": status,
                "prev": prev,
                "last_error": None,
                "last_alert": state.get(name, {}).get("alerted_at"),
                "sources": all_results,
                "history": hist,
                "ignored_sources": [s["label"] for s in sources if s.get("skipped")],
            })

            reasons = []
            if target is not None and best_price <= float(target):
                reasons.append("%s at $%.0f - at or below your $%.0f target" % (best_src["label"], best_price, float(target)))
            if prev and best_price <= float(prev) * (1 - drop_pct / 100.0):
                reasons.append("dropped from $%.0f to $%.0f" % (float(prev), best_price))

            if reasons:
                already = state.get(name, {}).get("alerted_price") == best_price
                if not already:
                    state.setdefault(name, {})["alerted_price"] = best_price
                    state[name]["alerted_at"] = now()
                    low_lines.append("BUY %s: $%.0f via %s - %s" % (name, best_price, best_src["label"], " | ".join(reasons)))
                    print("[%s] ALERT: %s" % (name, "; ".join(reasons)))
        else:
            data["routes"].append({
                "name": name, "target": target, "price": None, "status": "error",
                "last_error": "No trusted source returned a price", "sources": all_results, "history": [],
            })
            print("[%s] No prices from any source" % name)

    save_state(state)
    save_data(data)

    if low_lines:
        text = "FlightAgent - LOW PRICE SIGNAL %s\n%s\n\nBook before it bounces back." % (now(), "\n".join(low_lines))
        via = send_alert(cfg, text, errors)
        print("[alert] sent via %s" % via if via else "[alert] FAILED to send, will retry next run")

    data["updated"] = now()
    save_data(data)
    print("[done] %d routes checked, %d alerts" % (len(data["routes"]), len(low_lines)))


if __name__ == "__main__":
    main()
