import os
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-in-production")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "flightagent.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
        """
    )
    # default telegram / email settings (stored as key/value)
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('telegram_token', '')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('telegram_chat_id', '')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('smtp_user', '')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('smtp_pass', '')"
    )
    conn.commit()
    conn.close()


@app.route("/")
def index():
    conn = get_db()
    routes = conn.execute(
        "SELECT * FROM routes ORDER BY id DESC"
    ).fetchall()
    conn.close()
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


@app.route("/settings", methods=["GET", "POST"])
def settings():
    conn = get_db()
    if request.method == "POST":
        action = request.form.get("action")

        if action == "add":
            conn.execute(
                """
                INSERT INTO routes
                (name, target_price, url, label, notify_on_drop)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    request.form["name"],
                    float(request.form["target_price"]),
                    request.form.get("url", ""),
                    request.form.get("label", "Manual"),
                    1 if request.form.get("notify_on_drop") else 0,
                ),
            )
            conn.commit()
            flash("Route added.")

        elif action == "update":
            rid = int(request.form["id"])
            conn.execute(
                """
                UPDATE routes
                SET name=?, target_price=?, url=?, label=?, notify_on_drop=?
                WHERE id=?
                """,
                (
                    request.form["name"],
                    float(request.form["target_price"]),
                    request.form.get("url", ""),
                    request.form.get("label", "Manual"),
                    1 if request.form.get("notify_on_drop") else 0,
                    rid,
                ),
            )
            conn.commit()
            flash("Route updated.")

        elif action == "delete":
            rid = int(request.form["id"])
            conn.execute("DELETE FROM routes WHERE id=?", (rid,))
            conn.commit()
            flash("Route deleted.")

        elif action == "save_notify":
            conn.execute(
                "UPDATE settings SET value=? WHERE key='telegram_token'",
                (request.form.get("telegram_token", ""),),
            )
            conn.execute(
                "UPDATE settings SET value=? WHERE key='telegram_chat_id'",
                (request.form.get("telegram_chat_id", ""),),
            )
            conn.execute(
                "UPDATE settings SET value=? WHERE key='smtp_user'",
                (request.form.get("smtp_user", ""),),
            )
            conn.execute(
                "UPDATE settings SET value=? WHERE key='smtp_pass'",
                (request.form.get("smtp_pass", ""),),
            )
            conn.commit()
            flash("Notification settings saved.")

        conn.close()
        return redirect(url_for("settings"))

    routes = conn.execute("SELECT * FROM routes ORDER BY id DESC").fetchall()
    settings_rows = conn.execute("SELECT * FROM settings").fetchall()
    settings_dict = {r["key"]: r["value"] for r in settings_rows}
    conn.close()
    return render_template(
        "settings.html", routes=routes, s=settings_dict
    )


@app.route("/api/routes")
def api_routes():
    conn = get_db()
    routes = conn.execute("SELECT * FROM routes ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in routes])


@app.route("/manual_price/<int:rid>", methods=["POST"])
def manual_price(rid):
    """Let a visitor or admin update a price by hand (useful before you wire
    up a real flight-price scraper)."""
    price = float(request.form.get("price", 0))
    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id=?", (rid,)).fetchone()
    if not route:
        conn.close()
        return jsonify({"error": "not found"}), 404

    target = route["target_price"]
    status = "cheap" if price <= target else "watching"
    conn.execute(
        "UPDATE routes SET current_price=?, status=?, last_checked=? WHERE id=?",
        (price, status, datetime.utcnow().isoformat(), rid),
    )
    conn.commit()
    conn.close()
    return jsonify({"status": status})


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
