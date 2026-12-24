# smbuclubs

A portal for extracurricular classes at the university. Students browse the catalogue,
join clubs, get promoted from visitor to member and see their weekly schedule. Staff
publish classes, manage meeting slots, memberships and news.

**Live demo:** <https://campus-extra-classes.onrender.com> · API explorer:
<https://campus-extra-classes.onrender.com/docs>

> **Hackathon result.** End-to-end product: accounts and the admin-approval flow, class
> catalogue with weekly meeting slots, visitor/member club roles, members-only news, an
> admin panel, a RU/EN/ZH interface, ranked catalogue search, and a Docker deployment on
> Render + Neon. 10 tables, 3 Alembic migrations, 40 passing tests. Server-side search
> ranking and enrolment are still owned by the search teammate.
>
> The free Render service sleeps after 15 minutes idle — the first request afterwards can
> take up to a minute.

## Stack

| Layer    | Choice                                                       |
| -------- | ------------------------------------------------------------ |
| Runtime  | Python 3.13                                                  |
| Backend  | FastAPI + Uvicorn                                            |
| Views    | Jinja2 templates + vanilla ES modules (no bundler)            |
| Styling  | Plain CSS with design tokens, no build step or CDN            |
| i18n     | JSON dictionaries for English, Russian and Chinese            |
| Storage  | Neon Postgres in production, SQLite locally; SQLAlchemy 2.0 + Alembic |
| Auth     | Argon2 password hashes, opaque session token in an HttpOnly cookie |
| Deploy   | Docker image on Render (free plan) + Neon Postgres            |
| CI       | GitHub Actions: installs dependencies and runs `pytest`       |
| Tests    | 40 tests: page smoke tests, API permissions and flows         |

## Quick start

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli create-superadmin --email root@uni.edu --name "Main Admin"
uvicorn app.main:app --reload
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli create-superadmin --email root@uni.edu --name "Main Admin"
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000> for the site and <http://127.0.0.1:8000/docs> for the API
explorer. Run the tests with `pytest`.

Load the demo catalogue (10 clubs with weekly meeting slots) under an existing administrator:

```powershell
python -m app.cli seed-demo --owner staff@uni.edu
```

The owner account must already have the `admin` or `superadmin` role. Edit
`app/demo_clubs.json` to change the content; existing club codes are skipped, so the
command is safe to run again.

Uploaded covers live in the database, so remove the ones no news post references any more:

```powershell
python -m app.cli prune-media --older-than-days 7
```

Images younger than the threshold are kept, in case an editor uploaded a cover before
saving the post. Run it from time to time (for example from a scheduled job) to keep the
table from growing.

Environment variables (all optional locally):

| Variable                  | Default              | Purpose                                  |
| ------------------------- | -------------------- | ---------------------------------------- |
| `DATABASE_URL`            | `sqlite:///./app.db` | Database connection string               |
| `SESSION_COOKIE_SECURE`   | `0`                  | Set to `1` behind HTTPS so the cookie is `Secure` |
| `GOATCOUNTER_CODE`        | *(empty)*            | GoatCounter site code; empty disables analytics |
| `BOOTSTRAP_ADMIN_EMAIL`   | *(empty)*            | First administrator, created once on startup |
| `BOOTSTRAP_ADMIN_PASSWORD`| *(empty)*            | Password for that account; empty disables creation |
| `BOOTSTRAP_ADMIN_NAME`    | `Administrator`      | Display name for the bootstrapped account |
| `SEED_DEMO`               | `0`                  | `1` loads demo accounts, clubs and launch news |
| `SEED_DEMO_PASSWORD`      | `demo12345`          | Password for the demo accounts            |
| `RESEND_API_KEY`          | *(empty)*            | Resend key for confirmation and recovery mail; empty disables both |
| `RESEND_FROM`             | `Campus Clubs <onboarding@resend.dev>` | Sender shown in those messages |
| `RESEND_BASE_URL`         | `https://api.resend.com` | Resend API base URL                  |
| `EMAIL_SEND_TIMEOUT`      | `10`                 | Seconds to wait for one message           |
| `ARK_API_KEY`             | *(empty)*            | Doubao (Volcengine Ark) key; empty disables translation |
| `ARK_MODEL`               | *(empty)*            | Doubao model name or `ep-...` endpoint id |
| `ARK_BASE_URL`            | `https://ark.cn-beijing.volces.com/api/v3` | Ark API base URL |
| `TRANSLATION_TIMEOUT`     | `30`                 | Seconds to wait for one language (one retry) |
| `SUPPORT_TIMEOUT`         | `20`                 | Seconds to wait for one chat answer       |
| `SUPPORT_MAX_TOKENS`      | `500`                | Hard cap on one assistant answer          |
| `SUPPORT_RATE_LIMIT`      | `12`                 | Questions per visitor per minute          |

