import argparse
import atexit
import getpass
import logging
import os
import subprocess
import sys

from autoreg.booking import AutoRegistor
from autoreg.machines import MACHINES
from autoreg.stats import StatsDB
from autoreg.users import UserExistsError, UserStore

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("AUTOREG_DATA_DIR", os.path.join(ROOT_DIR, "data"))
USERS_PATH = os.path.join(DATA_DIR, "users.json")
STATS_PATH = os.path.join(DATA_DIR, "autoreg.db")
SECRET_PATH = os.path.join(DATA_DIR, "secret.key")
PID_PATH = os.path.join(DATA_DIR, "server.pid")
LOG_PATH = os.path.join(DATA_DIR, "autoreg.log")
DEFAULT_PORT = 5000


def load_or_create_secret():
    if os.path.exists(SECRET_PATH):
        with open(SECRET_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    os.makedirs(DATA_DIR, exist_ok=True)
    secret = os.urandom(32).hex()
    with open(SECRET_PATH, "w", encoding="utf-8") as f:
        f.write(secret)
    return secret


def _process_alive(pid):
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}"],
                capture_output=True, text=True, timeout=15,
            )
            return f"{pid}" in out.stdout
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pidfile_guard():
    if os.path.exists(PID_PATH):
        try:
            with open(PID_PATH, "r", encoding="utf-8") as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            pid = -1
        if _process_alive(pid):
            print(f"AutoReg is already running (pid {pid}). "
                  f"Open http://127.0.0.1:{DEFAULT_PORT}/")
            sys.exit(0)
        try:
            os.remove(PID_PATH)
        except OSError:
            pass
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(PID_PATH, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    atexit.register(lambda: os.path.exists(PID_PATH) and os.remove(PID_PATH))


def _read_password(prompt="Password: "):
    try:
        if sys.stdin and not sys.stdin.isatty():
            return input(prompt).strip()
    except (AttributeError, OSError):
        pass
    return getpass.getpass(prompt)


def _prompt_booking_details():
    details = {}
    required = (
        ("Last Name", "last_name"),
        ("First Name", "first_name"),
        ("Phone Number", "phone"),
        ("Email", "email"),
        ("Content", "content"),
    )
    print("Booking details (used on every booking):")
    for label, key in required:
        value = input(f"  {label}: ").strip()
        if not value:
            print(f"ERROR: {label} is required")
            return None
        details[key] = value
    details["project"] = input("  Project [optional]: ").strip() or None
    details["member_info"] = input("  Member Information [optional]: ").strip() or None
    return details


def _add_user_cli(users, username):
    if users.user_exists(username):
        print(f"ERROR: user {username!r} already exists")
        return 1
    password = _read_password()
    if len(password) < 6:
        print("ERROR: password must be at least 6 characters")
        return 1
    details = _prompt_booking_details()
    if details is None:
        return 1
    users.add_user(username, password, **details, is_admin=users.count() == 0)
    print(f"User {username!r} created" + (" (admin)" if users.count() == 1 else ""))
    return 0


def _list_users_cli(users):
    if users.count() == 0:
        print("No users yet.")
        return 0
    for username, is_admin in users.list_users():
        print(f"  {username}{' (admin)' if is_admin else ''}")
    return 0


def _remove_user_cli(users, username):
    if users.remove_user(username):
        print(f"User {username!r} removed")
        return 0
    print(f"ERROR: user {username!r} not found")
    return 1


def _set_admin_cli(users, username):
    if users.set_admin(username, True):
        print(f"User {username!r} is now admin")
        return 0
    print(f"ERROR: user {username!r} not found")
    return 1


def _stats_cli(stats):
    rows = stats.all_stats()
    if not rows:
        print("No bookings recorded yet.")
        return 0
    for row in sorted(rows, key=lambda r: -r["distinct_days"]):
        print(f"  {row['username']}: {row['distinct_days']} day(s), "
              f"{row['bookings']} booking(s)")
    return 0


def _startup_folder():
    return os.path.join(
        os.environ.get("APPDATA", os.path.expanduser("~")),
        "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
    )


def _install_startup(port):
    pythonw = os.path.join(ROOT_DIR, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pythonw):
        print("ERROR: pythonw.exe not found")
        return 1

    folder = _startup_folder()
    os.makedirs(folder, exist_ok=True)
    vbs_path = os.path.join(folder, "AutoReg.vbs")
    vbs = (
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.CurrentDirectory = "{ROOT_DIR}"\r\n'
        f'sh.Run """"{pythonw}"" main.py --no-browser --port {port} '
        '--background"", 0, False\r\n'
    )
    with open(vbs_path, "w", encoding="utf-8") as f:
        f.write(vbs)

    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(desktop):
        shortcut = os.path.join(desktop, "AutoReg.url")
        with open(shortcut, "w", encoding="utf-8") as f:
            f.write("[InternetShortcut]\nURL=http://127.0.0.1:%d/\n" % port)
        print(f"Desktop shortcut created: {shortcut}")
    print(f"Auto-start installed: {vbs_path}")
    print("The server will start hidden at every Windows logon on port %d." % port)
    print(f"Open the UI at http://127.0.0.1:{port}/")
    return 0


def _uninstall_startup():
    removed = []
    for name in ("AutoReg.vbs", "AutoReg.url"):
        for folder in (_startup_folder(), os.path.join(os.path.expanduser("~"), "Desktop")):
            path = os.path.join(folder, name)
            if os.path.exists(path):
                os.remove(path)
                removed.append(path)
    if removed:
        for path in removed:
            print(f"Removed: {path}")
        return 0
    print("No auto-start files found.")
    return 0


def _run_cli(users, stats, debug):
    if users.count() == 0:
        print("No users yet. Create one first with:  python main.py --add-user <name>")
        return 1
    print("Users:")
    for username, is_admin in users.list_users():
        print(f"  {username}{' (admin)' if is_admin else ''}")
    chosen = None
    while chosen is None:
        raw = input("Booking as: ").strip()
        if users.user_exists(raw):
            chosen = raw
        else:
            print("Unknown user.")
    password = _read_password()
    if not users.verify(chosen, password):
        print("ERROR: invalid password")
        return 1

    print("Machines:")
    for idx, machine in enumerate(MACHINES):
        print(f"  [{idx}] {machine['name']}")
    equipment = -1
    while equipment not in range(len(MACHINES)):
        raw = input("Equipment: ").strip()
        try:
            equipment = int(raw)
        except ValueError:
            continue
    machine = MACHINES[equipment]
    raw_dates = input("Dates (comma-separated, YYYY-MM-DD): ")
    dates = [item.strip() for item in raw_dates.split(",") if item.strip()]
    if not dates:
        print("ERROR: no dates given")
        return 1

    raw_all = input("Book ALL available slots per date? [Y/n]: ").strip().lower()
    all_slots = raw_all not in ("n", "no")

    user_info = users.to_userinfo(chosen)
    registrar = AutoRegistor(debug=debug)

    def on_progress(detail, results):
        date_iso = detail.get("date_iso")
        slots = detail.get("slots") or ([detail.get("slot")] if detail.get("slot") else [])
        if detail.get("ok") and slots:
            for slot in slots:
                stats.record(chosen, machine["name"], f"{date_iso} {slot}".strip(), "BOOKED")
                print(f"{date_iso} {slot} BOOKED".strip())
            if detail.get("error"):
                print(f"{date_iso} FAILED: {detail['error']}")
        else:
            slot = detail.get("slot") or ""
            stats.record(chosen, machine["name"], f"{date_iso} {slot}".strip(), "FAILED")
            print(f"{date_iso} {slot} FAILED".strip())

    registrar.register_dates(
        user_info, machine["id"], dates, progress_cb=on_progress, all_slots=all_slots
    )
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="AutoReg - Inno Wing machine room booking "
                    "(local web UI with accounts; original Selenium registration)"
    )
    parser.add_argument("--cli", action="store_true",
                        help="Run the terminal booking flow instead of the web UI")
    parser.add_argument("-d", "--debug", action="store_true",
                        help="Debug logging, and leave the booking Chrome window open")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Web UI port")
    parser.add_argument("--no-browser", action="store_true",
                        help="Do not auto-open the web UI in the browser")
    parser.add_argument("--background", action="store_true",
                        help="Run hidden in the background (log to data/autoreg.log)")

    user_group = parser.add_argument_group("user management")
    user_group.add_argument("--add-user", metavar="USERNAME", help="Create a user interactively")
    user_group.add_argument("--list-users", action="store_true", help="List users")
    user_group.add_argument("--remove-user", metavar="USERNAME", help="Remove a user")
    user_group.add_argument("--set-admin", metavar="USERNAME", help="Grant admin to a user")
    user_group.add_argument("--stats", action="store_true", help="Print per-user booking stats")

    startup_group = parser.add_argument_group("auto-start")
    startup_group.add_argument("--install-startup", action="store_true",
                               help="Start AutoReg hidden at every Windows logon")
    startup_group.add_argument("--uninstall-startup", action="store_true",
                               help="Remove the Windows startup entry and desktop shortcut")
    args = parser.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    level = logging.DEBUG if args.debug else logging.INFO
    if args.background:
        logging.basicConfig(filename=LOG_PATH, level=level,
                            format="%(asctime)s - %(levelname)s - %(message)s")
    else:
        logging.basicConfig(level=level,
                            format="%(asctime)s - %(levelname)s - %(message)s")

    if args.install_startup:
        return _install_startup(args.port)
    if args.uninstall_startup:
        return _uninstall_startup()

    users = UserStore(USERS_PATH)
    stats = StatsDB(STATS_PATH)

    if args.add_user:
        return _add_user_cli(users, args.add_user)
    if args.list_users:
        return _list_users_cli(users)
    if args.remove_user:
        return _remove_user_cli(users, args.remove_user)
    if args.set_admin:
        return _set_admin_cli(users, args.set_admin)
    if args.stats:
        return _stats_cli(stats)
    if args.cli:
        return _run_cli(users, stats, args.debug)

    _pidfile_guard()
    from autoreg.webui import run_web
    run_web(
        users=users,
        stats_db=stats,
        secret_key=load_or_create_secret(),
        debug_booking=args.debug,
        port=args.port,
        open_browser=not args.no_browser,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
