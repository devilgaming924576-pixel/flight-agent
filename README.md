Python 3.15.0 (tags/v3.15.0:d220409, Oct  9 2026, 11:55:56) [MSC v.1951 64 bit (AMD64)] on win32
Enter "help" below or click "Help" above for more information.
# FlightAgent — cloud edition (multi-source, trusted sites, dashboard + login)

Runs **in the cloud on GitHub Actions**, hourly, 24/7 — your PC can be off.

## ✨ What's new: Login‑protected dashboard
- The public repo URL (`https://<your-username>.github.io/flight-agent/`) now shows a **login prompt**.
- After logging in (with the email/password you set, or via Telegram), the user sees **their own price charts, routes, and alerts**.
- The **owner** (first account created) can view all data, manage other users, and trigger agent updates.
- Without login, visitors see a "Please log in" message — **no data is exposed**.

## Core features (unchanged)
- **Watches as many routes as you want** (`config.json`)
- **Checks ONLY the sites you trust** (see `TRUSTED_SOURCES` whitelist below). Unknown sites are silently ignored.
- **Messages you (Telegram or email) ONLY when a price goes low** — never "all good" pings.
- **A live dashboard site** (Flask backend + GitHub Pages) with price line charts per source, best‑price pill, and source comparison.
- **Records check/message errors** and auto‑retries failed messages.

## Files (updated)

| File | Role |
|---|---|
| `app.py` | Flask backend: email/password, GitHub OAuth, Telegram auth, per‑user data isolation. |
| `flight_agent_cloud.py` | The agent: checks routes, writes data to the **logged‑in user's** folder. |
| `config.json` | YOUR settings — routes + sources + targets. Add your own Google Flights / Kayak / etc. URLs. |
| `index.html` | The dashboard frontend (rendered by Flask only after login). |
| `users.json` (auto‑created) | Stores password hashes, emails, GitHub IDs, Telegram IDs, and the **is_owner** flag. |
| `users_data/<username>/data.json` | Each user's price history, routes, errors — isolated per account. |
| `.github/workflows/check.yml` | Hourly schedule + auto‑commit of data. |

## Trusted sources (the "whitelist")

| Key | Host |
|---|---|
| `google_flights` | `flights.google.com` |
| `kayak` | `kayak.com` |
| `skyscanner` | `skyscanner.com` |
| `expedia` | `expedia.com` |
| `american` | `aa.com` |
| `united` | `united.com` |
| `delta` | `delta.com` |
| `southwest` | `southwest.com` |
| `frontier` | `frontier.com` |
| `spirit` | `spirit.com` |
| `alaska` | `alaskaair.com` |
| `jetblue` | `jetblue.com` |
| `allegiant` | `flyallegiant.com` |
| `easyjet` | `easyjet.com` |
| `ryanair` | `ryanair.com` |
| `lufthansa` | `lufthansa.com` |
| `airfrance` | `airfranceklm.com` |
| `emirates` | `emirates.com` |
| `qatar` | `qatarairways.com` |
| `british_airways` | `ba.com` |

You can add more entries to the `TRUSTED_SOURCES` dict in `flight_agent_cloud.py`.

## Adding routes

Each route is a block in the `"routes"` list of `config.json`:

```json
{ "route": "SFO to LAX",
  "target": 180,
  "baseline_price": 250,
  "sources": [
    { "name": "google_flights", "url": "<google flights search URL>", "label": "Google Flights" },
    { "name": "kayak", "url": "<kayak search URL>", "label": "Kayak" }
  ]
}
```

- `url` — open the site, do the flight search, copy the **address‑bar URL**.
- `target` — your "cheap" price; low‑price message fires at ≤ target.
- `baseline_price` — optional; first price you saw.
- `name` — must match a key in the whitelist above.

## Setup (one time, ~20‑25 minutes)

