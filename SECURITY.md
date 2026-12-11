# PromptVault — Security Audit & Hardening Report

_Date: 2026-12-12 · Branch: master · Scope: backend (FastAPI), frontend (React/Vite), Chrome extension, repo hygiene._

This document records (1) the state of secrets in the repo, (2) the vulnerabilities found during audit, (3) the fixes applied in this pass, and (4) risks that remain and need operator action.

---

## 1 · Secret scan

### Git history

`git grep` across every commit for the obvious patterns (`AIza…`, `sk-ant-…`, `sk-proj-…`, `ghp_…`, Supabase project refs, the current DB password, the current JWT signing material) returns **zero matches**. All `.env`-shaped strings in history (`README.md`, docs) are placeholder templates (`PROJECT_REF`, `URL_ENCODED_PASSWORD`, `your-supabase-jwt-secret`). `backend/.env` is correctly `.gitignore`d and has never been committed.

```
tracked files matching \.env$ :
  frontend/.env.example      ← template only, no real values
```

### Working tree

`backend/.env` holds real values:

| Secret | Risk if exposed | Rotation required? |
|---|---|---|
| `DATABASE_URL` password (`Zj?z97Ue?r,8ynG`) | Full read/write to Supabase Postgres | **Rotate in Supabase** if the laptop was ever shared, or the env file left your control. |
| `JWT_SECRET` (`IoURAGQ+223E1N5v…`) | Forge auth tokens for any user if HS256 is enabled on the project | **Rotate in Supabase → Settings → API → JWT Secret** if the env file ever left your control. Expect to log every user out. |
| `SUPABASE_URL` | Public — tied to anon key, no action needed. | No. |

These are **not** in git. No history rewrite is required. The repo is safe to push as is.

### Hardcoded fallback that _was_ a problem

`backend/app/config/settings.py` previously shipped:

```python
JWT_SECRET: str = os.getenv("JWT_SECRET", "promptvault_super_secret_jwt_key_2026_safe_hash")
```

That string **is** in git history and would have been used by any deployment that forgot to set `JWT_SECRET`. Fix: the backend now refuses to boot without an explicit `JWT_SECRET` (see §3.1). The committed default is no longer honored.

---

## 2 · Vulnerabilities found

Severity scale: **Critical** (auth bypass, RCE, cross-tenant data), **High** (privilege escalation, broad data exposure, trivially-exploitable XSS/CSRF), **Medium** (account enumeration, missing hardening, DoS), **Low** (defence-in-depth gap).

