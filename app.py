"""Plan Together, a small group availability poll."""
from datetime import datetime
from pathlib import Path
import os
import secrets
import sqlite3
from urllib.parse import urlencode

from flask import Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for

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

    @app.get("/")
    def home():
        return render_template("home.html")

    @app.post("/plans")
    def create_plan():
        title = request.form.get("title", "").strip()
        budget = request.form.get("budget", "").strip()
        timezone = request.form.get("timezone", "").strip()
        venue = request.form.get("venue", "").strip()
        values = [request.form.get(f"time_{i}", "") for i in range(3)]
        try:
            times = [datetime.strptime(value, "%Y-%m-%dT%H:%M").isoformat() for value in values]
            if not 1 <= len(title) <= 100 or not 1 <= len(timezone) <= 60 or len(budget) > 80 or len(venue) > 160:
                raise ValueError
            if len(set(times)) != 3:
                raise ValueError
        except ValueError:
            flash("Enter a plan name, a timezone, and three different dates and times.")
            return render_template("home.html"), 400
        plan_id = secrets.token_urlsafe(16)
        with db() as connection:
            connection.execute("INSERT INTO plans VALUES (?, ?, ?, ?, ?, NULL)",
                               (plan_id, session["visitor"], title, budget, timezone))
            connection.executemany("INSERT INTO options VALUES (?, ?, ?)",
                                   [(plan_id, i, time) for i, time in enumerate(times)])
            if venue:
                connection.execute("INSERT INTO venues VALUES (?, ?)", (plan_id, venue))
        return redirect(url_for("plan", plan_id=plan_id), code=303)

    @app.get("/p/<plan_id>")
    def plan(plan_id):
        with db() as connection:
            connection.execute("BEGIN")
            info = get_plan(plan_id)
            options = connection.execute("SELECT * FROM options WHERE plan_id = ? ORDER BY position",
                                         (plan_id,)).fetchall()
            ballots = connection.execute("SELECT * FROM ballots WHERE plan_id = ?", (plan_id,)).fetchall()
            venue = connection.execute("SELECT name FROM venues WHERE plan_id = ?", (plan_id,)).fetchone()
            owner = info["owner"] == session["visitor"]
            roster = []
            recorded = False
            if owner and info["confirmed"] is not None:
                recorded = connection.execute("SELECT 1 FROM outings WHERE plan_id = ?", (plan_id,)).fetchone() is not None
                roster = connection.execute("""
                    SELECT b.voter, b.name, a.present FROM ballots b
                    LEFT JOIN attendance a ON a.plan_id = b.plan_id AND a.voter = b.voter
                    WHERE b.plan_id = ? ORDER BY b.name COLLATE NOCASE
                """, (plan_id,)).fetchall()
        previous = next((row for row in ballots if row["voter"] == session["visitor"]), None)
        response = app.make_response(render_template("plan.html", plan=info, options=options,
                               ranked=rank_options(options, ballots), total=len(ballots),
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
            if get_plan(plan_id)["confirmed"] is not None:
                abort(409, "This plan has already been confirmed.")
            connection.execute(
                """INSERT INTO ballots VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(plan_id, voter) DO UPDATE SET name=excluded.name,
                first_vote=excluded.first_vote, second_vote=excluded.second_vote,
                third_vote=excluded.third_vote""",
                (plan_id, session["visitor"], name, *votes),
            )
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
            connection.execute("DELETE FROM attendance WHERE plan_id = ?", (plan_id,))
            connection.executemany("INSERT INTO attendance VALUES (?, ?, ?)", records)
        return redirect(url_for("dashboard"), code=303)

    @app.get("/dashboard")
    def dashboard():
        owner = session["visitor"]
        with db() as connection:
            connection.execute("BEGIN")
            outings = connection.execute("""
                SELECT p.id, p.title, p.timezone, v.name AS venue, o.starts_at,
                    h.plan_id IS NOT NULL AS recorded,
                    (SELECT COUNT(*) FROM attendance a
                     WHERE a.plan_id = p.id AND a.present = 1) AS attended
                FROM plans p
                JOIN options o ON o.plan_id = p.id AND o.position = p.confirmed
                LEFT JOIN venues v ON v.plan_id = p.id
                LEFT JOIN outings h ON h.plan_id = p.id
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
            "dashboard.html", outings=outings,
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
