"""Plan Together, a small group availability poll."""
from datetime import datetime, timezone as utc_timezone
from pathlib import Path
import os
import secrets
import sqlite3
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, available_timezones

from flask import Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for

ZONES = sorted(zone for zone in available_timezones()
               if "/" in zone and not zone.startswith(("posix/", "right/")))
ZONES.insert(0, "UTC")
LEGACY_ZONES = {"Tokyo": "Asia/Tokyo", "Tokyo time": "Asia/Tokyo"}
CHOICES = {"yes": "Works", "maybe": "Can make it", "no": "Can’t"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
    budget TEXT NOT NULL, timezone TEXT NOT NULL, confirmed INTEGER
);
CREATE TABLE IF NOT EXISTS options (
    plan_id TEXT NOT NULL REFERENCES plans(id), position INTEGER NOT NULL,
    starts_at TEXT NOT NULL, PRIMARY KEY (plan_id, position)
);
CREATE TABLE IF NOT EXISTS ballots (
    plan_id TEXT NOT NULL REFERENCES plans(id), voter TEXT NOT NULL,
    name TEXT NOT NULL, first_vote TEXT NOT NULL, second_vote TEXT NOT NULL,
    third_vote TEXT NOT NULL, PRIMARY KEY (plan_id, voter)
);
CREATE TABLE IF NOT EXISTS venues (
    plan_id TEXT PRIMARY KEY REFERENCES plans(id), name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outings (
    plan_id TEXT PRIMARY KEY REFERENCES plans(id)
);
CREATE TABLE IF NOT EXISTS outing_notes (
    plan_id TEXT PRIMARY KEY REFERENCES outings(plan_id), notes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attendance (
    plan_id TEXT NOT NULL, voter TEXT NOT NULL, present INTEGER NOT NULL,
    PRIMARY KEY (plan_id, voter),
    FOREIGN KEY (plan_id, voter) REFERENCES ballots(plan_id, voter)
);
"""


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("PLAN_DATABASE", str(Path(app.instance_path) / "plans.sqlite3")),
        SESSION_COOKIE_SECURE=os.environ.get("PLAN_HTTPS") == "1",
        SECRET_KEY=os.environ.get("PLAN_SECRET"),
        MAX_CONTENT_LENGTH=16_384,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.config.update(config or {})
    if not app.config["SECRET_KEY"]:
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)
        path = Path(app.instance_path) / "session.key"
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
                handle.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        app.config["SECRET_KEY"] = path.read_text(encoding="ascii")
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    @app.teardown_appcontext
    def close_db(_error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def browser_session():
        if "visitor" not in session:
            session["visitor"] = secrets.token_urlsafe(24)
            session["csrf"] = secrets.token_urlsafe(24)
        if request.method == "POST" and not secrets.compare_digest(
            request.form.get("csrf", "").encode(), session["csrf"].encode()
        ):
            abort(400)

    @app.context_processor
    def timezone_options():
        return {"zones": ZONES}

    @app.get("/")
    def home():
        polls = organizer_polls(db(), session["visitor"])
        response = app.make_response(render_template(
            "home.html", form={}, editing=False, polls=polls,
            show_create=not polls or request.args.get("new") == "1",
        ))
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/plans")
    def create_plan():
        try:
            title, budget, zone, venue, times = plan_fields(request.form)
        except ValueError as error:
            flash(str(error))
            return render_template("home.html", form=request.form, editing=False, show_create=True), 400
        plan_id = secrets.token_urlsafe(16)
        with db() as connection:
            connection.execute("INSERT INTO plans VALUES (?, ?, ?, ?, ?, NULL)",
                               (plan_id, session["visitor"], title, budget, zone))
            connection.executemany("INSERT INTO options VALUES (?, ?, ?)",
                                   [(plan_id, i, time) for i, time in enumerate(times)])
            save_venue(connection, plan_id, venue)
        return redirect(url_for("plan", plan_id=plan_id), code=303)

    @app.route("/p/<plan_id>/edit", methods=["GET", "POST"])
    def edit_plan(plan_id):
        with db() as connection:
            connection.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
            info = get_plan(plan_id)
            if info["owner"] != session["visitor"]:
                abort(403)
            if info["confirmed"] is not None:
                abort(409, "This plan has already been confirmed.")
            options = get_options(connection, plan_id)
            old_zone = LEGACY_ZONES.get(info["timezone"], info["timezone"])
            if request.method == "GET":
                form = dict(info)
                form["timezone"] = old_zone
                venue = connection.execute("SELECT name FROM venues WHERE plan_id = ?", (plan_id,)).fetchone()
                form["venue"] = venue["name"] if venue else ""
                form.update({f"time_{row['position']}": row["starts_at"][:16] for row in options})
            else:
                try:
                    title, budget, zone, venue, times = plan_fields(request.form)
                except ValueError as error:
                    flash(str(error))
                    return render_template("home.html", form=request.form, editing=True, plan_id=plan_id), 400
                connection.execute("UPDATE plans SET title=?, budget=?, timezone=? WHERE id=?",
                                   (title, budget, zone, plan_id))
                if zone != old_zone or times != [row["starts_at"] for row in options]:
                    connection.execute("DELETE FROM ballots WHERE plan_id = ?", (plan_id,))
                    connection.executemany("UPDATE options SET starts_at=? WHERE plan_id=? AND position=?",
                                           [(time, plan_id, i) for i, time in enumerate(times)])
                save_venue(connection, plan_id, venue)
                return redirect(url_for("plan", plan_id=plan_id), code=303)
        return render_template("home.html", form=form, editing=True, plan_id=plan_id)

    @app.get("/p/<plan_id>")
    def plan(plan_id):
        with db() as connection:
            connection.execute("BEGIN")
            info = get_plan(plan_id)
            options = get_options(connection, plan_id)
            ballots = connection.execute("SELECT * FROM ballots WHERE plan_id = ?", (plan_id,)).fetchall()
            venue = connection.execute("SELECT name FROM venues WHERE plan_id = ?", (plan_id,)).fetchone()
            owner = info["owner"] == session["visitor"]
            roster = []
            recorded = False
            notes = None
            if owner and info["confirmed"] is not None:
                recorded = connection.execute("SELECT 1 FROM outings WHERE plan_id = ?", (plan_id,)).fetchone() is not None
                notes = connection.execute("SELECT notes FROM outing_notes WHERE plan_id = ?", (plan_id,)).fetchone()
                roster = connection.execute("""
                    SELECT b.voter, b.name, a.present FROM ballots b
                    LEFT JOIN attendance a ON a.plan_id = b.plan_id AND a.voter = b.voter
                    WHERE b.plan_id = ? ORDER BY b.name COLLATE NOCASE
                """, (plan_id,)).fetchall()
        previous = next((row for row in ballots if row["voter"] == session["visitor"]), None)
        zone = LEGACY_ZONES.get(info["timezone"], info["timezone"])
        upcoming = {row["position"] for row in options if is_future(row["starts_at"], zone)}
        ranked = rank_options(options, ballots)
        best = next((row for row in ranked if row["option"]["position"] in upcoming
                     and row["works"] + row["flexible"]), None)
        response = app.make_response(render_template("plan.html", plan=info, options=options,
                               ranked=ranked, total=len(ballots), best=best, upcoming=upcoming,
                               revision=poll_revision(options, zone), notes=notes,
                               owner=owner, previous=previous, venue=venue, roster=roster, recorded=recorded,
                               labels=CHOICES))
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/p/<plan_id>/vote")
    def vote(plan_id):
        name = request.form.get("name", "").strip()
        votes = [request.form.get(f"vote_{i}", "") for i in range(3)]
        if not 1 <= len(name) <= 60 or any(vote not in CHOICES for vote in votes):
            abort(400, "Enter a name and choose availability for all three options.")
        with db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            info = get_plan(plan_id)
            if info["confirmed"] is not None:
                abort(409, "This plan has already been confirmed.")
            options = get_options(connection, plan_id)
            zone = LEGACY_ZONES.get(info["timezone"], info["timezone"])
            if request.form.get("revision") != poll_revision(options, zone):
                abort(409, "The organizer updated this poll. Reopen it to vote on the current times.")
            voting_open = [is_future(row["starts_at"], zone) for row in options]
            if not any(voting_open):
                abort(409, "All proposed times have passed.")
            if connection.execute("SELECT 1 FROM ballots WHERE plan_id = ? AND voter = ?",
                                  (plan_id, session["visitor"])).fetchone():
                abort(409, "Your reply was already saved. Reopen the poll to see it.")
            connection.execute("INSERT INTO ballots VALUES (?, ?, ?, ?, ?, ?)",
                               (plan_id, session["visitor"], name,
                                *(vote if open_slot else "" for vote, open_slot in zip(votes, voting_open))))
        return redirect(url_for("plan", plan_id=plan_id), code=303)

    @app.post("/p/<plan_id>/confirm")
    def confirm(plan_id):
        position = request.form.get("position", type=int)
        if position not in (0, 1, 2):
            abort(400)
        with db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            info = get_plan(plan_id)
            if info["owner"] != session["visitor"]:
                abort(403)
            if info["confirmed"] is not None:
                abort(409, "This plan has already been confirmed.")
            option = get_options(connection, plan_id)[position]
            if not is_future(option["starts_at"], LEGACY_ZONES.get(info["timezone"], info["timezone"])):
                abort(409, "This time has passed.")
            connection.execute("UPDATE plans SET confirmed = ? WHERE id = ?", (position, plan_id))
        return redirect(url_for("plan", plan_id=plan_id), code=303)

    @app.post("/p/<plan_id>/attendance")
    def record_attendance(plan_id):
        with db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            info = get_plan(plan_id)
            if info["owner"] != session["visitor"]:
                abort(403)
            if info["confirmed"] is None:
                abort(409)
            voters = connection.execute("SELECT voter FROM ballots WHERE plan_id = ?", (plan_id,))
            records = []
            for row in voters:
                voter = row["voter"]
                status = request.form.get(f"attendance_{voter}", "")
                if status not in ("", "0", "1"):
                    abort(400)
                if status:
                    records.append((plan_id, voter, int(status)))
            connection.execute("INSERT OR IGNORE INTO outings VALUES (?)", (plan_id,))
            notes = request.form.get("notes", "").strip()
            if len(notes) > 2000:
                abort(400, "Keep outing notes to 2,000 characters.")
            if "notes" in request.form:
                connection.execute("""
                    INSERT INTO outing_notes VALUES (?, ?)
                    ON CONFLICT(plan_id) DO UPDATE SET notes=excluded.notes
                """, (plan_id, notes))
            connection.execute("DELETE FROM attendance WHERE plan_id = ?", (plan_id,))
            connection.executemany("INSERT INTO attendance VALUES (?, ?, ?)", records)
        return redirect(url_for("dashboard"), code=303)

    @app.get("/dashboard")
    def dashboard():
        owner = session["visitor"]
        with db() as connection:
            connection.execute("BEGIN")
            open_polls = [poll for poll in organizer_polls(connection, owner)
                          if poll["starts_at"] is None]
            outings = connection.execute("""
                SELECT p.id, p.title, p.timezone, v.name AS venue, o.starts_at,
                    h.plan_id IS NOT NULL AS recorded, n.notes,
                    (SELECT COUNT(*) FROM attendance a
                     WHERE a.plan_id = p.id AND a.present = 1) AS attended
                FROM plans p
                JOIN options o ON o.plan_id = p.id AND o.position = p.confirmed
                LEFT JOIN venues v ON v.plan_id = p.id
                LEFT JOIN outings h ON h.plan_id = p.id
                LEFT JOIN outing_notes n ON n.plan_id = p.id
                WHERE p.owner = ? ORDER BY o.starts_at DESC, p.id
            """, (owner,)).fetchall()
            history = connection.execute("""
                SELECT a.voter, b.name, a.present FROM attendance a
                JOIN plans p ON p.id = a.plan_id
                JOIN ballots b ON b.plan_id = a.plan_id AND b.voter = a.voter
                JOIN options o ON o.plan_id = p.id AND o.position = p.confirmed
                WHERE p.owner = ? ORDER BY o.starts_at DESC, p.id
            """, (owner,)).fetchall()
        friends = {}
        for row in history:
            stats = friends.setdefault(row["voter"], {"name": row["name"], "attended": 0, "total": 0})
            stats["attended"] += row["present"]
            stats["total"] += 1
        places = {}
        for outing in outings:
            if outing["recorded"] and outing["venue"]:
                name = outing["venue"]
                place = places.setdefault(" ".join(name.casefold().split()), {"name": name, "visits": 0})
                place["visits"] += 1
        response = app.make_response(render_template(
            "dashboard.html", outings=outings, open_polls=open_polls,
            friends=sorted(friends.values(), key=lambda row: row["name"].casefold()),
            places=sorted(places.values(), key=lambda row: (-row["visits"], row["name"].casefold())),
        ))
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.template_filter("maps_url")
    def maps_url(venue):
        return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": venue})

    @app.template_filter("when")
    def format_time(value):
        return datetime.fromisoformat(value).strftime("%a, %d %b %Y · %H:%M")

    with app.app_context():
        db().executescript(SCHEMA)
    return app



def db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def get_plan(plan_id):
    row = db().execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def rank_options(options, ballots):
    """Prefer more attendees, then firmer availability, then earlier dates."""
    ranked = []
    for option, column in zip(options, ("first_vote", "second_vote", "third_vote")):
        votes = [row[column] for row in ballots]
        ranked.append({
            "option": option,
            "works": votes.count("yes"),
            "flexible": votes.count("maybe"),
            "cannot": votes.count("no"),
        })
    return sorted(ranked, key=lambda row: (
        -(row["works"] + row["flexible"]), -row["works"], row["option"]["starts_at"],
    ))


def get_options(connection, plan_id):
    return connection.execute(
        "SELECT * FROM options WHERE plan_id = ? ORDER BY position", (plan_id,)
    ).fetchall()


def poll_revision(options, zone):
    return "|".join([zone, *(row["starts_at"] for row in options)])


def is_future(value, zone):
    if zone not in ZONES:
        # Legacy polls can have an arbitrary display label with no known offset.
        return True
    local = datetime.fromisoformat(value)
    tz = ZoneInfo(zone)
    instant = local.replace(tzinfo=tz).astimezone(utc_timezone.utc)
    return (instant.astimezone(tz).replace(tzinfo=None) == local
            and instant > datetime.now(utc_timezone.utc))


def plan_fields(form):
    title = form.get("title", "").strip()
    budget = form.get("budget", "").strip()
    zone = form.get("timezone", "")
    venue = form.get("venue", "").strip()
    if not 1 <= len(title) <= 100 or zone not in ZONES or len(budget) > 80 or len(venue) > 160:
        raise ValueError("Enter a plan name and choose a timezone. Keep the budget and venue within their limits.")
    try:
        times = [datetime.strptime(form.get(f"time_{i}", ""), "%Y-%m-%dT%H:%M").isoformat()
                 for i in range(3)]
    except ValueError as error:
        raise ValueError("Enter three dates and times.") from error
    if len(set(times)) != 3:
        raise ValueError("Choose three different dates and times.")
    if not all(is_future(time, zone) for time in times):
        raise ValueError("Choose three future times that exist in the selected timezone.")
    return title, budget, zone, venue, times


def save_venue(connection, plan_id, venue):
    if venue:
        connection.execute("""
            INSERT INTO venues VALUES (?, ?) ON CONFLICT(plan_id) DO UPDATE SET name=excluded.name
        """, (plan_id, venue))
    else:
        connection.execute("DELETE FROM venues WHERE plan_id = ?", (plan_id,))


def organizer_polls(connection, owner):
    return connection.execute("""
        SELECT p.id, p.title, p.timezone, o.starts_at,
               (SELECT COUNT(*) FROM ballots b WHERE b.plan_id = p.id) AS replies
        FROM plans p
        LEFT JOIN options o ON o.plan_id = p.id AND o.position = p.confirmed
        WHERE p.owner = ?
        ORDER BY p.rowid DESC
    """, (owner,)).fetchall()