1. **GitHub repo**: github.com → **New repository** → `flight-agent` (public is fine – the backend protects the data).
2. **Enable GitHub OAuth** (required for GitHub login):
   - Go to **GitHub Settings → Developer settings → OAuth Apps → New OAuth App**.
   - **Application name**: `FlightAgent`
   - **Homepage URL**: `https://<your-username>.github.io/flight-agent/`
   - **Authorization callback URL**: `https://<your-username>.github.io/flight-agent/github/callback`
   - Click **Register application**.
   - Copy the **Client ID** and **Client Secret** into your repo secrets:
     - `GITHUB_CLIENT_ID` = the Client ID
     - `GITHUB_CLIENT_SECRET` = the Client Secret
     - `GITHUB_CALLBACK_URL` = the callback URL above (or `http://localhost:5000/github/callback` if you're just testing locally).
3. **Upload files** (repo → **Add file** → **Upload files**):
   - `app.py`, `flight_agent_cloud.py`, `config.json` in the root
   - `index.html` in the root
   - `.github/workflows/check.yml` → **Create new file**, type the exact path, paste.
   - `templates/` folder → **Upload files** (`login.html`, `dashboard.html`, `login_prompt.html`).
4. **Enable GitHub Pages**: repo → **Settings** → **Pages** → Source: **GitHub Actions**. Your site will live at `https://<your-username>.github.io/flight-agent/`.
5. **Add the GitHub secret** (repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:
   - `GITHUB_CLIENT_ID` — from your OAuth app
   - `GITHUB_CLIENT_SECRET` — from your OAuth app
   - `GITHUB_CALLBACK_URL` — `https://<your-username>.github.io/flight-agent/github/callback`
   - `FLASK_SECRET_KEY` — any random string (e.g., `flight-secret-2026`)
   - Optional: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (for Telegram login/alerts)
6. **First run**: Actions tab → **FlightAgent** → **Run workflow**. The site will start at the GitHub Pages URL.
7. **Create your first account**:
   - Visit the live site. You'll see a login box with three options:
     - **Email + password** – enter any email + set a password (e.g., `ChangeThis123!` — **replace it immediately!**).
     - **GitHub** – click "Continue with GitHub" and authorize the app.
     - **Telegram** – click "Login with Telegram" (only if you set the `TELEGRAM_BOT_TOKEN` secret).
...    - The app auto‑marks the first account as **owner**.
... 8. **Add more users**: owner can add new accounts via the `/admin` endpoint (or by manually editing `users.json`).
... 9. **Edit `config.json`**: paste your Google Flights / Kayak / etc. search URLs + target prices. Push. The agent picks up changes on the next hourly run.
... 
... ## How users access their data
... 
... | User type | How to log in | What they see |
... |---|---|---|
... | **Owner** | Email + password you set first **or** GitHub OAuth | All routes, all price histories, can add/edit/delete users, can trigger agent updates |
... | **Regular user** | Email + password **or** GitHub OAuth (first time) | Only *their own* routes/charts/alerts; cannot see other users' data |
... | **Telegram user** | Click "Login with Telegram" (bot token configured) | Same as email user, but authenticated via Telegram |
... 
... ## Honest notes
... - The backend runs on **PythonAnywhere (free hobby plan)**, **Render.com (free tier)**, or any VPS that can run a Flask app. The GitHub Actions workflow automatically restarts the app when you push.
... - **Data isolation**: Each user's price history and routes live in `users_data/<username>/data.json`. The owner can read all folders; regular users can only read their own.
... - **If you forget the password**: the owner can reset it by editing `users.json` and adding a new hash, or create a new admin account via GitHub login.
... - **Security note**: The password hashes use Werkzeug's `generate_password_hash` (pbkdf2:sha256). The `SECRET_KEY` for session signing is generated randomly on first run (`secrets.token_hex(32)`) or read from `FLASK_SECRET_KEY` env var. Keep `users.json` and `app.py` safe — they contain password hashes and GitHub user IDs.
... - **OAuth scopes**: The app only requests `read:user` and `user:email` scopes from GitHub. No posting, no DMs, no other permissions.
... 
... ## License
... MIT — free to use, modify, and redistribute. Keep `users.json` safe — it stores password hashes.
... 
