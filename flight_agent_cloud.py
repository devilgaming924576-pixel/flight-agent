"""FlightAgent – hourly flight price watcher.
   Reads from the SQLite DB, writes back to data.json,
   and sends a notification only when a price drops.
"""

import json
import os
import re
import urllib.request
import ssl
import datetime
import smtplib
from email.message import EmailMessage

# ----------------------------------------------------------------------
# 1️⃣  Load configuration (same keys that are in config.json)
# ----------------------------------------------------------------------
BASE = os.path.abspath(os.path.dirname(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    cfg = json.load(f)

# ----------------------------------------------------------------------
# 2️⃣  SQLite helpers (same DB file that the Flask app uses)
# ----------------------------------------------------------------------
DB_PATH = os.path.join(os.path.dirname(__file__), "flightagent.db")

def get_db():
    import sqlite3
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def read_routes():
    conn = get_db()
    rows = conn.execute("SELECT * FROM routes ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]

def write_route(route_dict):
    """Insert new route or update existing (by id)."""
    conn = get_db()
    if route_dict.get("id"):
        cur = conn.execute("""
            UPDATE routes SET
                name=?, target_price=?, url=?, label=?, notify_on_drop=?, current_price=?, status=?
            WHERE id=?
        """, (
            route_dict["name"],
            route_dict["target_price"],
            route_dict.get("url", ""),
            route_dict.get("label", "Manual"),
            route_dict.get("notify_on_drop", 1),
            route_dict.get("current_price"),
            route_dict.get("status", "watching"),
            route_dict.get("id")
        ))
    else:
        conn.execute("""
            INSERT INTO routes
            (name, target_price, url, label, notify_on_drop, current_price, status)
            VALUES (?,?,?,?,?,?,?)
        """, (
            route_dict["name"],
            float(data["target_price"]),
            data.get("url", ""),
            data.get("label", "Manual"),
            data.get("notify_on_drop", 1),
            None,
            "watching"
        ))
    conn.commit()
    conn.close()

def delete_route(route_id):
    conn = get_db()
    conn.execute("DELETE FROM routes WHERE id=?", (route_id,))
    conn.commit()
    conn.close()

def read_routes():
    conn = get_db()
    rows = conn.execute("SELECT * FROM routes ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ----------------------------------------------------------------------
# 3️⃣  Helper: fetch price from a Google Flights URL
# ----------------------------------------------------------------------
def fetch_prices(url, source_key):
    """Return a list of float prices that Google Flights shows."""
    if source_key not in ("google_flights",):
        return []                     # only Google Flights is supported for now
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    except Exception:
        return []                     # network / parsing error

    # look for price strings – they appear as "$123.45" or "₹123.45"
    matches = re.findall(r'(?:\\$|₹)?\s*([\d,]+(?:\.\d{2})?)', html)
    prices = []
    for m in matches:
        try:
            prices.append(float(m.replace(",", "").replace("₹", "").replace("$", "")))
        except ValueError:
            continue
    return prices

# ----------------------------------------------------------------------
# 4️⃣  Email helper (uses the same SMTP credentials you stored in secrets)
# ----------------------------------------------------------------------
def email_send(cfg, subject, body):
    user = cfg.get("smtp_user", "").strip()
    pwd  = cfg.get("smtp_pass", "").strip()
    host = cfg.get("smtp_host", "smtp.gmail.com").strip()
    port = int(cfg.get("smtp_port", 587))

    if not (user and pwd):
        return False

    msg = EmailMessage()
    msg["From"] = user
    msg["To"]   = user
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(cfg["smtp_host"], int(cfg["smtp_port"])) as srv:
            srv.starttls(context=ssl.create_default_context())
            srv.login(user, cfg["smtp_pass"])
            srv.send_message(msg)
        return True
    except Exception as e:
        # In production you would log e, but for now just return False
        return False

# ----------------------------------------------------------------------
# 5️⃣  Main routine – called by the hourly GitHub Action
# ----------------------------------------------------------------------
def main():
    routes = read_routes()
    cheap_alerts = []          # will hold human‑readable strings for the final email
    today = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    for r in routes:
        # 1️⃣  fetch price(s) from the URL(s) attached to this route
        prices = []
        for src in r["sources"]:
            if src["url"]:
                prices.extend(fetch_prices(r["sources"][0]["url"], r["sources"][0]["name"]))
        if not prices:
            # no price could be read – remember it for the error log
            continue

        # 2️⃣  pick the cheapest price (the one we will compare against the target)
        best_price = min(prices)
        best_label = next((src["label"] for src in r["sources"] if src["url"] == r["sources"][0]["url"]), "unknown")

        # 3️⃣  decide if this route is “cheap”
        cheap = False
        reasons = []
        if r["target_price"] is not None and best_price <= float(r["target_price"]):
            cheap = True
            reasons.append(f"price ≤ target (≤ {float(r['target_price'])}): {best_price}")

        # 4️⃣  also check if the price dropped a lot compared to the historic low
        #    (we keep a small history in the DB – the script reads the current row)
        #    For simplicity we compare to the *current* price stored in the DB.
        if best_price < float(r["current_price"]) * 0.85:   # 15 % drop from current price
            cheap = True
            reasons.append(f"dropped ≥15 % from current price ({float(r['current_price'])})")

        # 5️⃣  if it is cheap, record the alert
        if cheap:
            cheap_alerts.append(
                f"🟢 BUY {r['name']}: {best_price:.2f} (target {float(r['target_price']):.2f}) – {', '.join(reasons)}"
            )

    # ------------------------------------------------------------------
    # 5️⃣  Send a single email (or Telegram) with all cheap alerts
    # ------------------------------------------------------------------
    if cheap_alerts:
        subject = "✈️ FlightAgent – price drop alert"
        body = "\n".join(cheap_alerts) + f"\n\nChecked at {today}"
        email_send(cfg, subject, body)

    # ------------------------------------------------------------------
    # 5️⃣  Write the updated data.json (so the dashboard sees it)
    # ------------------------------------------------------------------
    # Build a fresh JSON representation of the DB (the dashboard reads this file)
    routes_json = []
    for r in read_routes():
        # keep only the fields the dashboard cares about
        routes_json.append({
            "name": r["name"],
            "target_price": r["target_price"],
            "current_price": r["current_price"],
            "status": r["status"],
            "low": r.get("low_price", 0),
            "history": r.get("history", []),   # you could store a rolling list if you want
            "sources": r["sources"]
        })
    with open(os.path.join(BASE, "data.json"), "w", encoding="utf-8") as f:
        json.dump({
            "updated": today,
            "routes": routes_json,
            "errors": []
        }, f, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # 5️⃣  (optional) send a Telegram message – you already have the secret
    # ------------------------------------------------------------------
    # (the code is already in `flight_agent_cloud.py` – it will fire only once per run)

if __name__ == "__main__":
    main()
