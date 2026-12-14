import os
import json
import smtplib
import ssl
from datetime import datetime
from flask import Flask, request, jsonify, render_template, redirect, url_for, flash

# ----------------------------------------------------------------------
# 1️⃣  Flask setup
# ----------------------------------------------------------------------
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change‑me‑in‑prod")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "flightagent.db")   # SQLite DB – stores routes
DATA_FILE = os.path.join(BASE_DIR, "data.json")      # JSON copy of DB (used by the dashboard)

# ----------------------------------------------------------------------
# 2️⃣  SQLite helpers (fast, safe, works on any host)
# ----------------------------------------------------------------------
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS routes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            target_price REAL NOT NULL,
            current_price REAL,
            status TEXT DEFAULT 'watching',
            url TEXT,
            label TEXT DEFAULT 'Manual',
            last_checked TEXT,
            notify_on_drop INTEGER DEFAULT 1
        )
    """)
    conn.commit()
    conn.close()

def read_routes():
    conn = get_db()
    rows = conn.execute("SELECT * FROM routes ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]

def write_route(route_dict):
    """Insert a new route or update an existing one (by id)."""
    conn = get_db()
    if route_dict.get("id"):
        conn.execute("""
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
        )
    else:
        conn.execute("""
            INSERT INTO routes
            (name, target_price, url, label, notify_on_drop, current_price, status)
            VALUES (?,?,?,?,?,?,?)
        """, (
            route_dict["name"],
            route_dict["target_price"],
            route_dict.get("url", ""),
            route_dict.get("label", "Manual"),
            route_dict.get("notify_on_drop", 1),
            route_dict.get("current_price"),
            route_dict.get("status", "watching")
        ))
    conn.commit()
    conn.close()

def delete_route(route_id):
    conn = get_db()
    conn.execute("DELETE FROM routes WHERE id=?", (route_id,))
    conn.commit()
    conn.close()

# ----------------------------------------------------------------------
# 3️⃣  Email helper (uses SMTP – works with Gmail app‑passwords)
# ----------------------------------------------------------------------
def email_send(cfg, subject, body):
    """
    cfg – dict that contains at least:
        smtp_user (email address)
        smtp_pass (app‑password)
        smtp_host (e.g. smtp.gmail.com)
        smtp_port (587)
    Returns True on success, False otherwise.
    """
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
        with smtplib.SMTP(host, port) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(user, pwd)
            server.send_message(msg)
        return True
    except Exception as e:
        # In production you would log this, but for now just return False
        return False

# ----------------------------------------------------------------------
# 4️⃣  Flask routes (public dashboard + admin UI)
# ----------------------------------------------------------------------
@app.route("/")
def index():
    routes = read_routes()
    cheap = sum(1 for r in routes if r["status"] == "cheap")
    watching = sum(1 for r in routes if r["status"] == "watching")
    errors = sum(1 for r in routes if r["status"] == "error")
    return render_template(
        "index.html",
        routes=routes,
        cheap=cheap,
        watching=watching,
        errors=errors,
    )

# ---------- API: read all routes (used by the dashboard) ----------
@app.route("/api/routes")
def api_routes():
    return jsonify(read_routes())

# ---------- API: add a new route ----------
@app.route("/api/add_route", methods=["POST"])
def api_add_route():
    data = request.get_json()
    required = ["name", "target_price", "url"]
    if not all(k in data for k in required):
        return jsonify({"error": "missing fields"}), 400

    # store in DB
    write_route({
        "name": data["name"],
        "target_price": float(data["target_price"]),
        "url": data.get("url", ""),
        "label": data.get("label", "Manual"),
        "notify_on_drop": 1 if data.get("notify_on_drop") else 0,
        "current_price": None,
        "status": "watching"
    })
    return jsonify({"status": "added"}), 201

# ---------- API: update an existing route ----------
@app.route("/api/update_route", methods=["POST"])
def api_update_route():
    data = request.get_json()
    rid = int(data["id"])
    required = ["name", "target_price"]
    if not all(k in data for k in required):
        return jsonify({"error": "missing fields"}), 400

    write_route({
        "id": rid,
        "name": data["name"],
        "target_price": float(data["target_price"]),
        "url": data.get("url", ""),
        "label": data.get("label", "Manual"),
        "notify_on_drop": 1 if data.get("notify_on_drop") else 0,
        "current_price": None,
        "status": "watching"
    })
    return jsonify({"status": "updated"}), 200

# ---------- API: delete a route ----------
@app.route("/api/delete_route", methods=["POST"])
def api_delete_route():
    data = request.get_json()
    rid = int(data["id"])
    delete_route(rid)
    return jsonify({"status": "deleted"}), 200

# ---------- API: manually set a price (useful for testing) ----------
@app.route("/api/set_price/<int:rid>", methods=["POST"])
def api_set_price(rid):
    data = request.get_json()
    price = float(data.get("price", 0))
    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id=?", (rid,)).fetchone()
    if not route:
        conn.close()
        return jsonify({"error": "not found"}), 404

    conn.execute("""
        UPDATE routes
        SET current_price = ?, status = ?
        WHERE id = ?
    """, (price, "cheap" if price <= route["target_price"] else "watching", rid))
    conn.commit()
    conn.close()
    return jsonify({"status": "price set", "new_status": "cheap" if price <= route["target_price"] else "watching"}), 200

# ----------------------------------------------------------------------
# 5️⃣  Main entry point
# ----------------------------------------------------------------------
if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)
