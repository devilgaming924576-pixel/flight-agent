"""FlightAgent cloud - auto builds Google Flights URL, saves low/high/avg, alerts only when cheap."""
import json, os, re, ssl, datetime, urllib.request, urllib.parse, smtplib, base64
from email.message import EmailMessage

BASE = os.path.abspath(os.path.dirname(__file__))

def now(): return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")
def read_json(p,d):
    try:
        with open(p,encoding="utf-8") as f: return json.load(f)
    except Exception: return d
def write_json(p,o):
    with open(p,"w",encoding="utf-8") as f: json.dump(o,f,indent=2,ensure_ascii=False)

def fetch_prices(url):
    """Best-effort scrape of Google Flights price text."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8","ignore")
    except Exception as e:
        print("fetch failed:", e); return []
    found = []
    found += re.findall(r'₹\s*([\d,]{3,7})', html)
    found += re.findall(r'\$\s*([\d,]+(?:\.\d{2})?)', html)
    out = []
    for p in found:
        try:
            v = float(p.replace(",", ""))
            if 99 <= v <= 100000: out.append(v)
        except Exception: pass
    return out

def send_telegram(text):
    t = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    c = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not t or not c: return False
    try:
        req = urllib.request.Request(
            "https://api.telegram.org/bot%s/sendMessage" % t,
            data=json.dumps({"chat_id": c, "text": text}).encode(),
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()
        return True
    except Exception as e:
        print("telegram failed:", e)
        return False

def send_email(cfg, subject, body, to_addr=None):
    user = os.environ.get("SMTP_USER", "").strip()
    pwd = os.environ.get("SMTP_PASS", "").strip()
    if not user or not pwd: return False
    try:
        msg = EmailMessage()
        msg["From"] = user
        msg["To"] = to_addr or cfg.get("alert_email") or user
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(cfg.get("smtp_host","smtp.gmail.com"), int(cfg.get("smtp_port",587)), timeout=30) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(user, pwd)
            s.send_message(msg)
        return True
    except Exception as e:
        print("email failed:", e)
        return False

def send_whatsapp(cfg, text):
    sid = os.environ.get("TWILIO_SID", "").strip()
    tok = os.environ.get("TWILIO_TOKEN", "").strip()
    frm = os.environ.get("TWILIO_FROM", "").strip()
    to = cfg.get("whatsapp", "").strip()
    if not sid or not tok or not frm or not to: return False
    if not to.startswith("+"): to = "+" + to
    if not frm.startswith("whatsapp:"): frm = "whatsapp:" + frm
    if not to.startswith("whatsapp:"): to = "whatsapp:" + to
    data = urllib.parse.urlencode({"From": frm, "To": to, "Body": text}).encode()
    req = urllib.request.Request(
        "https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json" % sid,
        data=data, method="POST")
    req.add_header("Authorization", "Basic " + base64.b64encode(("%s:%s" % (sid, tok)).encode()).decode())
    try:
        urllib.request.urlopen(req, timeout=20).read()
        return True
    except Exception as e:
        print("whatsapp failed:", e)
        return False

def main():
    cfg = read_json(os.path.join(BASE, "config.json"), {"routes": []})
    data = read_json(os.path.join(BASE, "data.json"), {"routes": [], "errors": []})
    state = read_json(os.path.join(BASE, "state.json"), {})
    errors = data.get("errors", [])
    drop_pct = float(cfg.get("notify_on_drop_pct", 15))
    low_lines = []
    today = now()

    for cr in cfg.get("routes", []) or []:
        try:
            name = str(cr.get("route", "flight")).strip()
            target = cr.get("target")
            baseline = cr.get("baseline_price")
            travel_date = cr.get("date", "")
            srcs = cr.get("sources", [])
            # Auto-build URL if not provided
            if not srcs or not srcs[0].get("url"):
                f = cr.get("from", ""); t = cr.get("to", ""); d = cr.get("date", "");
                if f and t and d:
                    url = "https://www.google.com/travel/flights/search?q=Flights+from+" + urllib.parse.quote(f) + "+to+" + urllib.parse.quote(t) + "+on+" + d
                    srcs = [{"name": "google_flights", "url": url, "label": "Google Flights"}]

            results = []
            all_prices = []
            for s in srcs:
                url = s.get("url", "")
                if not str(url).startswith("http"):
                    results.append({"label": s.get("label", ""), "price": None, "status": "skipped"})
                    continue
                prices = fetch_prices(url)
                if not prices:
                    results.append({"label": s.get("label", ""), "price": None, "status": "error"})
                    errors.append({"time": today, "kind": "check", "detail": "%s [%s]: no fares readable" % (name, s.get("label", ""))})
                    continue
                p = min(prices)
                all_prices.append(p)
                results.append({"label": s.get("label", ""), "price": p, "status": "ok"})

            prior = [r for r in data.get("routes", []) if r.get("name") == name]
            hist = prior[0].get("history", []) if prior else []

            data["routes"] = [r for r in data.get("routes", []) if r.get("name") != name]

            if all_prices:
                best = min(all_prices)
                best_label = [r for r in results if r["price"] == best][0].get("label", "?")
                hist.append({"t": today, "p": best, "day": today[:10], "src": best_label})
                hist = hist[-1500:]
                prices = [h["p"] for h in hist]
                low = min(prices)
                high = max(prices)
                avg = round(sum(prices) / len(prices), 2)
                cheapest = min(hist, key=lambda x: x["p"])
                status = "cheap" if target is not None and best <= float(target) else "watching"
                rcfg = dict(cfg)
                rcfg["alert_email"] = cr.get("alert_email") or cfg.get("alert_email", "")
                rcfg["whatsapp"] = cr.get("whatsapp") or cfg.get("whatsapp", "")
                data["routes"].append({
                    "name": name,
                    "date": travel_date,
                    "target": target,
                    "price": best,
                    "best_source": best_label,
                    "low": low,
                    "high": high,
                    "avg": avg,
                    "cheapest_date": cheapest.get("t", ""),
                    "cheapest_price": low,
                    "status": status,
                    "prev": baseline,
                    "sources": results,
                    "history": hist,
                    "count": len(hist)
                })
                reasons = []
                if target is not None and best <= float(target):
                    reasons.append("at/below target ₹%.0f" % float(target))
                if baseline and best <= float(baseline) * (1 - drop_pct / 100.0):
                    reasons.append("dropped %.0f%% from ₹%.0f" % (drop_pct, float(baseline)))
                if reasons and state.get(name, {}).get("alerted_price") != best:
                    state[name] = {"alerted_price": best, "alerted_at": today}
                    msg = "🟢 CHEAP %s: ₹%.0f via %s - %s | Low ₹%.0f High ₹%.0f Avg ₹%.0f" % (
                        name, best, best_label, " | ".join(reasons), low, high, avg
                    )
                    low_lines.append(msg)
                    send_telegram(msg)
                    send_email(rcfg, "FlightAgent cheap: " + name, msg, rcfg.get("alert_email") or None)
                    send_whatsapp(rcfg, msg)
            else:
                data["routes"].append({
                    "name": name,
                    "date": travel_date,
                    "target": target,
                    "price": None,
                    "status": "error",
                    "sources": results,
                    "history": hist,
                    "last_error": "No price readable from sites"
                })
        except Exception as e:
            errors.append({"time": today, "kind": "check", "detail": "%s: %s" % (cr.get("route", "?"), str(e))})

    data["updated"] = today + " UTC"
    data["errors"] = errors[-40:]
    write_json(os.path.join(BASE, "data.json"), data)
    write_json(os.path.join(BASE, "state.json"), state)
    print("DONE routes=%d alerts=%d" % (len(data["routes"]), len(low_lines)))

if __name__ == "__main__":
    main()
