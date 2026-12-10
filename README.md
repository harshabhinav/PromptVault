# PromptVault — Save, Version & Evaluate AI Prompts Anywhere

**Capture prompts from any AI tool. Version them. Diff them like code. Have Gemini judge which prompt is better.**

PromptVault is a prompt management workspace that brings Git-style version control and AI-powered evaluation to your prompt engineering. Save prompts straight from ChatGPT, Claude, Gemini, Perplexity and Grok with the Chrome extension, organize them into blueprints, track every revision, compare versions line-by-line, and run head-to-head AI evaluations against ten rubric parameters.

## ✨ Features

- **Chrome Extension:** One-click capture from ChatGPT, Claude, Gemini, Perplexity and Grok; floating widget for quick-save; auto-syncs with your signed-in workspace.
- **Blueprint Management:** Organize prompts into folders, describe them, pin favorites, fork, search, and quick-navigate via Cmd/Ctrl+K command palette.
- **Version Control:** Every edit becomes V1, V2, V3… with optional commit messages, system/user prompt split, and a full revision log.
- **Git Diff:** Line-by-line visual comparison between any two versions — additions, deletions and modifications highlighted in classic diff colors.
- **AI Evaluation (Gemini):** Compare two prompt versions head-to-head using Google Gemini as the judge. Two modes:
  - **Static:** Judge the prompts themselves on Clarity, Specificity, Context Quality, Instruction Quality, Completeness, Constraint Handling, Output Formatting, Ambiguity, Consistency and Task Alignment.
  - **Performance:** Execute both prompts against your own test inputs and judge the real outputs, with position-bias shuffling and weighted scoring.
- **Evaluation History:** Every run is saved per-user with winner, score delta, confidence tier, verdict, strengths, weaknesses and suggestions.
- **Dashboard & Activity:** At-a-glance stats, recent activity feed, pinned blueprints, regression warnings.
- **Supabase Authentication:** Email + password sign-in, session persistence, ES256 JWT verification on the backend via JWKS.
- **Encrypted-at-rest API keys:** Your Gemini key is stored per-user, encrypted with Fernet, and never returned to the browser.

## 🛠️ Tech Stack

| Layer | Technologies |
|---|---|
| Frontend | React 18, Vite 5, TypeScript, Tailwind CSS, framer-motion, Lenis (smooth scroll) |
| Data Fetching | TanStack Query, Axios |
| Backend | Python 3.11+, FastAPI, Uvicorn |
| Database & ORM | Supabase (PostgreSQL), SQLModel, SQLAlchemy, psycopg3 |
| Migrations | Alembic |
| Authentication | Supabase Auth (ES256 JWT + JWKS) |
| Encryption | Fernet (cryptography) — per-user API key encryption at rest |
| AI Provider | Google Gemini (user-provided key, configured in-app) |
| Browser Extension | Chrome Extension Manifest V3 |

## 🏗️ Project Structure

```text
PromptVault/
├── frontend/              # React 18 + Vite dashboard (port 3001)
│   ├── src/pages/         # Dashboard, Git Diff, AI Evaluation, Settings, Login
│   ├── src/components/    # Layout, motion primitives, UI kit
│   └── src/services/api.ts
├── backend/               # FastAPI (port 8000)
│   ├── app/routes/        # auth, blueprints, versions, compare, evaluation, settings, …
│   ├── app/services/      # evaluation_service, credential_service, providers/
│   ├── app/models/        # SQLModel tables
│   ├── app/utils/         # encryption (Fernet), datetime helpers
│   └── alembic/           # database migrations
└── extension/             # Chrome MV3 extension
    ├── background.js      # service worker (auth, save, token bridge)
    ├── content.js         # per-site capture
    └── popup.html         # toolbar popup UI
```

## 🚀 Getting Started

### Prerequisites

