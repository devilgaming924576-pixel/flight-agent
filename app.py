"""
FlightAgent Secure Backend — Flask app.

Provides:
  • /login           — email/password, GitHub OAuth, or Telegram auth
  • /logout          — clear session
  • /                — serves the dashboard (index.html) only when logged in
  • /api/me          — returns the logged‑in user’s name
  • /api/data        — returns the user’s price history / routes
  • /api/update      — agent writes data.json into the user’s folder

The repo can be public because the Flask app sits in front of GitHub Pages.
Only people who are logged in (via email/password, GitHub, or Telegram) can
see the dashboard and their own data.

Run on PythonAnywhere, Render.com, or any Python‑capable host.
"""

import json, os, re, ssl, datetime, urllib.request, urllib.parse
import smtplib
from email.message import EmailMessage

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_NAME = "flight_agent_state.json"
DATA_FILE = os.path.join(BASE, "data.json")

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

def load_cfg():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)

def _load_users():
    if not os.path.exists(USERS_FILE):
        return {}
    try:
        with open(os.path.join(USERS_DIR, "users.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def _save_users(users):
    with open(os.path.join(USERS_DIR, "users.json"), "w", encoding="utf-8") as f:
        json.dump(users, f, indent=2)

def _hash_pw(pw):
    return generate_password_hash(pw, method="pbkdf2:sha256", salt_length=16)

def _load_user_data(username):
    data_file = os.path.join(USERS_DIR, username, "data.json")
    if not os.path.exists(data_file):
        return {"routes": [], "updated": None, "errors": []}
    try:
        with open(os.path.join(USERS_DIR, username, "data.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"routes": [], "updated": None, "errors": []}

def _save_user_data(username, data):
    data_file = os.path.join(USERS_DIR, username, "data.json")
    with open(os.path.join(USERS_DIR, username, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)

def _load_users():
    if not os.path.exists(USERS_FILE):
        return {}
    try:
        with open(os.path.join(USERS_DIR, "users.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def _save_users(users):
    with open(os.path.join(USERS_DIR, "users.json"), "w", encoding="utf-8") as f:
        json.dump(users, f, indent=2)

def _hash_pw(pw):
    return generate_password_hash(pw, method="pbkdf2:sha256", salt_length=16)

def _add_default_user_if_missing():
    users = _load_users()
    if not users:
        owner_name = "owner"
        users[owner_name] = {
            "password_hash": _hash_pw("ChangeThis123!"),
            "email": "owner@example.com",
            "is_owner": True,
        }
        _save_users(users)

_add_default_user_if_missing()

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if request.args.get("provider") == "github":
            return redirect(url_for("github_login"))
        return render_template("login.html", error=None, github_client_id=GITHUB_CLIENT_ID)

    data = request.form
    identifier = data.get("identifier", "").strip()
    password = data.get("password", "").strip()
    users = _load_users()

    if "@" in identifier:
        user = None
        for u, udata in users.items():
            if udata.get("email") == identifier and check_password_hash(udata["password_hash"], password):
                user = u
                break
        if not user:
            return render_template("login.html", error="Invalid email or password", github_client_id=GITHUB_CLIENT_ID)

    tg_init_data = request.headers.get("X-Telegram-Initdata")
    if tg_init_data:
        tg_user = "telegram_" + secrets.token_hex(2)
        users = _load_users()
        users[tg_user] = users.get(tg_user, {"password_hash": "", "email": "", "telegram_id": tg_init_data[:32], "is_owner": False})
        _save_users(users)
        session["user"] = tg_user
        session.permanent = True
        return jsonify({"ok": True, "user": tg_user})

    data = request.form
    identifier = data.get("identifier", "").strip()
    password = data.get("password", "").strip()
    users = _load_users()

    if "@" in identifier:
        user = None
        for u, udata in users.items():
            if udata.get("email") == identifier and check_password_hash(udata["password_hash"], password):
                user = u
                break
        if not user:
            return render_template("login.html", error="Invalid email or password", github_client_id=GITHUB_CLIENT_ID)

    session["user"] = user
    session.permanent = True
    return jsonify({"ok": True, "user": user})

@app.route("/logout")
def logout():
    session.pop("user", None)
    return jsonify({"ok": True})

@app.route("/api/me")
def api_me():
    user = session.get("user")
    if not user:
        return jsonify({"logged_in": False})
    users = _load_users()
    udata = users.get(user, {})
    return jsonify({
        "logged_in": True,
        "username": user,
        "email": udata.get("email"),
        "is_owner": udata.get("is_owner", False),
        "github_id": udata.get("github_id"),
    }

@app.route("/api/data")
def api_data():
    user = session.get("user")
    if not user:
        return jsonify({"error": "not_logged_in"})
    data = _load_user_data(user)
    return jsonify(data)

@app.route("/api/update", methods=["POST"])
def api_update():
    user = session.get("user")
    users = _load_users()
    udata = users.get(user, {})
    if not udata.get("is_owner") and user != "owner":
        return jsonify({"error": "not_authorized"}), 403
    payload = request.get_json()
    if not payload or "data" not in payload or "username" not in payload:
        return jsonify({"error": "bad_payload"}), 400
    target_user = payload["username"]
    if target_user != user and target_user != "owner":
        return jsonify({"error": "not_authorized"}), 403
    _save_user_data(target_user, payload["data"])
    return jsonify({"ok": True, "saved_to": target_user})

@app.route("/")
def index():
    user = session.get("user")
    if not user:
        return render_template("login_prompt.html")
    udata = _load_users().get(user, {})
    user_data = _load_user_data(user)
    return render_template(
        "dashboard.html", username=user, user_data=user_data, is_owner=udata.get("is_owner", False)
    )

@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        os.path.join(app.root_path, "static"),
        "favicon.ico",
        mimetype="image/vnd.microsoft.icon",
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