**First administrator.** Set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` on the
host, deploy once, then remove the password variable. No credentials live in the repository,
and an existing account is never overwritten. The CLI does the same job locally:
`python -m app.cli create-superadmin --email you@uni.edu --name "Your Name"`.

**Demo content.** Demo accounts, the three sample clubs and the launch news are only created
when `SEED_DEMO=1`. Production databases keep exactly the content administrators created, so
a redeploy can never resurrect or reset demo data.

**Uploaded images.** News covers are stored as rows in `media_assets` and served from
`/media/<token>` with a one-year immutable cache. Render's filesystem is ephemeral, so a
disk-based upload folder would lose every image on redeploy; the database survives it. The
limit is 2 MB per image and the format is detected from the file bytes (JPG, PNG, WEBP, GIF),
not from the browser-supplied content type. If traffic outgrows this, swap the storage in
`app/api/upload.py` for S3/R2 and keep the same public URL shape.

## Email confirmation and password recovery

Both features are delivered by [Resend](https://resend.com) through `app.mailer.py`, and both
switch on with `RESEND_API_KEY`:

- **Sign-up confirmation.** A new account starts as `pending` and gets a six-digit code by
  mail (valid 30 minutes, five wrong guesses kill it). Sign-in answers `403` until the code is
  entered on `/register`; `POST /api/auth/resend-verification` sends another one, at most once
  a minute per address. Confirming also signs the person in.
- **Password recovery.** `POST /api/auth/forgot-password` mails a one-time link to
  `/register?reset_token=…`. The link works once, expires after two hours, and saving the new
  password signs every device out. The endpoint always answers `202`, so it cannot be used to
  discover which addresses are registered.
- **Without a key** nothing can be confirmed or mailed: accounts open immediately on sign-up
  and only staff can reset a password, exactly as before.

To enable it, create a Resend API key, verify the sending domain (or keep
`RESEND_FROM=onboarding@resend.dev`, which only delivers to the address that owns the Resend
account), then set `RESEND_API_KEY` and `RESEND_FROM` in the environment and redeploy.

## Automatic translation (Doubao)

News and clubs keep their primary text in English. When staff save a post or a club,
`app/translation.py` asks Doubao (Volcengine Ark) for Russian and Chinese versions and
stores them in the record's `i18n` JSON column. The site then shows the reader's language
throughout.

- **What is translated:** news `title`, `body`, `excerpt`; club `title`, `description`.
  Names, room codes, times and links are kept unchanged by the prompt.
- **Cost control:** each record stores a hash of the text it was translated from. Saving
  again without editing sends nothing; editing the text retranslates only that record.
- **Manual edits win:** a translation entered by hand (or via the API) is never overwritten.
- **Failures are silent:** a timeout or provider error is logged and the post is still
  saved; readers simply see the English text.

To enable it:

1. Sign in to the Volcengine console, open **Ark / 火山方舟**, activate Doubao and create an
   API key under **API Key management**.
2. Create an inference endpoint for a model such as `doubao-1-5-lite-32k` (cheapest option
   is fine for translation) and copy its `ep-...` id, or use the model name directly.
3. Set `ARK_API_KEY` and `ARK_MODEL` in the environment (on Render: Environment → add both,
   then redeploy).

Backfill the content that existed before the key was added:

```powershell
python -m app.cli translate-content
```

The command skips everything that already has a translation of its current text, so it is
safe to run again.

## Support assistant (Doubao)

Every page carries a small chat bubble (`app/static/js/support.js`) that answers visitor
questions about clubs, their schedule and upcoming events. The backend is
`POST /api/support/chat` (`app/api/support.py`), and the prompt lives in `app/support.py`.

- **Grounded, not generic:** each question rebuilds a compact snapshot of published clubs,
  events in the next 45 days and the latest news, and the model is told to use only that
  catalogue. Links come back as `/classes/12` or `/news/7`, which the widget turns into
  anchors.
- **Same provider as translation:** Doubao through `ARK_API_KEY`, `ARK_MODEL` and
  `ARK_BASE_URL`, so one key covers both features. Without a key the endpoint returns 503
  and the widget explains that the assistant is offline.
- **Cost control:** `SUPPORT_MAX_TOKENS` caps one answer, `SUPPORT_RATE_LIMIT` caps
  questions per visitor per minute, history is trimmed to six turns, and only the last
  question plus that snapshot is sent — no full transcripts.
- **Languages:** the answer arrives in the page language (ru/en/zh); the widget's own
  labels are translated through the usual `js.support.*` keys.
- **No personal data:** the snapshot contains only public catalogue text; membership and
  sign-up lists are never included.

On BytePlus ModelArk (Singapore) use `ARK_BASE_URL=https://ark.ap-southeast.bytepluses.com/api/v3`;
the free-tokens mode covers testing without a payment method.

