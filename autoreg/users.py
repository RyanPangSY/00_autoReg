"""Per-user account store.

Users are stored in data/users.json with hashed passwords.
Each user carries the booking details submitted with their bookings.
The first registered user is the admin.
"""
import json
import os
import threading

from werkzeug.security import check_password_hash, generate_password_hash

USER_INFO_KEYS = {
    "Last Name": "last_name",
    "First Name": "first_name",
    "Phone Number": "phone",
    "Email": "email",
    "Content": "content",
    "Project": "project",
    "Member Information": "member_info",
}


class UserExistsError(Exception):
    pass


class UserStore:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._users = {}
        self._load()

    def _load(self):
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as f:
                self._users = json.load(f)
        else:
            self._users = {}

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp_path = self.path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._users, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)

    def user_exists(self, username):
        return username in self._users

    def list_users(self):
        return sorted(
            (u, d.get("is_admin", False)) for u, d in self._users.items()
        )

    def is_admin(self, username):
        user = self._users.get(username)
        return bool(user and user.get("is_admin"))

    def count(self):
        return len(self._users)

    def verify(self, username, password):
        user = self._users.get(username)
        if not user:
            return False
        return check_password_hash(user.get("password_hash", ""), password)

    def to_userinfo(self, username):
        """Booking details dict used by the Selenium booker."""
        user = self._users.get(username)
        if not user:
            return None
        info = {}
        for userinfo_key, store_key in USER_INFO_KEYS.items():
            value = user.get(store_key)
            if value:
                info[userinfo_key] = value
        return info

    def profile(self, username):
        user = self._users.get(username)
        if not user:
            return None
        return {
            "username": username,
            "is_admin": bool(user.get("is_admin")),
            "last_name": user.get("last_name") or "",
            "first_name": user.get("first_name") or "",
            "phone": user.get("phone") or "",
            "email": user.get("email") or "",
            "content": user.get("content") or "",
            "project": user.get("project") or "",
            "member_info": user.get("member_info") or "",
        }

    def add_user(self, username, password, *, last_name="", first_name="", phone="",
                 email="", content="", project=None, member_info=None,
                 is_admin=False):
        with self._lock:
            if username in self._users:
                raise UserExistsError(f"username {username!r} already exists")
            self._users[username] = {
                "password_hash": generate_password_hash(password),
                "last_name": last_name,
                "first_name": first_name,
                "phone": phone,
                "email": email,
                "content": content,
                "project": project,
                "member_info": member_info,
                "is_admin": is_admin,
            }
            self._save()

    def remove_user(self, username):
        with self._lock:
            removed = self._users.pop(username, None) is not None
            if removed:
                self._save()
            return removed

    def set_admin(self, username, is_admin):
        with self._lock:
            user = self._users.get(username)
            if not user:
                return False
            user["is_admin"] = bool(is_admin)
            self._save()
            return True

    def update_info(self, username, **fields):
        with self._lock:
            user = self._users.get(username)
            if not user:
                return False
            for store_key, value in fields.items():
                if store_key in USER_INFO_KEYS.values():
                    user[store_key] = value
            self._save()
            return True

    def change_password(self, username, current_password, new_password):
        with self._lock:
            user = self._users.get(username)
            if not user:
                return False
            if not check_password_hash(user.get("password_hash", ""), current_password):
                return False
            user["password_hash"] = generate_password_hash(new_password)
            self._save()
            return True
