# AutoReg - InnoWing Booking Bot

AutoReg is a local booking tool for the HKU Inno Wing machine room. It shows a
calendar of free days for the **ProtoMAX abrasive waterjet**, **CNC milling
machine**, and **Lathe machine**, then registers the selected dates with the
original Selenium page flow: jump to the date, take the first free slot, fill
the form, and confirm.

Availability is loaded from the YouCanBook.me API. Booking itself still drives
the live page in Chrome.

## Setup

Python 3.10+ and Google Chrome are required.

```powershell
.\setup.ps1
```

Or do the same steps by hand:

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

## Accounts

Every user has their own account and booking details. The **first registered
user becomes the admin**.

* **On the web**: start the app, then open `http://127.0.0.1:5000/register`.
* **From the terminal**:

  ```powershell
  .\.venv\Scripts\python.exe main.py --add-user alice
  .\.venv\Scripts\python.exe main.py --list-users
  .\.venv\Scripts\python.exe main.py --set-admin alice
  .\.venv\Scripts\python.exe main.py --remove-user alice
  ```

`data/users.json` stores the accounts. Passwords are hashed. The file is git-ignored.

## Usage

```powershell
.\.venv\Scripts\python.exe main.py
```

The web UI opens in your browser. As soon as someone opens the site, AutoReg
starts fetching available dates for every machine in the background. Log in or
register, pick a machine, click the green days, then Register. **Book ALL
available slots per date** is on by default; untick it to book only the first
free slot. While a job runs, the status panel shows per-slot results. **My
bookings** shows your totals. The admin can read everyone's totals at
`GET /api/admin/stats`.

Use **Profile** to edit booking details or change your password.

### Command line

```powershell
.\.venv\Scripts\python.exe main.py --cli
```

`--cli` lists accounts, asks which user to book as, asks that password, then
asks whether to book every free slot on each date (default yes), and runs the
same Selenium registration.

## Windows startup

```powershell
.\.venv\Scripts\python.exe main.py --install-startup
```

This adds a hidden `AutoReg.vbs` to the Windows Startup folder so the server
starts at logon on port 5000 and logs to `data/autoreg.log`. A desktop shortcut
**AutoReg.url** opens the UI. Remove both with:

```powershell
.\uninstall-startup.ps1
```

or `python main.py --uninstall-startup`.

## Flags

| Flag | Meaning |
| --- | --- |
| `--cli` | Terminal booking flow instead of the web UI |
| `--port N` | Web UI port (default 5000) |
| `--no-browser` | Do not auto-open the browser |
| `-d` / `--debug` | Debug logging, and leave the booking Chrome window open |
| `--add-user`, `--list-users`, `--remove-user`, `--set-admin` | User management |
| `--stats` | Print per-user booking stats |
| `--install-startup` / `--uninstall-startup` | Auto-start at logon |
| `--background` | Hidden background mode used by the startup entry |

## Folder structure

```text
main.py                 entry point (web UI by default, --cli for terminal)
setup.ps1               create .venv and install requirements
uninstall-startup.ps1   remove Windows startup files
autoreg/
  booking.py            original Selenium registration
  availability.py       YouCanBook.me availability client
  prefetch.py           background availability cache
  youcanbook.py         HTTP client for availability / page context
  webui.py              Flask server: auth, jobs, stats API
  users.py              account store
  stats.py              SQLite booking history
  machines.py           waterjet, CNC, lathe
  templates/            login, register, calendar, profile
  static/favicon.ico
data/                   users.json, autoreg.db, secret.key, logs (git-ignored)
```

## Disclaimer

This tool is for educational and personal productivity purposes. Please use it
responsibly and adhere to the booking policies of the facility.