## Analytics and keep-alive

**Analytics.** Create a free site at <https://www.goatcounter.com>, then set
`GOATCOUNTER_CODE` to the site code (for example `smbuclubs`, which serves
`https://smbuclubs.goatcounter.com`). The beacon in `base.html` is only emitted when the
variable is set, so local runs and tests stay silent. Views are counted per path, so
`/classes` and `/classes/42` show up separately; `/api/*` and `/healthz` are not counted.

**Keep-alive.** `.github/workflows/keep-alive.yml` pings `/healthz` every 10 minutes from
GitHub Actions, which keeps the free Render service from sleeping between visitors. Enable
Actions for the repository and adjust the URL by adding a repository variable `SITE_URL`;
the default is the current Render URL. Scheduled workflows are disabled after 60 days
without repository activity, and GitHub may delay a run by several minutes under load, so
treat this as best effort. An external monitor (UptimeRobot, cron-job.org, Better Stack)
configured against `https://<your-service>/healthz` is a good backup and also gives you
downtime alerts by email.

> One always-on free Render service uses about 730 of the 750 instance hours included per
> month. Keep exactly one instance.

## Deploy for free (Render + Neon)

The repository ships a `Dockerfile` and a `render.yaml` blueprint. Deployment is additive:
it adds container files only and changes no templates, CSS, routes or API code, so future
frontend and search commits keep working and auto-deploy on every push to `main`.

Free stack: Render's free Docker web service plus a free Neon Postgres. No disk and no
paid plan, and both free tiers work without a credit card.

1. **Neon** — sign up at <https://neon.tech>, create a project, open *Connect* and copy the
   **direct** connection string (the one without `-pooler`). It starts with `postgresql://`.
2. **Render** — sign up with GitHub, then **New → Blueprint**, pick this repository and
   branch `main`. When Render asks for `DATABASE_URL`, paste the Neon string there.
3. Render builds the image, runs `alembic upgrade head` against Neon and starts uvicorn on
   `$PORT`. The `render.yaml` has no disk; the database is Neon.
4. Create the first main admin. Render's free plan has no Shell, so generate an Argon2
   hash locally and insert it in the Neon **SQL Editor**:
   (with the project dependencies installed: `pip install -r requirements-dev.txt`)

   ```powershell
   python -c "import getpass; from app.security import hash_password; print(hash_password(getpass.getpass()))"
   ```

   ```sql
   INSERT INTO users (email, full_name, password_hash, role, status, created_at, updated_at)
   VALUES ('you@uni.edu', 'Your Name', '<paste-the-hash>', 'superadmin', 'active', NOW(), NOW());
   ```

   Then sign in at `/docs` with `POST /api/auth/login`.

Notes:

- The free Render service sleeps after 15 minutes idle; the first request afterwards takes
  roughly a minute to wake it. Neon also suspends idle compute and wakes on the first query.
- Keep exactly one Render instance on the free plan; scale by upgrading the service.
- Auto-deploy from `main` is enabled in `render.yaml`; if a push does not start a build,
  use **Manual Deploy → Deploy latest commit**.
- `SESSION_COOKIE_SECURE=1` is already set so the session cookie is HTTPS-only.
- Prefer SQLite on a persistent disk? Switch `plan` to `starter`, add the `disk` block back
  and point `DATABASE_URL` at `sqlite:////data/app.db`; the history has that variant.
- Local Docker is optional; `docker build -t campus-extra-classes .` and
  `docker run -p 8000:8000 -e DATABASE_URL=... campus-extra-classes` reproduce the image.

## Project layout

