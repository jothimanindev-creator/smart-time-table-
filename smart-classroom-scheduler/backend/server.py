import json
import os
import random
import sqlite3
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

HOST = "127.0.0.1"
# Change port if 5000 is busy: set SCHEDULER_PORT=5001 in Environment Variables, or:
#   Windows CMD:  set SCHEDULER_PORT=5001
#   PowerShell:   $env:SCHEDULER_PORT=5001
PORT = int(os.environ.get("SCHEDULER_PORT", "5000"))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "scheduler.db")

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def _parse_hhmm_to_minutes(s):
    parts = str(s or "09:00").strip().split(":")
    try:
        h = int(parts[0])
        m = int(parts[1]) if len(parts) > 1 else 0
    except (ValueError, IndexError):
        h, m = 9, 0
    return max(0, min(23, h)) * 60 + max(0, min(59, m))


def _fmt_hhmm(total_mins):
    total_mins = int(total_mins) % (24 * 60)
    h = total_mins // 60
    m = total_mins % 60
    return f"{h:02d}:{m:02d}"


def build_period_time_labels(periods_per_day, start_time_str, duration_mins):
    duration_mins = max(15, min(120, int(duration_mins or 50)))
    start = _parse_hhmm_to_minutes(start_time_str)
    labels = []
    for i in range(periods_per_day):
        sm = start + i * duration_mins
        em = sm + duration_mins
        labels.append(f"{_fmt_hhmm(sm)}–{_fmt_hhmm(em)}")
    return labels


def make_json_response(handler, status_code, payload):
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status_code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler):
    content_length = int(handler.headers.get("Content-Length", 0))
    raw = handler.rfile.read(content_length) if content_length > 0 else b"{}"
    return json.loads(raw.decode("utf-8"))


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL,
                role TEXT NOT NULL,
                display_name TEXT,
                subjects_json TEXT,
                batch TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS timetable_options (
                id TEXT PRIMARY KEY,
                score INTEGER NOT NULL,
                conflicts_json TEXT NOT NULL,
                grid_json TEXT NOT NULL,
                faculty_load_json TEXT NOT NULL,
                batch_load_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                faculty_name TEXT NOT NULL,
                request_text TEXT NOT NULL,
                status TEXT NOT NULL,
                reviewed_by TEXT,
                review_comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO app_state (key, value) VALUES ('approved_option_id', '')"
        )
        try:
            cols = [
                r[1]
                for r in conn.execute("PRAGMA table_info(timetable_options)").fetchall()
            ]
            if "meta_json" not in cols:
                conn.execute(
                    "ALTER TABLE timetable_options ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'"
                )
        except sqlite3.OperationalError:
            pass
        # Migrate existing DB schema for `users` extra fields.
        try:
            user_cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
            if "display_name" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN display_name TEXT")
            if "subjects_json" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN subjects_json TEXT")
            if "batch" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN batch TEXT")
        except sqlite3.OperationalError:
            pass
        existing_users = conn.execute("SELECT username, role FROM users").fetchall()
        usernames = {row["username"] for row in existing_users}
        if usernames == {"admin", "faculty1", "student1"} and len(existing_users) == 3:
            conn.execute("DELETE FROM users")
        conn.commit()


def db_admin_exists():
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS count FROM users WHERE role = 'admin'"
        ).fetchone()
    return bool(row and row["count"] > 0)


def db_create_user(username, password, role, display_name=None, subjects_json=None, batch=None):
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO users (username, password, role, display_name, subjects_json, batch)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (username, password, role, display_name, subjects_json, batch),
        )
        conn.commit()


def db_get_user(username):
    with get_db_connection() as conn:
        return conn.execute(
            "SELECT username, password, role, display_name, subjects_json, batch FROM users WHERE username = ?",
            (username,),
        ).fetchone()


def db_upsert_admin(username, password):
    with get_db_connection() as conn:
        existing = conn.execute(
            "SELECT username FROM users WHERE role = 'admin'"
        ).fetchall()
        for row in existing:
            conn.execute("DELETE FROM users WHERE username = ?", (row["username"],))
        conn.execute(
            "INSERT INTO users (username, password, role) VALUES (?, ?, 'admin')",
            (username, password),
        )
        conn.commit()