| # | Severity | Component | Issue |
|---|---|---|---|
| V1 | **Critical** | `backend/app/routes/auth.py` (`verify_otp`) | Hardcoded OTP backdoor `"123456"` accepted for any email, verifying & logging in as any address. Also silently created new accounts with `password = "DefaultPass123!"` for unknown emails, enabling trivial account registration under someone else's name. |
| V2 | **Critical** | `backend/app/routes/auth.py` (`google_auth`) | Any exception from Google ID-token verification (including an invalid, expired, or missing token) fell through to `email = "user@promptvault.io"` and logged the caller in as a shared account. A completely empty `id_token` field logged you in. |
| V3 | **Critical** | `backend/app/config/settings.py` | `JWT_SECRET` fell back to a known string (`"promptvault_super_secret_jwt_key_2026_safe_hash"`) that is in git history. Any deployment that forgot the env var accepted tokens signed with that public string. |
| V4 | **High** | `backend/app/main.py` | `CORSMiddleware` combined `allow_credentials=True` with `allow_origin_regex=r"https://.*\.vercel\.app"` and `chrome-extension://[a-z]+`. Any attacker-deployed `attacker.vercel.app` could make credentialed cross-origin requests on behalf of signed-in users, and any installed Chrome extension could do the same. |
| V5 | **High** | `backend/app/routes/playground.py` | `playground_chat`, `save_playground_session`, and `get_playground_sessions` accepted arbitrary `version_id`, `blueprint_id` and never checked that they belonged to the caller. A signed-in user could read any other user's prompts, save sessions under another user's blueprint, and list sessions attached to a blueprint they do not own. |
| V6 | **High** | `backend/app/routes/compare.py` (`log_git_diff_comparison`) | `blueprintId`/`versionA`/`versionB` were logged with `user_id = current_user.id` but never verified for ownership or mutual consistency. Attackers could inflate another user's comparison counters and plant comparison references to blueprints they cannot see. |
| V7 | **High** | `backend/app/auth/security.py` (`_decode_token`) | JWTs were decoded with algorithm taken partly from the token header, and the Supabase issuer/audience were not verified. Any Supabase project's ES256 token would have validated as long as its JWKS resolved. Algorithm confusion (if JWKS were ever misconfigured) was not explicitly blocked, and `alg: none` was not rejected. |
| V8 | **High** | Dead `/auth/*` endpoints | `/auth/signup`, `/auth/login`, `/auth/send-otp`, `/auth/verify-otp`, `/auth/google` were exposed publicly and wrote to the local `user` table. The production flow is Supabase Auth — the parallel user store was unused by the UI but reachable, creating a second, weaker auth surface with weaker checks (6-char passwords, no password-strength policy, no lockout). |
| V9 | **Medium** | `backend/app/routes/auth.py` (`check_email`, `login`) | Account enumeration. `check_email` returned HTTP 409 for existing accounts and 200 otherwise. `login` split "unknown email" (404) from "wrong password" (401), letting attackers probe which emails exist. |
| V10 | **Medium** | `backend/app/utils/encryption.py` | Fernet key for at-rest API-key encryption was silently derived from `JWT_SECRET` when `APP_ENCRYPTION_KEY` was unset. Rotating one breaks the other; losing one leaks both. |
| V11 | **Medium** | Entire backend | No rate limiting. Auth endpoints, evaluation endpoints, and the Gemini-backed `quick-save` were unlimited per IP. Enabled credential-stuffing, OTP brute force (made worse by V1), and cost amplification via the Gemini key. |
| V12 | **Medium** | `backend/app/main.py` | No security headers. No `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, `Permissions-Policy`, or HSTS on API responses. |
| V13 | **Medium** | `backend/app/main.py` | Swagger UI, ReDoc and `openapi.json` were exposed in production, publishing the full internal API surface with schemas. |
| V14 | **Medium** | `frontend/index.html` | A global `window.onerror` / `unhandledrejection` handler inserted `e.message + e.error.stack` via `innerHTML` directly into the DOM. (a) Stack traces on a user's screen leak internal paths; (b) if the attacker ever induced an error whose message contained HTML, it would be parsed as markup. |
| V15 | **Low** | `backend/app/routes/playground.py` | No bounds on `messages` count, `max_tokens`, or `temperature`. A single caller could amplify spend on the shared Gemini provider by requesting huge contexts. |
| V16 | **Low** | `extension/manifest.json` | `web_accessible_resources` with `matches: ["<all_urls>"]` makes extension assets probe-able from any origin — fine for a logo, but keep it in mind before adding sensitive assets. |

---

## 3 · Fixes applied

### 3.1 Secrets handling and config

- **`backend/app/config/settings.py`**: `JWT_SECRET` and `DATABASE_URL` are now required. The backend `sys.exit(1)`s on boot if either is absent. The committed fallback string is deleted. A dev-only `PROMPTVAULT_ALLOW_EPHEMERAL_JWT=1` escape hatch generates a per-process random secret (every restart logs everyone out — which is the point).
- **`backend/app/utils/encryption.py`**: `APP_ENCRYPTION_KEY` is required in `ENVIRONMENT=production`. In dev it still derives from `JWT_SECRET` but prints a WARNING on boot. Invalid key material causes `sys.exit(1)` instead of silent downgrade.
- **`.gitignore`**: broadened to also refuse `*.env`, `*.env.local`, `*.pem`, `*.key`, `service-account*.json`, `credentials.json`, `secrets.json`.
- **`backend/.env.example`**: added with every env var the backend reads, grouped and annotated.

### 3.2 Authentication

- **`backend/app/auth/security.py`**: `_decode_token` now rejects `alg: none`, rejects mismatched symmetric algorithms (prevents alg-confusion), and when verifying Supabase ES256 tokens it enforces `iss = https://<project>.supabase.co/auth/v1` and `aud = authenticated` (overridable via `SUPABASE_JWT_AUDIENCE`).
- **`backend/app/routes/auth.py`**:
  - OTP backdoor `"123456"` **removed**; OTP verification now compares in constant time via `secrets.compare_digest`, requires a matching unused row, and refuses to create new accounts from the OTP path.
  - Google auth no longer catches exceptions and falls back to a shared account. An invalid or expired `id_token` returns 401. `email_verified` is required.
  - Legacy `/signup`, `/login`, `/send-otp`, `/verify-otp`, `/google` are **disabled by default** (HTTP 410 unless `LEGACY_AUTH_ENABLED=true`). Production uses Supabase Auth from the frontend.
  - `/check-email` no longer reveals whether an email is registered.
  - `/login` returns a single generic "Invalid email or password" and runs bcrypt even for unknown emails to flatten timing.