```
app/
  main.py              FastAPI app, page routes, locale middleware
  content.py           navigation, quick links and translation keys
  i18n.py              locale resolution and dictionary loading
  locales/             en.json, ru.json, zh.json
  config.py            environment variables and session settings
  db.py                engine, session factory, declarative base
  models.py            users, profiles, applications, classes, meetings, news, audit log
  schemas.py           request/response models for the JSON API
  services.py          business rules (registration, approvals, classes, news)
  security.py          Argon2 hashing and session tokens
  cli.py               management commands (create the first main admin)
  api/
    deps.py            cookie-session auth and role checks
    auth.py            register, login, logout, me
    admin_applications.py
    students.py        staff-facing student directory
    admins.py          main-admin-facing admin directory and role grants
    classes.py         public catalogue + main-admin writes + weekly slots + memberships
    news.py            public news feed, staff publishing
  templates/           landing, auth, catalogue, class detail, my classes, admin, shell
  static/css/style.css design tokens and all page styles
  static/js/           one ES module per screen, no build step
alembic/               migration environment and 3 versions
tests/                 page smoke tests, API tests and i18n tests
.github/workflows/ci.yml
Dockerfile             production image (migrations + uvicorn)
render.yaml            Render Blueprint: free service, Neon URL, secure cookies
.dockerignore
```

## Pages

| Route           | Template           | Purpose                                         | Status  |
| --------------- | ------------------ | ----------------------------------------------- | ------- |
| `/`             | `index.html`       | Landing page with quick links and news feed      | done    |
| `/register`     | `auth.html`        | Sign up, sign in, session state                  | done    |
| `/classes`      | `classes.html`     | Catalogue with ranked search and filters         | done    |
| `/classes/{id}` | `class_detail.html`| Class page, weekly meetings, join as visitor     | done    |
| `/my-classes`   | `my_classes.html`  | Personal schedule                               | done    |
| `/admin`        | `admin.html`       | Staff panel: classes, slots, members, news       | done    |

Every page is available in English, Russian and Chinese via the header switcher
(`?lang=ru`), and the choice is stored in a cookie. Template copy that is not yet in
`app/locales/` stays in the language the frontend teammate wrote it in.

## Data model

| Table                 | Holds                                                                 |
| --------------------- | --------------------------------------------------------------------- |
| `users`               | one account: lowercase-unique email, Argon2 hash, role, status, timestamps |
| `student_profiles`    | student number (unique), faculty, study year, phone (1:1 with a student) |
| `admin_profiles`      | position, department, approver, approval date (created only on approval) |
| `admin_applications`  | request, motivation, status, reviewer, decision note                   |
| `auth_sessions`       | SHA-256 hash of the cookie token, expiry, revocation                   |
| `audit_log`           | append-only trail: who registered, logged in, approved or rejected what |
| `extra_classes`       | code (unique, upper-case), title, description, optional `i18n` JSON (per-locale overrides), category, teacher, capacity, draft/published/archived |
| `class_memberships`   | one role per person per club: `visitor` (self-joined) or `member` (promoted by staff) |
| `class_meetings`      | weekly slot per class: weekday 0-6, start/end time, room, note, audience `everyone`/`members` |
| `news_posts`          | title, body, optional `excerpt`, optional `image_url`, optional `i18n` JSON, optional club, audience `public`/`members`, author, publication timestamp |

Roles are `student`, `admin` and `superadmin` (the "main admin"). A student self-registers
as `student`; becoming an `admin` happens either through an application approved by a
`superadmin` or through a direct grant by the main admin. Suspended accounts cannot log in.
Only the `superadmin` creates or edits classes; admins and the main admin manage weekly
meeting slots, club memberships and news. Visitors read published classes and public news.

Inside a club a person holds exactly one of two roles: `visitor` or `member`. Anyone signed
in joins a published club as a `visitor` immediately; only staff can promote a visitor to
`member`. A person can never hold both roles in the same club. Members-only meeting slots
and members-only club news are hidden from visitors, outsiders and anonymous readers;
staff still see them for moderation.

## API

