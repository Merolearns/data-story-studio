"""SQLite storage: users, datasets, charts, and stories."""

import hashlib
import json
import os
import secrets
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'upload',
    csv_text TEXT NOT NULL,
    profile TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS charts (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    dataset_id INTEGER NOT NULL REFERENCES datasets(id),
    title TEXT NOT NULL,
    spec TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stories (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    blocks TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return f"pbkdf2${salt}${digest.hex()}"


def check_password(password, stored):
    try:
        _, salt, _ = stored.split("$", 2)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(password, salt), stored)


class Store:
    def __init__(self, path):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # -- users ---------------------------------------------------------
    def create_user(self, email, password):
        try:
            cur = self._conn.execute(
                "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
                (email.lower(), hash_password(password), _now()))
            self._conn.commit()
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def user_by_email(self, email):
        return self._conn.execute(
            "SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone()

    def user_by_id(self, user_id):
        return self._conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    # -- datasets --------------------------------------------------------
    def create_dataset(self, user_id, name, source, csv_text, profile):
        cur = self._conn.execute(
            "INSERT INTO datasets (user_id, name, source, csv_text, profile, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, name, source, csv_text, json.dumps(profile), _now()))
        self._conn.commit()
        return cur.lastrowid

    def dataset_for_user(self, dataset_id, user_id):
        row = self._conn.execute(
            "SELECT * FROM datasets WHERE id = ? AND user_id = ?",
            (dataset_id, user_id)).fetchone()
        return self._decode_dataset(row) if row else None

    def datasets_for_user(self, user_id, limit=None):
        rows = self._conn.execute(
            "SELECT * FROM datasets WHERE user_id = ? ORDER BY created_at DESC, id DESC",
            (user_id,)).fetchall()
        items = [self._decode_dataset(r) for r in rows]
        return items[:limit] if limit else items

    def delete_dataset(self, dataset_id, user_id):
        cur = self._conn.execute(
            "DELETE FROM datasets WHERE id = ? AND user_id = ?", (dataset_id, user_id))
        self._conn.commit()
        return bool(cur.rowcount)

    @staticmethod
    def _decode_dataset(row):
        item = dict(row)
        item["profile"] = json.loads(item["profile"])
        return item

    # -- charts ----------------------------------------------------------
    def create_chart(self, user_id, dataset_id, title, spec):
        cur = self._conn.execute(
            "INSERT INTO charts (user_id, dataset_id, title, spec, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, dataset_id, title, json.dumps(spec), _now()))
        self._conn.commit()
        return cur.lastrowid

    def chart_for_user(self, chart_id, user_id):
        row = self._conn.execute(
            "SELECT * FROM charts WHERE id = ? AND user_id = ?",
            (chart_id, user_id)).fetchone()
        return self._decode_chart(row) if row else None

    def charts_for_user(self, user_id, dataset_id=None):
        if dataset_id is not None:
            rows = self._conn.execute(
                "SELECT * FROM charts WHERE user_id = ? AND dataset_id = ?"
                " ORDER BY created_at DESC, id DESC", (user_id, dataset_id)).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM charts WHERE user_id = ? ORDER BY created_at DESC, id DESC",
                (user_id,)).fetchall()
        return [self._decode_chart(r) for r in rows]

    def delete_chart(self, chart_id, user_id):
        cur = self._conn.execute(
            "DELETE FROM charts WHERE id = ? AND user_id = ?", (chart_id, user_id))
        self._conn.commit()
        return bool(cur.rowcount)

    @staticmethod
    def _decode_chart(row):
        item = dict(row)
        item["spec"] = json.loads(item["spec"])
        return item

    # -- stories ---------------------------------------------------------
    def create_story(self, user_id, title, blocks=None):
        cur = self._conn.execute(
            "INSERT INTO stories (user_id, title, blocks, created_at) VALUES (?, ?, ?, ?)",
            (user_id, title, json.dumps(blocks or []), _now()))
        self._conn.commit()
        return cur.lastrowid

    def story_for_user(self, story_id, user_id):
        row = self._conn.execute(
            "SELECT * FROM stories WHERE id = ? AND user_id = ?",
            (story_id, user_id)).fetchone()
        return self._decode_story(row) if row else None

    def stories_for_user(self, user_id, limit=None):
        rows = self._conn.execute(
            "SELECT * FROM stories WHERE user_id = ? ORDER BY created_at DESC, id DESC",
            (user_id,)).fetchall()
        items = [self._decode_story(r) for r in rows]
        return items[:limit] if limit else items

    def update_story(self, story_id, user_id, title=None, blocks=None):
        row = self.story_for_user(story_id, user_id)
        if row is None:
            return False
        self._conn.execute(
            "UPDATE stories SET title = ?, blocks = ? WHERE id = ? AND user_id = ?",
            (title if title is not None else row["title"],
             json.dumps(blocks if blocks is not None else row["blocks"]),
             story_id, user_id))
        self._conn.commit()
        return True

    def delete_story(self, story_id, user_id):
        cur = self._conn.execute(
            "DELETE FROM stories WHERE id = ? AND user_id = ?", (story_id, user_id))
        self._conn.commit()
        return bool(cur.rowcount)

    @staticmethod
    def _decode_story(row):
        item = dict(row)
        item["blocks"] = json.loads(item["blocks"])
        return item

    # -- dashboard -------------------------------------------------------
    def stats_for_user(self, user_id):
        return {
            "datasets": len(self.datasets_for_user(user_id)),
            "charts": len(self.charts_for_user(user_id)),
            "stories": len(self.stories_for_user(user_id)),
        }

    def ping(self):
        self._conn.execute("SELECT 1 FROM datasets LIMIT 1").fetchone()
        return True