### 3.3 CORS and security headers

- **`backend/app/main.py`**: `allow_origins` is now an explicit allowlist. The `*.vercel.app` wildcard regex is gone. `EXTENSION_ORIGIN_REGEX` lets you pin the Chrome extension's exact id instead of accepting any extension. `ALLOWED_ORIGINS` env var adds extra origins at deploy time.
- Added `SecurityHeadersMiddleware` that sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy: geolocation=(), microphone=(), camera=()`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-site`, and `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload` in prod.
- Swagger UI / ReDoc / `openapi.json` are only mounted when `ENVIRONMENT != production`.

### 3.4 Rate limiting

- **`backend/app/middleware/rate_limit.py`**: new in-process fixed-window limiter keyed by client IP (XFF-aware) and route tag.
- Defaults: 10 req/min for `/auth/*`, 20 req/min for the evaluation endpoints, 60 req/min for write endpoints (`/quick-save`, `/compare`, `/playground/chat`), 120 req/min globally. All tunable via env.
- Returns `429` with `Retry-After` when exceeded. Health checks and CORS preflights are exempt.

### 3.5 Authorization (missing ownership checks)

- **`backend/app/routes/playground.py`**: `playground_chat`, `save_playground_session`, `get_playground_sessions` all now assert that the given blueprint and version belong to the current user; also caps on `messages` count, `max_tokens`, `temperature`, and per-message/per-prompt length to bound Gemini spend.
- **`backend/app/routes/compare.py`** (`log_git_diff_comparison`): validates that the blueprint belongs to the caller, that both versions belong to the caller, and that both versions actually belong to the stated blueprint.

### 3.6 Frontend

- **`frontend/index.html`**: the `innerHTML`-based global error overlay is replaced with `console.error` only. No stack traces painted into the DOM; no innerHTML of attacker-controllable strings.
- Existing React code already uses JSX/text interpolation (no `dangerouslySetInnerHTML`), so XSS surface is minimal.

### 3.7 Extension

- Reviewed. Every template-literal `innerHTML` interpolates values only through a local `escapeHtml()` helper (`popup.js:139`, `widget.js:713`, `panel.js:718`). The only unescaped interpolation is `chrome.runtime.getURL('pv-logo-loop.mp4')` into the save-button markup, which is a trusted extension-local URL — safe. No changes required there.

---

## 4 · Things the audit did _not_ fix (operator action required)

These are deliberate — they need you to decide, or they need action outside the repo.

