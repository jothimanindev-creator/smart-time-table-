# Smart Classroom & Timetable Scheduler

## Run Backend

**Option A — Double-click (Windows)**  
Open `run_server.bat` in the project folder (`smart-classroom-scheduler`).

**Option B — Terminal (recommended)**  
Open terminal in folder `smart-classroom-scheduler` (parent of `backend`), then:

```bash
python backend/server.py
```

If `python` is not found, try:

```bash
py backend/server.py
```

Backend URL: `http://127.0.0.1:5000`

### If server does not start

- **Wrong folder:** Run from `smart-classroom-scheduler` (where `backend` folder is visible).
- **Port already in use:** Close other terminals or use another port:
  ```powershell
  $env:SCHEDULER_PORT=5001
  python backend/server.py
  ```
  If you change port, update `script.js` → `API_BASE`.

On first run, SQLite is created: `backend/scheduler.db`

## Run Frontend

Open `index.html` in a browser (double-click or Live Server).

## Website flow (pages)

### Home (`index.html`)
Three separate entry points:
- **Admin login** → `admin-login.html`
- **Faculty login** → `faculty-login.html`
- **Student login** → `student-login.html`

### Admin (after `admin-login.html`)
1. **`admin-step1.html`** — Create faculty & student accounts (wizard), then **Next: Timetable data**
2. **`admin-step2.html`** — Enter classrooms, batches, subjects, faculties, limits → **Next** saves data and opens step 3
3. **`admin-step3.html`** — Review summary → **Generate options** → preview → **Approve** (faculty/students see approved timetable) → faculty requests list

First-time admin: use **First time setup** on `admin-login.html`.  
Forgot admin: **recovery** on same page (key `SMART-RESET-2026`).

### Faculty (`faculty-login.html` → `faculty.html`)
- Timetable (approved, or draft if not approved yet)
- **Request changes** form (username can auto-fill from login)

### Student (`student-login.html` → `student.html`)
- Timetable view only + logout

### Legacy
- `dashboard.html` redirects to `admin-step1.html`
- `login.html` links to the three login pages

## Backend API

- `GET /api/health`
- `POST /api/auth/login`
- `GET /api/auth/status`
- `POST /api/auth/setup-admin`
- `POST /api/auth/recreate-admin`
- `POST /api/auth/create-user`
- `POST /api/timetable/generate`
- `GET /api/timetable/options`
- `POST /api/timetable/approve`
- `GET /api/timetable/approved`
- `POST /api/requests` / `GET /api/requests` / `POST /api/requests/review`

## Database

SQLite stores users, timetable options, approved id, and faculty requests.