| Method | Path                                       | Who may call        |
| ------ | ------------------------------------------ | ------------------- |
| POST   | `/api/auth/register`                       | anyone              |
| POST   | `/api/auth/login`                          | anyone              |
| POST   | `/api/auth/logout`                         | logged in           |
| GET    | `/api/auth/me`                             | logged in           |
| POST   | `/api/admin-applications`                  | student             |
| GET    | `/api/admin-applications/me`               | logged in           |
| GET    | `/api/admin-applications?status=pending`   | main admin          |
| POST   | `/api/admin-applications/{id}/approve`     | main admin          |
| POST   | `/api/admin-applications/{id}/reject`      | main admin          |
| GET    | `/api/students?q=&limit=&offset=`          | admin, main admin   |
| GET    | `/api/students/{id}`                       | admin, main admin   |
| GET    | `/api/admins?q=`                           | main admin          |
| POST   | `/api/admins/grant`                        | main admin          |
| POST   | `/api/admins/{id}/revoke`                  | main admin          |
| GET    | `/api/classes?q=&category=&status=`        | anyone (status only for staff) |
| GET    | `/api/classes/{id}`                        | anyone (unpublished only for staff) |
| POST   | `/api/classes`                             | main admin          |
| PATCH  | `/api/classes/{id}`                        | main admin          |
| POST   | `/api/classes/{id}/archive`                | main admin          |
| POST   | `/api/classes/{id}/meetings`               | admin, main admin   |
| PATCH  | `/api/classes/{id}/meetings/{meeting_id}`  | admin, main admin   |
| DELETE | `/api/classes/{id}/meetings/{meeting_id}`  | admin, main admin   |
| POST   | `/api/classes/{id}/membership`             | anyone signed in (joins as visitor) |
| GET    | `/api/classes/{id}/memberships?role=`      | admin, main admin   |
| PATCH  | `/api/classes/{id}/memberships/{user_id}`  | admin, main admin   |
| DELETE | `/api/classes/{id}/memberships/{user_id}`  | admin, main admin   |
| GET    | `/api/news?q=&class_id=`                   | anyone (members-only posts filtered by club role) |
| GET    | `/api/news/{id}`                           | anyone with the matching club role |
| POST   | `/api/news`                                | admin, main admin   |
| PATCH  | `/api/news/{id}`                           | admin, main admin   |
| DELETE | `/api/news/{id}`                           | admin, main admin   |
| POST   | `/api/support/chat`                        | anyone (rate limited per visitor) |

Schema changes always come with a migration:

```bash
alembic revision --autogenerate -m "what changed"
alembic upgrade head
```

## Adding a page

1. Add the copy to `app/content.py` (or pass data from the route).
2. Add a route in `app/main.py` and a template in `app/templates/`.
3. Add the route to the smoke test in `tests/test_pages.py`.
4. Reuse existing classes (`.card`, `.btn`, `.pill`, `.section`); add new CSS only if needed.

## Team workflow

- **Issues first.** Every task has a GitHub issue with a label: `frontend`, `backend`,
  `data`, `docs` or `good first issue`. Comment on the issue before you start.
- **Branches.** `feat/<short-name>`, `fix/<short-name>`, `docs/<short-name>` from `main`.
- **Pull requests.** Small, one feature each. Link the issue (`Closes #12`), add a screenshot
  for UI changes, and keep CI green. One teammate review before merge.
- **Commits.** [Conventional Commits](https://www.conventionalcommits.org/):
  `feat: add class search results`, `fix: correct room label`, `docs: update setup steps`.
- **Never push to `main` directly.**

## Ownership

- **Accounts, profiles, admin approval, class catalogue, meeting slots, memberships, news,
  i18n, database and deployment** — this module.
- **Visual design** — created by the frontend teammate and merged; changes to the visual
  system should go through them.
- **Search** — the client-side prefix-first ranking and filters are in place. The search
  teammate still owns server-side relevance ranking and the enrolment tables.

## Roadmap

- [x] Accounts: registration, login, session cookies
- [x] Admin applications with main-admin approval
- [x] Student and admin directories for staff
- [x] Direct admin grants by the main admin
- [x] Class catalogue, weekly meeting slots and campus news (JSON API)
- [x] Club roles: visitor self-join, staff-promoted members, members-only slots and news
- [x] Frontend: landing page, auth, catalogue, class detail, admin panel, dark mode
- [x] RU/EN/ZH interface with cookie persistence
- [x] Ranked catalogue search with category, weekday and status filters
- [x] Docker deployment on Render + Neon Postgres, live demo
- [ ] Server-side relevance ranking and enrolment tables (search teammate)
- [ ] Personal schedule view (`my memberships` endpoint + `/my-classes`)
- [ ] CSV export of class rosters
- [x] Demo seed file with generated clubs and weekly slots
