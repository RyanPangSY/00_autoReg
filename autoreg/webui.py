"""Local Flask web UI for AutoReg.

Serves login, register, calendar, and profile pages. Availability comes
from the YouCanBook.me API. Register runs the original Selenium booker
with the logged-in user's details.
"""
import logging
import threading
import time
import uuid
import webbrowser
from functools import wraps

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from .booking import AutoRegistor
from .machines import MACHINE_BY_ID
from .prefetch import cache
from .users import UserExistsError

log = logging.getLogger("webui")

app = Flask(__name__)

VALIDATION = {
    "username": lambda v: 3 <= len(v) <= 32 and v.replace("_", "").replace("-", "").isalnum(),
    "password": lambda v: len(v) >= 6,
    "email": lambda v: "@" in v and "." in v,
    "phone": lambda v: v.replace("+", "").replace(" ", "").isdigit()
    and 7 <= len(v.replace("+", "").replace(" ", "")) <= 15,
    "content": lambda v: len(v.strip()) > 0,
    "name": lambda v: len(v.strip()) > 0,
}
VALIDATION_MESSAGES = {
    "username": "Username must be 3-32 characters (letters, digits, _ or -).",
    "password": "Password must be at least 6 characters.",
    "email": "Enter a valid email address.",
    "phone": "Enter a valid phone number (digits, optional + prefix).",
    "content": "Content / job description is required.",
    "name": "Last name and first name are required.",
}


class JobManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}

    def start(self, machine_id, dates, user_info, username, stats_db, debug, all_slots=True):
        with self._lock:
            active = [j for j in self._jobs.values() if j["state"] == "running"]
            if active:
                return None, f"A registration is already running (job {active[0]['id']})"
            job_id = uuid.uuid4().hex[:8]
            job = {
                "id": job_id,
                "state": "running",
                "done": 0,
                "total": len(dates),
                "lines": [],
                "results": [],
            }
            self._jobs[job_id] = job

        def worker():
            registrar = AutoRegistor(debug=debug)
            machine_name = MACHINE_BY_ID[machine_id]["name"]

            def on_progress(detail, results):
                date_iso = detail.get("date_iso") or detail.get("date")
                slots = detail.get("slots") or ([detail.get("slot")] if detail.get("slot") else [])
                if detail.get("ok") and slots:
                    for slot in slots:
                        line = f"{date_iso} {slot} BOOKED".strip()
                        job["lines"].append(line)
                        stats_db.record(
                            username,
                            machine_name,
                            f"{date_iso} {slot}".strip(),
                            "BOOKED",
                        )
                    if detail.get("error"):
                        job["lines"].append(f"{date_iso} FAILED: {detail['error']}")
                else:
                    slot = detail.get("slot") or ""
                    line = f"{date_iso} {slot} FAILED".strip()
                    if detail.get("error"):
                        line += f": {detail['error']}"
                    job["lines"].append(line)
                    stats_db.record(
                        username,
                        machine_name,
                        f"{date_iso} {slot}".strip(),
                        "FAILED",
                    )
                job["results"] = list(results)
                job["done"] = len(results)

            try:
                registrar.register_dates(
                    user_info, machine_id, dates, progress_cb=on_progress, all_slots=all_slots
                )
            except Exception as e:
                log.exception("Registration job failed: %s", e)
                job["lines"].append(f"FAILED: {e}")
            finally:
                job["state"] = "done"

        threading.Thread(target=worker, daemon=True).start()
        return job_id, None

    def status(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return None
        return {
            "state": job["state"],
            "done": job["done"],
            "total": job["total"],
            "lines": job["lines"],
        }


jobs = JobManager()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        username = session.get("username")
        users = app.config["USERS"]
        if not username or not users.user_exists(username):
            session.clear()
            if request.path.startswith("/api/"):
                return jsonify({"error": "not logged in"}), 401
            return redirect(url_for("login_page"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not app.config["USERS"].is_admin(session["username"]):
            return jsonify({"error": "admin only"}), 403
        return view(*args, **kwargs)
    return wrapped


def _booking_fields(form):
    return {
        "last_name": (form.get("Last Name") or form.get("last_name") or "").strip(),
        "first_name": (form.get("First Name") or form.get("first_name") or "").strip(),
        "phone": (form.get("Phone Number") or form.get("phone") or "").strip(),
        "email": (form.get("Email") or form.get("email") or "").strip(),
        "content": (form.get("Content") or form.get("content") or "").strip(),
        "project": (form.get("Project") or form.get("project") or "").strip() or None,
        "member_info": (form.get("Member Information") or form.get("member_info") or "").strip() or None,
    }


def _validate_booking_fields(fields):
    if not VALIDATION["name"](fields["last_name"]) or not VALIDATION["name"](fields["first_name"]):
        return VALIDATION_MESSAGES["name"]
    if not VALIDATION["email"](fields["email"]):
        return VALIDATION_MESSAGES["email"]
    if not VALIDATION["phone"](fields["phone"]):
        return VALIDATION_MESSAGES["phone"]
    if not VALIDATION["content"](fields["content"]):
        return VALIDATION_MESSAGES["content"]
    return None


def _validate_registration(form):
    username = (form.get("username") or "").strip()
    password = form.get("password") or ""
    fields = _booking_fields(form)
    if not VALIDATION["username"](username):
        return None, None, VALIDATION_MESSAGES["username"]
    if not VALIDATION["password"](password):
        return None, None, VALIDATION_MESSAGES["password"]
    error = _validate_booking_fields(fields)
    if error:
        return None, None, error
    return username, password, fields, None


@app.route("/")
@login_required
def index():
    cache.start_prefetch()
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if "username" in session and app.config["USERS"].user_exists(session["username"]):
        return redirect(url_for("index"))
    if app.config["USERS"].count() == 0:
        return redirect(url_for("register_page"))
    cache.start_prefetch()
    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if app.config["USERS"].verify(username, password):
            session["username"] = username
            session.permanent = True
            cache.start_prefetch()
            return redirect(url_for("index"))
        error = "Invalid username or password."
    return render_template("login.html", error=error)


@app.route("/register", methods=["GET", "POST"])
def register_page():
    if "username" in session and app.config["USERS"].user_exists(session["username"]):
        return redirect(url_for("index"))
    error = None
    users = app.config["USERS"]
    form_data = {}
    cache.start_prefetch()
    if request.method == "POST":
        parsed = _validate_registration(request.form)
        if parsed[-1]:
            error = parsed[-1]
            form_data = request.form
        else:
            username, password, fields, _ = parsed
            try:
                first_user = users.count() == 0
                users.add_user(username, password, **fields, is_admin=first_user)
                session["username"] = username
                session.permanent = True
                cache.start_prefetch()
                return redirect(url_for("index"))
            except UserExistsError as e:
                error = str(e)
                form_data = request.form
    return render_template(
        "register.html",
        error=error,
        is_first_user=users.count() == 0,
        form=form_data,
    )


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile_page():
    users = app.config["USERS"]
    username = session["username"]
    error = None
    notice = None
    if request.method == "POST":
        action = request.form.get("action")
        if action == "password":
            current = request.form.get("current_password") or ""
            new = request.form.get("new_password") or ""
            if not VALIDATION["password"](new):
                error = VALIDATION_MESSAGES["password"]
            elif users.change_password(username, current, new):
                notice = "Password updated."
            else:
                error = "Current password is incorrect."
        else:
            fields = _booking_fields(request.form)
            error = _validate_booking_fields(fields)
            if not error:
                users.update_info(username, **fields)
                notice = "Booking details updated."
    return render_template(
        "profile.html",
        error=error,
        notice=notice,
        profile=users.profile(username),
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_page"))


@app.route("/api/prefetch")
@login_required
def api_prefetch():
    cache.start_prefetch(force=request.args.get("refresh") == "1")
    return jsonify(cache.status())


@app.route("/api/equipment")
@login_required
def api_equipment():
    cache.start_prefetch()
    try:
        return jsonify(cache.equipment())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/availability")
@login_required
def api_availability():
    machine_id = request.args.get("equipment", "")
    if machine_id not in MACHINE_BY_ID:
        return jsonify({"error": "unknown equipment"}), 400
    force = request.args.get("refresh") == "1"
    try:
        snap = cache.availability(machine_id, force=force, wait=False)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    if snap["state"] == "ready" and snap["data"] is not None:
        return jsonify(snap["data"])
    if snap["state"] == "error":
        return jsonify({"error": snap["error"] or "availability fetch failed"}), 500
    return jsonify({"status": "loading"}), 202


@app.route("/api/me")
@login_required
def api_me():
    username = session["username"]
    return jsonify({
        "username": username,
        "is_admin": app.config["USERS"].is_admin(username),
        "stats": app.config["STATS"].user_stats(username),
    })


@app.route("/api/register", methods=["POST"])
@login_required
def api_register():
    body = request.get_json(silent=True) or {}
    machine_id = body.get("equipment")
    raw_dates = body.get("dates") or []
    if machine_id not in MACHINE_BY_ID:
        return jsonify({"error": "unknown equipment"}), 400
    dates = []
    for value in raw_dates:
        text = str(value).strip()
        if len(text) != 10 or text[4] != "-" or text[7] != "-":
            return jsonify({"error": f"invalid date: {text}"}), 400
        dates.append(text)
    dates = sorted(set(dates))
    if not dates:
        return jsonify({"error": "no dates selected"}), 400
    if len(dates) > 14:
        return jsonify({"error": "too many dates (max 14)"}), 400

    username = session["username"]
    user_info = app.config["USERS"].to_userinfo(username)
    all_slots = body.get("all_slots")
    if all_slots is None:
        all_slots = True
    job_id, err = jobs.start(
        machine_id=machine_id,
        dates=dates,
        user_info=user_info,
        username=username,
        stats_db=app.config["STATS"],
        debug=app.config["DEBUG_BOOKING"],
        all_slots=bool(all_slots),
    )
    if err:
        return jsonify({"error": err}), 409
    return jsonify({"job_id": job_id})


@app.route("/api/status/<job_id>")
@login_required
def api_status(job_id):
    status = jobs.status(job_id)
    if status is None:
        return jsonify({"error": "unknown job"}), 404
    return jsonify(status)


@app.route("/api/stats")
@login_required
def api_stats():
    return jsonify(app.config["STATS"].user_stats(session["username"]))


@app.route("/api/admin/stats")
@admin_required
def api_admin_stats():
    return jsonify({
        "users": app.config["STATS"].all_stats(),
        "accounts": [
            {"username": u, "is_admin": a}
            for u, a in app.config["USERS"].list_users()
        ],
    })


def create_app(users, stats_db, secret_key, debug_booking=False):
    app.secret_key = secret_key
    app.config["USERS"] = users
    app.config["STATS"] = stats_db
    app.config["DEBUG_BOOKING"] = debug_booking
    return app


def run_web(users, stats_db, secret_key, debug_booking=False, port=5000, open_browser=True):
    create_app(users, stats_db, secret_key, debug_booking)
    cache.start_prefetch()
    if open_browser:
        threading.Thread(
            target=lambda: (time.sleep(0.8), _open_browser(port)),
            daemon=True,
        ).start()
    log.info("AutoReg web UI on http://127.0.0.1:%d", port)
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)


def _open_browser(port):
    try:
        webbrowser.open(f"http://127.0.0.1:{port}/")
    except Exception as e:
        log.warning("Could not open browser: %s", e)