def db_save_options(options):
    created_at = datetime.utcnow().isoformat()
    with get_db_connection() as conn:
        conn.execute("DELETE FROM timetable_options")
        # New options invalidate the previous approval. Reset so UI doesn't show
        # an approved id that no longer exists.
        conn.execute(
            "UPDATE app_state SET value = '' WHERE key = 'approved_option_id'"
        )
        cols = [
            r[1]
            for r in conn.execute("PRAGMA table_info(timetable_options)").fetchall()
        ]
        has_meta = "meta_json" in cols
        for option in options:
            meta_str = json.dumps(option.get("meta", {}))
            if has_meta:
                conn.execute(
                    """
                    INSERT INTO timetable_options
                    (id, score, conflicts_json, grid_json, faculty_load_json, batch_load_json, created_at, meta_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        option["id"],
                        int(option["score"]),
                        json.dumps(option.get("conflicts", [])),
                        json.dumps(option.get("grid", [])),
                        json.dumps(option.get("facultyLoad", {})),
                        json.dumps(option.get("batchLoad", {})),
                        created_at,
                        meta_str,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO timetable_options
                    (id, score, conflicts_json, grid_json, faculty_load_json, batch_load_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        option["id"],
                        int(option["score"]),
                        json.dumps(option.get("conflicts", [])),
                        json.dumps(option.get("grid", [])),
                        json.dumps(option.get("facultyLoad", {})),
                        json.dumps(option.get("batchLoad", {})),
                        created_at,
                    ),
                )
        conn.commit()


def row_to_option(row):
    keys = row.keys()
    meta = {}
    if "meta_json" in keys and row["meta_json"]:
        try:
            meta = json.loads(row["meta_json"])
        except json.JSONDecodeError:
            meta = {}
    return {
        "id": row["id"],
        "score": row["score"],
        "conflicts": json.loads(row["conflicts_json"]),
        "grid": json.loads(row["grid_json"]),
        "facultyLoad": json.loads(row["faculty_load_json"]),
        "batchLoad": json.loads(row["batch_load_json"]),
        "meta": meta,
    }


def _parse_slot_text(slot_text):
    """
    Slot format used by generator:
      "batch | subject | room | faculty"
    """
    if not isinstance(slot_text, str):
        return None
    s = slot_text.strip()
    if not s or s == "-":
        return None
    parts = [p.strip() for p in s.split("|")]
    if len(parts) < 4:
        return None
    return {
        "batch": parts[0],
        "subject": parts[1],
        "room": parts[2],
        "faculty": parts[3],
    }


def _filter_grid(grid, keep_fn):
    if not isinstance(grid, list):
        return []
    filtered = []
    for period_row in grid:
        new_row = []
        if not isinstance(period_row, list):
            filtered.append(new_row)
            continue
        for cell in period_row:
            # Generator may store each day/period cell as:
            #   "-" (empty) OR
            #   [ "batch | subject | room | faculty", ... ] (multiple classrooms)
            if isinstance(cell, list):
                kept = []
                for slot_text in cell:
                    slot = _parse_slot_text(slot_text)
                    if slot and keep_fn(slot):
                        kept.append(slot_text)
                new_row.append(kept if kept else "-")
            else:
                slot = _parse_slot_text(cell)
                if slot and keep_fn(slot):
                    new_row.append(cell)
                else:
                    new_row.append("-")
        filtered.append(new_row)
    return filtered


def db_get_options():
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM timetable_options ORDER BY score DESC, id ASC"
        ).fetchall()
    return [row_to_option(row) for row in rows]


def db_get_option(option_id):
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM timetable_options WHERE id = ?", (option_id,)
        ).fetchone()
    return row_to_option(row) if row else None


def db_get_approved_option_id():
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT value FROM app_state WHERE key = 'approved_option_id'"
        ).fetchone()
    return row["value"] if row and row["value"] else None


def db_set_approved_option_id(option_id):
    with get_db_connection() as conn:
        conn.execute(
            "UPDATE app_state SET value = ? WHERE key = 'approved_option_id'",
            (option_id,),
        )
        conn.commit()


def _recompute_loads_from_grid(grid):
    faculty_load = {}
    batch_load = {}
    if not isinstance(grid, list):
        return faculty_load, batch_load
    for row in grid:
        if not isinstance(row, list):
            continue
        for cell in row:
            if cell == "-" or cell is None:
                continue
            slots = cell if isinstance(cell, list) else [cell]
            for slot_text in slots:
                slot = _parse_slot_text(slot_text)
                if not slot:
                    continue
                faculty = slot["faculty"]
                batch = slot["batch"]
                faculty_load[faculty] = faculty_load.get(faculty, 0) + 1
                batch_load[batch] = batch_load.get(batch, 0) + 1
    return faculty_load, batch_load


def db_update_option_grid(option_id, grid, meta=None):
    faculty_load, batch_load = _recompute_loads_from_grid(grid)
    with get_db_connection() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(timetable_options)").fetchall()]
        if "meta_json" in cols:
            conn.execute(
                """
                UPDATE timetable_options
                SET grid_json = ?, faculty_load_json = ?, batch_load_json = ?, meta_json = ?
                WHERE id = ?
                """,
                (
                    json.dumps(grid),
                    json.dumps(faculty_load),
                    json.dumps(batch_load),
                    json.dumps(meta or {}),
                    option_id,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE timetable_options
                SET grid_json = ?, faculty_load_json = ?, batch_load_json = ?
                WHERE id = ?
                """,
                (
                    json.dumps(grid),
                    json.dumps(faculty_load),
                    json.dumps(batch_load),
                    option_id,
                ),
            )
        conn.commit()


