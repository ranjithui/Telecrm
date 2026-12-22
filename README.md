# CUG CRM — Phase 1 (CRM core)

Two parts:

- `backend/`: FastAPI and Postgres. It handles sign-in, roles, leads, import, follow-ups, and settings.
- `web/`: the Next.js screens. The browser only talks to the web app, which passes every `/api/...` call on to the backend.

## Try it on your computer (demo data, no Supabase needed)

Open two PowerShell windows.

**Window 1: backend**

```powershell
cd "E:\Call tracking automation\crm\backend"
uv run alembic upgrade head
uv run python -m app.demo_seed
uv run uvicorn app.main:app --port 8000 --reload
```

`demo_seed` creates the company "Demo Realty" with 6 users and 40 leads. It only works on the local `dev.db` file. Every demo login and the shared demo password are listed at the top of `backend/app/demo_seed.py`. Sign in as `admin@demo.local` (admin and manager) or `priya@demo.local` (telecaller) to see the difference between roles.

To start over, delete `backend\dev.db` and run the first two commands again.

**Window 2: web**

```powershell
cd "E:\Call tracking automation\crm\web"
npm run dev
```

Then open http://localhost:3000.

There is a small test file for the import screen at `sample-data/sample-import.csv`. It has one repeated number, one row with no phone, and one unknown project.

## Connect Supabase (your real database)

1. Create a project at supabase.com and pick the **Mumbai (ap-south-1)** region. Choose a strong database password and keep it in your password manager.
2. In Supabase, go to **Project settings → Database → Connection string**, choose **Session pooler**, and copy the URI.
3. In `backend`, copy `.env.example` to `.env` and fill it in:
   - `DATABASE_URL`: the URI, with your password in place of `[YOUR-PASSWORD]`.
   - `JWT_SECRET`: make one with `uv run python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   - `COOKIE_SECURE=false` while testing on your computer; `true` once the site runs on https.
4. Create the tables and your first admin. The seed command asks for the admin password; it is not saved anywhere in plain text:

```powershell
cd "E:\Call tracking automation\crm\backend"
uv run alembic upgrade head
uv run python -m app.seed --company "Your Company Name" --name "Your Name" --login you@example.com
```

5. Start the backend and web as above and sign in. Add your team under **Settings → Users and roles**, and your projects under **Settings → Projects**.

`.env` is listed in `.gitignore`. Never share it or commit it.

## Checks

```powershell
cd "E:\Call tracking automation\crm\backend"; uv run pytest -q
```

```powershell
cd "E:\Call tracking automation\crm\web"; npm run lint; npm run build
```

## What Phase 1 covers

- Sign-in, with five roles: telecaller, sales, team leader, manager, and admin. Each role sees only its own leads.
- Lead list with tabs (New, Follow-up due, No next step, Unassigned), filters, search, bulk reassign, and CSV export (managers only).
- Lead page with the stage steps, the outcome form after each call, notes, follow-ups, and a full timeline.
- Excel/CSV import:
  - columns are matched automatically
  - duplicates and invalid numbers are checked
  - returning leads are reopened
  - leads are assigned round-robin, to one person, or left unassigned
- Follow-ups grouped as Overdue, Today, Tomorrow, and Next 7 days.
- Settings: users and roles, projects, stage names and win chances, call outcomes, lost reasons, and hiding phone numbers from telecallers.

The sidebar items marked Phase 2–4 (Calls, Overview, Pipeline board, Site visits, Team, Reports) come in later phases.