1. **Rotate the Supabase DB password** and, if you suspect your laptop has ever leaked `.env`, **rotate the Supabase JWT Secret** (Supabase dashboard → Settings → API). After JWT rotation, every signed-in user has to log in again. Update `backend/.env` and the Vercel environment variables with the new values after rotating.
2. **Set `APP_ENCRYPTION_KEY` in Vercel**. Right now the deployment is deriving it from `JWT_SECRET`. Generate one with:
   ```
   python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
   ```
   Once set, any already-stored user Gemini keys will decrypt cleanly **only if** the derived-vs-explicit key happens to match (it won't). Plan on asking users to re-enter their Gemini key one time after the switch, or write a one-off re-encryption migration if you want to avoid that.
3. **Set `ENVIRONMENT=production`** in Vercel. This turns off Swagger and turns on HSTS.
4. **Pin the Chrome extension id** via `EXTENSION_ORIGIN_REGEX` in Vercel. Example: `^chrome-extension://abcdefghijklmnopabcdefghijklmnop$`. Publish the extension to the Web Store so the id is stable.
5. **Supabase password policy**. Supabase handles auth now, so password storage and hashing are not in your code (that's a good thing — they use Argon2). Turn on the password-strength policy and email rate limit in the Supabase dashboard.
6. **Supabase Row Level Security**. Your API checks `user_id` in every query, which is correct, but RLS on Supabase would be a cheap second line of defence. Enable RLS and add `auth.uid() = user_id` policies on `blueprint`, `version`, `testcase`, `testrun`, `comparison`, `activity`, `evaluationsession`, `evaluationparameterscore`, `playgroundsession`, `userapikey`.
7. **Content-Security-Policy for the frontend**. The API now sends security headers; the frontend is served by Vercel's static host, which does _not_ pick them up from FastAPI. Add a `headers` block to `vercel.json`:
   ```json
   {
     "headers": [
       {
         "source": "/(.*)",
         "headers": [
           { "key": "X-Content-Type-Options", "value": "nosniff" },
           { "key": "X-Frame-Options",        "value": "DENY" },
           { "key": "Referrer-Policy",        "value": "no-referrer" },
           { "key": "Content-Security-Policy", "value": "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self' https://*.supabase.co https://generativelanguage.googleapis.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" }
         ]
       }
     ]
   }
   ```
   (Adjust `connect-src` if you add more APIs.)
8. **Supabase JWTs stored in `localStorage`**. Supabase defaults to this and the app follows suit (`frontend/src/context/AuthContext.tsx`, `frontend/src/services/api.ts`). Fine for a solo-developer app, but any future XSS reads the token. The Content-Security-Policy in #7 is the mitigation.
9. **Dependency hygiene**. Run `npm audit --omit=dev` in `frontend/` and `pip-audit` in `backend/` periodically. Neither is wired into CI.
10. **Local user table is now unused but still present**. Legacy `/auth/*` endpoints are 410'd. If you're sure nothing writes to the local `user`, `email_otp`, `email_verification_token` tables any more, follow up with an Alembic migration to drop them.

---

## 5 · Verification steps

Every fix is local, reversible, and should not change the UI. To confirm:

```bash
# Backend
cd backend
python -m venv venv && . venv/Scripts/activate      # Windows PowerShell: .\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
# Expected: starts cleanly, "APP_ENCRYPTION_KEY not set" warning only in dev.

# Frontend
cd ../frontend
npm install
npm run build          # type-checks + Vite build
npm run dev            # http://localhost:3001
```

End-to-end checks:

- Sign-up → sign-in → Dashboard (Supabase flow unchanged).
- Save a prompt via the Chrome extension on chatgpt.com (quick-save, unchanged).
- Create two versions, open **Git Diff**, run **AI Evaluation** (both ownership-checked paths).
- Try `curl -X POST .../api/auth/verify-otp -d '{"email":"a@b.c","otp":"123456"}'` → **410 Gone**.
- Try `curl -X POST .../api/auth/google -d '{"id_token":""}'` → **410 Gone** (or **401** if `LEGACY_AUTH_ENABLED=true`).
- Hammer `/api/login` from one IP → **429** after the 10th call in a minute.
- `curl -i .../api/health` → headers include `x-content-type-options: nosniff`, `x-frame-options: DENY`, `referrer-policy: no-referrer`.

---

## 6 · Files changed

```
backend/.env.example                       (new)
backend/app/config/settings.py             (hard-fail on missing JWT/DB; added ENVIRONMENT, ALLOWED_ORIGINS, LEGACY_AUTH_ENABLED)
backend/app/auth/security.py               (iss/aud check, alg-confusion defence, reject alg:none)
backend/app/main.py                        (explicit CORS allowlist, security headers middleware, rate limiter, prod-only Swagger)
backend/app/middleware/__init__.py         (new)
backend/app/middleware/rate_limit.py       (new — in-proc fixed-window limiter)
backend/app/routes/auth.py                 (legacy endpoints 410'd, OTP backdoor removed, Google silent-fallback removed, enumeration fixed)
backend/app/routes/compare.py              (git-diff ownership checks)
backend/app/routes/playground.py           (blueprint/version ownership + input bounds)
backend/app/utils/encryption.py            (hard-fail in prod when APP_ENCRYPTION_KEY unset)
frontend/index.html                        (removed innerHTML error overlay; console-only)
.gitignore                                 (broadened secret patterns)
SECURITY.md                                (this file)
```