def db_create_request(faculty_name, request_text):
    now = datetime.utcnow().isoformat()
    with get_db_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO requests
            (faculty_name, request_text, status, reviewed_by, review_comment, created_at, updated_at)
            VALUES (?, ?, 'pending', NULL, '', ?, ?)
            """,
            (faculty_name, request_text, now, now),
        )
        request_id = cursor.lastrowid
        conn.commit()
    return db_get_request_by_id(request_id)


def db_get_requests(status_filter=None):
    with get_db_connection() as conn:
        if status_filter:
            rows = conn.execute(
                "SELECT * FROM requests WHERE status = ? ORDER BY id DESC",
                (status_filter,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM requests ORDER BY id DESC").fetchall()
    return [
        {
            "id": row["id"],
            "facultyName": row["faculty_name"],
            "requestText": row["request_text"],
            "status": row["status"],
            "reviewedBy": row["reviewed_by"],
            "reviewComment": row["review_comment"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
        for row in rows
    ]


def db_get_request_by_id(request_id):
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "facultyName": row["faculty_name"],
        "requestText": row["request_text"],
        "status": row["status"],
        "reviewedBy": row["reviewed_by"],
        "reviewComment": row["review_comment"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def db_review_request(request_id, status, reviewed_by, comment):
    now = datetime.utcnow().isoformat()
    with get_db_connection() as conn:
        conn.execute(
            """
            UPDATE requests
            SET status = ?, reviewed_by = ?, review_comment = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, reviewed_by, comment, now, request_id),
        )
        conn.commit()
    return db_get_request_by_id(request_id)


def pick_faculty(subject_name, faculties, index_seed):
    matches = [f["name"] for f in faculties if f["subject"].lower() == subject_name.lower()]
    if matches:
        return matches[index_seed % len(matches)]
    return "TBD"


def get_user_from_payload(payload):
    username = payload.get("username", "")
    password = payload.get("password", "")
    requested_role = payload.get("role", "")
    user = db_get_user(username)
    if not user or user["password"] != password:
        return None, "Invalid credentials"
    if requested_role and requested_role != user["role"]:
        return None, "Role does not match user account"
    return {"username": username, "role": user["role"]}, None


def normalize_status(status):
    safe_status = str(status or "").strip().lower()
    if safe_status in {"pending", "approved", "rejected"}:
        return safe_status
    return None