- Python 3.11+
- Node.js 18+ and npm
- A Supabase project (free tier works) — used for both auth and Postgres
- A Google Gemini API key (free from https://aistudio.google.com/app/apikey) — users supply their own in the Settings page

### 1. Clone the repository

```bash
git clone https://github.com/harshabhinav/PromptVault.git
cd PromptVault
```

### 2. Set up the backend

```bash
cd backend
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS / Linux:
# source venv/bin/activate

pip install -r requirements.txt
```

Create `backend/.env` (gitignored — never commit secrets):

```env
# Supabase pooled connection (Transaction mode, port 6543)
DATABASE_URL=postgresql+psycopg://postgres.PROJECT_REF:URL_ENCODED_PASSWORD@aws-0-REGION.pooler.supabase.com:6543/postgres

# Supabase project + JWT verification
SUPABASE_URL=https://PROJECT_REF.supabase.co
JWT_SECRET=your-supabase-jwt-secret

# Encrypts per-user API keys at rest (Fernet-compatible, urlsafe base64, 32 bytes)
# If omitted, a key is derived from JWT_SECRET for convenience (set explicitly in production).
APP_ENCRYPTION_KEY=

# Server
HOST=127.0.0.1
PORT=8000
FRONTEND_URL=http://localhost:3001
```

Percent-encode special characters in the password (`?` → `%3F`, `,` → `%2C`, etc.) before pasting into `DATABASE_URL`.

### 3. Apply database migrations

From `backend/`:

```bash
alembic upgrade head
```

### 4. Start the backend

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Swagger docs at http://127.0.0.1:8000/docs.

### 5. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Create `frontend/.env.local`:

```env
VITE_SUPABASE_URL=https://PROJECT_REF.supabase.co
VITE_SUPABASE_ANON_KEY=sb_publishable_xxxxxxxxxxxxxxxxxxxx
```

Visit http://localhost:3001 (Vite falls back from 3000 automatically if it's taken).

### 6. Load the Chrome extension

1. Open `chrome://extensions/`
2. Enable **Developer mode**
3. Click **Load unpacked**
4. Select the `extension/` folder from this repo
5. Pin the PromptVault extension to your toolbar

### 7. Add your Gemini API key

After signing in, open **Settings** in the sidebar, paste your Google Gemini API key, click **Save Key**, then **Test Connection**. The key is encrypted server-side with Fernet before storage and is never returned to the browser — only a masked preview (`AIza…abcd`) is ever shown back.

Now **AI Evaluation** will work end-to-end.

## 🧪 Testing

Backend:

```bash
cd backend
pytest
```

Frontend typecheck + production build:

```bash
cd frontend
npm run build
```

End-to-end flows worth verifying:

- Sign-up → sign-in → Dashboard loads
- Save a prompt via the Chrome extension on chatgpt.com or claude.ai
- Create 2 versions of a blueprint → **Git Diff** → inspect additions/deletions
- **AI Evaluation** → Static mode on two versions → winner + parameter bars render
- **AI Evaluation** → Performance mode with a test input → outputs appear + winner reported
- Settings → remove API key → Evaluation page shows **"Configure your AI API key in Settings…"** banner with CTA button

## 🔒 Security Notes

- API keys (Gemini) are encrypted with Fernet (`pv1:` ciphertext prefix) before being written to Postgres.
- Keys never cross the API boundary — responses carry only `{ configured, masked, model }`.
- Supabase JWTs are verified against the project's JWKS (ES256). HS256 legacy fallback is supported for older projects.
- Never commit `backend/.env` or `frontend/.env.local`; both are gitignored.

## 🗺️ Roadmap

- Multi-provider evaluation (OpenAI, Anthropic) alongside Gemini
- Prompt export / import (JSON, Markdown)
- Team workspaces, sharing and role-based access
- Playground for one-off prompt experimentation with variable binding
- Scheduled regression evaluations

## 🤝 Contributing

Contributions, bug reports, and feature suggestions are welcome. Fork the repo, create a feature branch, run `npm run build` + `pytest`, and open a pull request.

## 👨‍💻 Author

**Harsh Abhinav**

- GitHub: [@harshabhinav](https://github.com/harshabhinav)
- Repository: [PromptVault](https://github.com/harshabhinav/PromptVault)

---

**PromptVault — Save anywhere. Version every change. Let AI judge the winner.**