def generate_one_option(payload, option_index):
    periods_per_day = max(1, min(int(payload.get("periodsPerDay", 6)), 10))
    max_classes_per_day = max(1, min(int(payload.get("maxClassesPerDay", 5)), periods_per_day))
    classrooms = payload.get("classrooms", [])
    batches = payload.get("batches", [])
    subjects = payload.get("subjects", [])
    faculties = payload.get("faculties", [])
    days_list = payload.get("days") if isinstance(payload.get("days"), list) else DAYS
    if not days_list:
        days_list = DAYS

    period_start = payload.get("periodStartTime", "09:00")
    period_duration = int(payload.get("periodDurationMinutes", 50) or 50)
    period_labels = build_period_time_labels(periods_per_day, period_start, period_duration)
    interval_breaks_raw = payload.get("intervalBreaks", [])
    interval_breaks = []
    if isinstance(interval_breaks_raw, list):
        for item in interval_breaks_raw:
            if not isinstance(item, dict):
                continue
            st = str(item.get("startTime", "")).strip()
            et = str(item.get("endTime", "")).strip()
            if st and et:
                interval_breaks.append({"startTime": st, "endTime": et})
    lunch_break_raw = payload.get("lunchBreak", {})
    lunch_break = {"enabled": False, "startTime": "", "endTime": ""}
    if isinstance(lunch_break_raw, dict):
        lunch_break = {
            "enabled": bool(lunch_break_raw.get("enabled", False)),
            "startTime": str(lunch_break_raw.get("startTime", "")).strip(),
            "endTime": str(lunch_break_raw.get("endTime", "")).strip(),
        }

    meta = {
        "days": list(days_list),
        "periodLabels": period_labels,
        "periodStartTime": str(period_start),
        "periodDurationMinutes": period_duration,
        "intervalBreaks": interval_breaks,
        "lunchBreak": lunch_break,
    }

    if not classrooms or not batches or not subjects:
        return {
            "id": f"opt-{option_index}",
            "score": 0,
            "conflicts": ["Missing required input"],
            "grid": [],
            "meta": meta,
        }

    days_count = len(days_list)
    rooms_count = len(classrooms)
    timeslots_count = periods_per_day * days_count  # timeslot_idx => period_idx = idx//days_count, day_idx = idx%days_count

    # Build requested sessions (each session needs one batch+subject entry).
    sessions = []
    for batch_name in batches:
        for subject in subjects:
            subject_name = (subject.get("name") or "").strip()
            periods_per_week = int(subject.get("periodsPerWeek", 0) or 0)
            if not subject_name or periods_per_week <= 0:
                continue
            for _ in range(periods_per_week):
                sessions.append({"batch": batch_name, "subject": subject_name})

    requested_sessions = len(sessions)
    if requested_sessions == 0:
        grid = [[ "-" for _ in range(days_count)] for _ in range(periods_per_day)]
        return {
            "id": f"opt-{option_index + 1}",
            "score": 0,
            "conflicts": [],
            "grid": grid,
            "facultyLoad": {},
            "batchLoad": {b: 0 for b in batches},
            "meta": {**meta, "requestedSessions": 0, "scheduledSessions": 0, "unscheduledSessions": 0},
        }

    batch_to_idx = {b: i for i, b in enumerate(batches)}
    batch_idx_per_session = [batch_to_idx[s["batch"]] for s in sessions]
    subject_name_per_session = [s["subject"] for s in sessions]

    # Deterministic faculty assignment per session (so constraints are consistent).
    faculty_name_per_session = [pick_faculty(s["subject"], faculties, i) for i, s in enumerate(sessions)]

    random.seed(12345 + option_index * 999 + requested_sessions)

    # GA parameters scale based on problem size.
    if requested_sessions <= 300:
        pop_size, generations, mutation_rate = 40, 60, 0.02
    elif requested_sessions <= 1000:
        pop_size, generations, mutation_rate = 25, 40, 0.03
    else:
        pop_size, generations, mutation_rate = 15, 25, 0.04

    total_genes = requested_sessions

    def _new_random_gene():
        timeslot_idx = random.randint(0, timeslots_count - 1)
        room_idx = random.randint(0, rooms_count - 1)
        return timeslot_idx * rooms_count + room_idx

    def _repair_and_count(genes):
        """
        Repair pass to enforce hard constraints:
          - same batch can't be in 2 rooms at same timeslot
          - same faculty can't teach 2 classes at same timeslot
          - same room can't host 2 classes at same timeslot
          - per-batch max classes/day
        Returns (repaired_genes, placed_count).
        """
        repaired = list(genes)

        used_room = [False] * (timeslots_count * rooms_count)
        batch_in_timeslot = [set() for _ in range(timeslots_count)]
        faculty_in_timeslot = [set() for _ in range(timeslots_count)]
        batch_day_count = [[0] * days_count for _ in range(len(batches))]

        placed_count = 0
        for i in range(total_genes):
            g = repaired[i]
            if g is None or g == -1:
                repaired[i] = -1
                continue

            if not isinstance(g, int) or g < 0:
                repaired[i] = -1
                continue

            timeslot_idx = g // rooms_count
            room_idx = g % rooms_count
            if timeslot_idx < 0 or timeslot_idx >= timeslots_count:
                repaired[i] = -1
                continue

            batch_idx = batch_idx_per_session[i]
            faculty_name = faculty_name_per_session[i]
            day_idx = timeslot_idx % days_count

            # Max classes/day constraint per batch
            if batch_day_count[batch_idx][day_idx] >= max_classes_per_day:
                repaired[i] = -1
                continue

            room_key = timeslot_idx * rooms_count + room_idx
            if used_room[room_key]:
                repaired[i] = -1
                continue

            if batch_idx in batch_in_timeslot[timeslot_idx]:
                repaired[i] = -1
                continue

            if faculty_name in faculty_in_timeslot[timeslot_idx]:
                repaired[i] = -1
                continue

            # Accept assignment
            used_room[room_key] = True
            batch_in_timeslot[timeslot_idx].add(batch_idx)
            faculty_in_timeslot[timeslot_idx].add(faculty_name)
            batch_day_count[batch_idx][day_idx] += 1
            placed_count += 1

        return repaired, placed_count

    def _init_individual():
        # Start from a feasible greedy assignment, but gene values are still random-ish.
        genes = [-1] * total_genes

        used_room = [False] * (timeslots_count * rooms_count)
        batch_in_timeslot = [set() for _ in range(timeslots_count)]
        faculty_in_timeslot = [set() for _ in range(timeslots_count)]
        batch_day_count = [[0] * days_count for _ in range(len(batches))]

        order = list(range(total_genes))
        random.shuffle(order)

        for i in order:
            batch_idx = batch_idx_per_session[i]
            faculty_name = faculty_name_per_session[i]

            placed = False
            for _ in range(120):
                timeslot_idx = random.randint(0, timeslots_count - 1)
                room_idx = random.randint(0, rooms_count - 1)
                day_idx = timeslot_idx % days_count

                if batch_day_count[batch_idx][day_idx] >= max_classes_per_day:
                    continue

                room_key = timeslot_idx * rooms_count + room_idx
                if used_room[room_key]:
                    continue

                if batch_idx in batch_in_timeslot[timeslot_idx]:
                    continue

                if faculty_name in faculty_in_timeslot[timeslot_idx]:
                    continue

                # Assign
                used_room[room_key] = True
                batch_in_timeslot[timeslot_idx].add(batch_idx)
                faculty_in_timeslot[timeslot_idx].add(faculty_name)
                batch_day_count[batch_idx][day_idx] += 1
                genes[i] = timeslot_idx * rooms_count + room_idx
                placed = True
                break

            if not placed:
                genes[i] = -1

        return genes

    def _tournament_select(pop, scores, k=3):
        best_idx = None
        for _ in range(k):
            idx = random.randint(0, len(pop) - 1)
            if best_idx is None or scores[idx] > scores[best_idx]:
                best_idx = idx
        return pop[best_idx]

    def _crossover_uniform(p1, p2):
        child = [-1] * total_genes
        for i in range(total_genes):
            child[i] = p1[i] if random.random() < 0.5 else p2[i]
        return child

    def _mutate(genes):
        mutated = list(genes)
        for i in range(total_genes):
            if random.random() < mutation_rate:
                # 15% chance to unassign, else reassign randomly.
                if random.random() < 0.15:
                    mutated[i] = -1
                else:
                    mutated[i] = _new_random_gene()
        return mutated

    # Initialize population and compute fitness.
    population = [_init_individual() for _ in range(pop_size)]
    fitness = []
    repaired_cache = []

    for ind in population:
        repaired, placed_count = _repair_and_count(ind)
        score = int(round(100 * placed_count / max(1, requested_sessions)))
        fitness.append(score)
        repaired_cache.append(repaired)

    best_idx = max(range(len(fitness)), key=lambda i: fitness[i])
    best_ind = repaired_cache[best_idx]
    best_placed = fitness[best_idx]

    # Run GA generations.
    for _ in range(generations):
        # Sort by fitness desc; keep mapping to repaired individuals.
        ranked = sorted(range(pop_size), key=lambda i: fitness[i], reverse=True)
        elites = [repaired_cache[i] for i in ranked[: max(2, pop_size // 5)]]

        new_population = []
        new_repaired = []
        new_fitness = []

        # Re-add elites.
        for e in elites:
            r, placed_count = _repair_and_count(e)
            new_population.append(e)
            new_repaired.append(r)
            new_fitness.append(int(round(100 * placed_count / max(1, requested_sessions))))

        # Breed rest.
        while len(new_population) < pop_size:
            p1 = _tournament_select(repaired_cache, fitness)
            p2 = _tournament_select(repaired_cache, fitness)
            child = _crossover_uniform(p1, p2)
            child = _mutate(child)
            r, placed_count = _repair_and_count(child)
            new_population.append(child)
            new_repaired.append(r)
            new_fitness.append(int(round(100 * placed_count / max(1, requested_sessions))))

        population = new_population
        repaired_cache = new_repaired
        fitness = new_fitness

        idx = max(range(len(fitness)), key=lambda i: fitness[i])
        if fitness[idx] >= 100:
            best_ind = repaired_cache[idx]
            break
        best_ind = repaired_cache[idx]

    best_repaired, best_placed_count = _repair_and_count(best_ind)
    scheduled_sessions = best_placed_count
    unscheduled_sessions = requested_sessions - scheduled_sessions

    # Decode best schedule into grid.
    grid = [[[] for _ in range(days_count)] for _ in range(periods_per_day)]
    faculty_load = {}
    batch_load = {b: 0 for b in batches}

    for i, g in enumerate(best_repaired):
        if g is None or g == -1:
            continue
        timeslot_idx = g // rooms_count
        room_idx = g % rooms_count
        period_idx = timeslot_idx // days_count
        day_idx = timeslot_idx % days_count

        batch_name = sessions[i]["batch"]
        subject_name = subject_name_per_session[i]
        faculty_name = faculty_name_per_session[i]
        room = classrooms[room_idx]

        slot_text = f"{batch_name} | {subject_name} | {room} | {faculty_name}"
        grid[period_idx][day_idx].append(slot_text)
        faculty_load[faculty_name] = faculty_load.get(faculty_name, 0) + 1
        batch_load[batch_name] = batch_load.get(batch_name, 0) + 1

    for p in range(periods_per_day):
        for d in range(days_count):
            if not grid[p][d]:
                grid[p][d] = "-"

    score = int(round(100 * scheduled_sessions / max(1, requested_sessions)))
    meta.update(
        {
            "globalCapacity": timeslots_count * rooms_count,
            "requestedSessions": requested_sessions,
            "scheduledSessions": scheduled_sessions,
            "unscheduledSessions": unscheduled_sessions,
            "ga": {"popSize": pop_size, "generations": generations, "mutationRate": mutation_rate},
        }
    )

    option_id = f"opt-{option_index + 1}"
    return {
        "id": option_id,
        "score": score,
        "conflicts": [],
        "grid": grid,
        "facultyLoad": faculty_load,
        "batchLoad": batch_load,
        "meta": meta,
    }


def generate_options(payload):
    options = [generate_one_option(payload, i) for i in range(3)]
    options.sort(key=lambda item: item["score"], reverse=True)
    db_save_options(options)
    return options


class SchedulerHandler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        make_json_response(self, 200, {"ok": True})

    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if route == "/api/health":
            make_json_response(self, 200, {"status": "ok", "service": "scheduler-backend"})
            return

        if route == "/api/auth/status":
            make_json_response(self, 200, {"adminConfigured": db_admin_exists()})
            return

        if route == "/api/timetable/options":
            options = db_get_options()
            approved_option_id = db_get_approved_option_id()
            make_json_response(self, 200, {"options": options, "approvedOptionId": approved_option_id})
            return

        if route == "/api/timetable/approved":
            approved_option_id = db_get_approved_option_id()
            if not approved_option_id:
                make_json_response(self, 404, {"message": "No approved timetable available yet."})
                return
            approved = db_get_option(approved_option_id)
            if not approved:
                make_json_response(self, 404, {"message": "Approved timetable not found. Generate and approve again."})
                return
            make_json_response(self, 200, {"approved": approved})
            return

        if route == "/api/timetable/approved-for-student":
            username = query.get("username", [""])[0].strip()
            if not username:
                make_json_response(self, 400, {"message": "username is required"})
                return
            user = db_get_user(username)
            if not user or user["role"] != "student":
                make_json_response(self, 403, {"message": "Student account required"})
                return
            student_batch = (user["batch"] or "").strip()
            if not student_batch:
                make_json_response(self, 400, {"message": "Student batch not found for this user"})
                return
            approved_option_id = db_get_approved_option_id()
            if not approved_option_id:
                make_json_response(self, 404, {"message": "No approved timetable available yet."})
                return
            approved = db_get_option(approved_option_id)
            if not approved:
                make_json_response(self, 404, {"message": "Approved timetable not found. Generate and approve again."})
                return
            filtered_grid = _filter_grid(
                approved.get("grid", []),
                lambda slot: (slot.get("batch") or "").strip().lower() == student_batch.lower(),
            )
            make_json_response(
                self,
                200,
                {"approved": {"id": approved["id"], "score": approved["score"], "conflicts": approved["conflicts"], "grid": filtered_grid, "facultyLoad": approved.get("facultyLoad", {}), "batchLoad": approved.get("batchLoad", {}), "meta": approved.get("meta")}},
            )
            return

        if route == "/api/timetable/approved-for-faculty":
            username = query.get("username", [""])[0].strip()
            if not username:
                make_json_response(self, 400, {"message": "username is required"})
                return
            user = db_get_user(username)
            if not user or user["role"] != "faculty":
                make_json_response(self, 403, {"message": "Faculty account required"})
                return
            subjects_raw = user["subjects_json"]
            subjects_list = []
            if subjects_raw:
                try:
                    subjects_list = json.loads(subjects_raw) or []
                except json.JSONDecodeError:
                    subjects_list = []
            subjects_set = {str(s).strip().lower() for s in subjects_list if str(s).strip()}
            approved_option_id = db_get_approved_option_id()
            if not approved_option_id:
                make_json_response(self, 404, {"message": "No approved timetable available yet."})
                return
            approved = db_get_option(approved_option_id)
            if not approved:
                make_json_response(self, 404, {"message": "Approved timetable not found. Generate and approve again."})
                return
            filtered_grid = _filter_grid(
                approved.get("grid", []),
                lambda slot: (slot.get("subject") or "").strip().lower() in subjects_set if subjects_set else False,
            )
            make_json_response(
                self,
                200,
                {"approved": {"id": approved["id"], "score": approved["score"], "conflicts": approved["conflicts"], "grid": filtered_grid, "facultyLoad": approved.get("facultyLoad", {}), "batchLoad": approved.get("batchLoad", {}), "meta": approved.get("meta")}},
            )
            return

        if route == "/api/requests":
            status_filter = normalize_status(query.get("status", [""])[0])
            requests = db_get_requests(status_filter=status_filter)
            make_json_response(self, 200, {"requests": requests, "total": len(requests)})
            return

        make_json_response(self, 404, {"message": "Route not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"
        payload = read_json(self)

        if route == "/api/auth/login":
            user, error = get_user_from_payload(payload)
            if user:
                make_json_response(
                    self,
                    200,
                    {
                        "token": f"{user['username']}-{user['role']}-token",
                        "role": user["role"],
                        "username": user["username"],
                    },
                )
                return
            make_json_response(self, 401, {"message": error})
            return

        if route == "/api/auth/setup-admin":
            if db_admin_exists():
                make_json_response(self, 409, {"message": "Admin already configured. Use admin login."})
                return
            username = payload.get("username", "").strip()
            password = payload.get("password", "").strip()
            if len(username) < 3 or len(password) < 6:
                make_json_response(self, 400, {"message": "Username min 3 chars, password min 6 chars."})
                return
            try:
                db_create_user(username, password, "admin")
            except sqlite3.IntegrityError:
                make_json_response(self, 409, {"message": "Username already exists"})
                return
            make_json_response(self, 200, {"message": "Admin account created successfully."})
            return

        if route == "/api/auth/create-user":
            admin_username = payload.get("adminUsername", "").strip()
            admin_passkey = payload.get("adminPasskey", "").strip()
            new_username = payload.get("newUsername", "").strip()
            new_password = payload.get("newPassword", "").strip()
            new_role = payload.get("newRole", "").strip().lower()
            new_display_name = payload.get("newDisplayName")
            batch = payload.get("batch")
            subjects_raw = payload.get("subjects")
            admin_user = db_get_user(admin_username)
            if not admin_user or admin_user["role"] != "admin" or admin_user["password"] != admin_passkey:
                make_json_response(self, 401, {"message": "Invalid admin credentials"})
                return
            if new_role not in {"faculty", "student"}:
                make_json_response(self, 400, {"message": "newRole must be faculty or student"})
                return
            if len(new_username) < 3 or len(new_password) < 6:
                make_json_response(self, 400, {"message": "Username min 3 chars, password min 6 chars."})
                return
            if new_role == "faculty":
                subjects_list = []
                if isinstance(subjects_raw, list):
                    subjects_list = [str(x).strip() for x in subjects_raw if str(x).strip()]
                else:
                    subjects_list = [s.strip() for s in str(subjects_raw or "").split(",") if s.strip()]

                if not new_display_name or not str(new_display_name).strip():
                    make_json_response(self, 400, {"message": "Faculty name is required"})
                    return
                if not subjects_list:
                    make_json_response(self, 400, {"message": "Faculty subjects are required (comma separated)"})
                    return

                subjects_json = json.dumps(subjects_list, ensure_ascii=False)
                db_payload = dict(
                    display_name=str(new_display_name).strip(),
                    subjects_json=subjects_json,
                    batch=None,
                )
            else:
                batch_str = str(batch or "").strip()
                if not batch_str:
                    make_json_response(self, 400, {"message": "Student batch is required"})
                    return
                # For students, we don't require "student name" input.
                # Store `display_name` as batch to keep a value for UI later if needed.
                db_payload = dict(
                    display_name=batch_str,
                    subjects_json=None,
                    batch=batch_str,
                )
            try:
                db_create_user(
                    new_username,
                    new_password,
                    new_role,
                    display_name=db_payload["display_name"],
                    subjects_json=db_payload["subjects_json"],
                    batch=db_payload["batch"],
                )
            except sqlite3.IntegrityError:
                make_json_response(self, 409, {"message": "Username already exists"})
                return
            make_json_response(self, 200, {"message": f"{new_role.title()} account created."})
            return

        if route == "/api/auth/recreate-admin":
            recovery_key = payload.get("recoveryKey", "").strip()
            username = payload.get("username", "").strip()
            password = payload.get("password", "").strip()
            if recovery_key != "SMART-RESET-2026":
                make_json_response(self, 401, {"message": "Invalid recovery key"})
                return
            if len(username) < 3 or len(password) < 6:
                make_json_response(self, 400, {"message": "Username min 3 chars, password min 6 chars."})
                return
            db_upsert_admin(username, password)
            make_json_response(self, 200, {"message": "Admin account recreated successfully. Please login."})
            return

        if route == "/api/timetable/generate":
            options = generate_options(payload)
            make_json_response(self, 200, {"options": options})
            return

        if route == "/api/timetable/approve":
            option_id = payload.get("optionId")
            option = db_get_option(option_id)
            if not option:
                make_json_response(self, 404, {"message": "Option not found. Generate first."})
                return
            db_set_approved_option_id(option_id)
            make_json_response(self, 200, {"message": f"Timetable {option_id} approved successfully."})
            return

        if route == "/api/requests":
            faculty_name = payload.get("facultyName", "").strip()
            request_text = payload.get("requestText", "").strip()
            if not faculty_name or not request_text:
                make_json_response(self, 400, {"message": "facultyName and requestText are required"})
                return
            request_item = db_create_request(faculty_name, request_text)
            make_json_response(self, 200, {"message": "Request submitted successfully.", "request": request_item})
            return

        if route == "/api/requests/review":
            request_id = int(payload.get("requestId", 0) or 0)
            status = normalize_status(payload.get("status"))
            reviewed_by = payload.get("reviewedBy", "admin").strip() or "admin"
            comment = payload.get("comment", "").strip()
            if request_id <= 0 or status not in {"approved", "rejected"}:
                make_json_response(self, 400, {"message": "Valid requestId and status (approved/rejected) are required"})
                return
            request_item = db_get_request_by_id(request_id)
            if not request_item:
                make_json_response(self, 404, {"message": "Request not found"})
                return
            updated = db_review_request(request_id, status, reviewed_by, comment)
            make_json_response(self, 200, {"message": f"Request #{request_id} marked as {status}.", "request": updated})
            return

        if route == "/api/timetable/edit-approved-slot":
            request_id = int(payload.get("requestId", 0) or 0)
            status = normalize_status(payload.get("status")) or "approved"
            reviewed_by = payload.get("reviewedBy", "admin").strip() or "admin"
            comment = payload.get("comment", "").strip()
            day_index = int(payload.get("dayIndex", -1))
            period_index = int(payload.get("periodIndex", -1))
            slot_index = int(payload.get("slotIndex", 0))
            new_slot_text = str(payload.get("newSlotText", "")).strip()

            if request_id <= 0:
                make_json_response(self, 400, {"message": "Valid requestId is required"})
                return
            if status not in {"approved", "rejected"}:
                make_json_response(self, 400, {"message": "status must be approved or rejected"})
                return
            if period_index < 0 or day_index < 0:
                make_json_response(self, 400, {"message": "Valid dayIndex and periodIndex are required"})
                return
            if not new_slot_text:
                make_json_response(self, 400, {"message": "newSlotText is required"})
                return

            # Validate slot format: "batch | subject | room | faculty"
            parts = [p.strip() for p in new_slot_text.split("|")]
            if len(parts) < 4 or any(not p for p in parts[:4]):
                make_json_response(
                    self,
                    400,
                    {"message": "newSlotText format must be: batch | subject | room | faculty"},
                )
                return

            request_item = db_get_request_by_id(request_id)
            if not request_item:
                make_json_response(self, 404, {"message": "Request not found"})
                return

            approved_option_id = db_get_approved_option_id()
            if not approved_option_id:
                make_json_response(self, 404, {"message": "No approved timetable available yet."})
                return

            approved = db_get_option(approved_option_id)
            if not approved:
                make_json_response(self, 404, {"message": "Approved timetable not found. Generate and approve again."})
                return

            grid = approved.get("grid", [])
            if not isinstance(grid, list) or period_index >= len(grid):
                make_json_response(self, 400, {"message": "periodIndex out of range"})
                return
            row = grid[period_index]
            if not isinstance(row, list) or day_index >= len(row):
                make_json_response(self, 400, {"message": "dayIndex out of range"})
                return

            cell = row[day_index]
            slots = []
            if cell == "-" or cell is None:
                slots = []
            elif isinstance(cell, list):
                slots = [s for s in cell if isinstance(s, str) and s.strip()]
            else:
                slots = [str(cell)]

            if slot_index < 0:
                make_json_response(self, 400, {"message": "slotIndex must be >= 0"})
                return
            if slot_index < len(slots):
                slots[slot_index] = new_slot_text
            else:
                slots.append(new_slot_text)

            row[day_index] = slots if slots else "-"
            meta = approved.get("meta", {}) or {}
            db_update_option_grid(approved_option_id, grid, meta=meta)
            updated_request = db_review_request(request_id, status, reviewed_by, comment)
            updated_option = db_get_option(approved_option_id)

            make_json_response(
                self,
                200,
                {
                    "message": f"Request #{request_id} handled and timetable updated.",
                    "request": updated_request,
                    "approved": updated_option,
                },
            )
            return

        make_json_response(self, 404, {"message": "Route not found"})


if __name__ == "__main__":
    init_db()
    try:
        server = HTTPServer((HOST, PORT), SchedulerHandler)
    except OSError as exc:
        print(
            f"\n[ERROR] Could not start server on http://{HOST}:{PORT}\n"
            f"Reason: {exc}\n\n"
            "Fix:\n"
            "  1) Stop other apps using this port (another python server, VS Code, etc.)\n"
            "  2) Or use another port, e.g. PowerShell:\n"
            f"       $env:SCHEDULER_PORT=5001; python backend/server.py\n"
            "  3) Run from project folder (smart-classroom-scheduler), not from inside backend.\n",
            flush=True,
        )
        raise SystemExit(1) from exc
    print(f"Scheduler backend running at http://{HOST}:{PORT}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.", flush=True)
