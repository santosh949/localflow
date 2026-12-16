"""SQLite persistence for LocalFlow history, custom dictionary, and voice snippets."""

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def default_db_path() -> Path:
    """Return the default per-user SQLite database path under %APPDATA%/LocalFlow."""
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) / "LocalFlow" if appdata else Path.home() / ".localflow"
    base.mkdir(parents=True, exist_ok=True)
    return base / "localflow.db"


class LocalFlowStorage:
    """Thread-safe SQLite store for dictation history, dictionary terms, and snippets."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    app_name TEXT NOT NULL,
                    app_profile TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    formatted_text TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    formatter_used TEXT NOT NULL,
                    audio_ms INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS dictionary (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    spoken_form TEXT NOT NULL UNIQUE,
                    written_form TEXT NOT NULL,
                    app_profile TEXT NOT NULL DEFAULT 'all'
                );
                CREATE TABLE IF NOT EXISTS snippets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_phrase TEXT NOT NULL UNIQUE,
                    expansion_text TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS correction_candidates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    spoken_form TEXT NOT NULL,
                    written_form TEXT NOT NULL,
                    app_profile TEXT NOT NULL DEFAULT 'all',
                    hit_count INTEGER NOT NULL DEFAULT 1,
                    last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(spoken_form, written_form)
                );
                """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(history)").fetchall()}
            if "audio_ms" not in cols:
                conn.execute("ALTER TABLE history ADD COLUMN audio_ms INTEGER NOT NULL DEFAULT 0")
            dict_cols = {r["name"] for r in conn.execute("PRAGMA table_info(dictionary)").fetchall()}
            if "app_profile" not in dict_cols:
                conn.execute("ALTER TABLE dictionary ADD COLUMN app_profile TEXT NOT NULL DEFAULT 'all'")
            cand_cols = {r["name"] for r in conn.execute("PRAGMA table_info(correction_candidates)").fetchall()}
            if "app_profile" not in cand_cols:
                conn.execute("ALTER TABLE correction_candidates ADD COLUMN app_profile TEXT NOT NULL DEFAULT 'all'")

    def add_history(
        self,
        app_name: str,
        app_profile: str,
        raw_text: str,
        formatted_text: str,
        latency_ms: int,
        formatter_used: str,
        audio_ms: int = 0,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO history
                    (created_at, app_name, app_profile, raw_text, formatted_text, latency_ms, formatter_used, audio_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, app_name, app_profile, raw_text, formatted_text, latency_ms, formatter_used, audio_ms),
            )
            return int(cur.lastrowid)

    def list_history(self, limit: int = 50, query: str = "") -> list[dict]:
        with self._connect() as conn:
            if query.strip():
                like = f"%{query.strip()}%"
                rows = conn.execute(
                    """
                    SELECT * FROM history
                    WHERE raw_text LIKE ? OR formatted_text LIKE ? OR app_name LIKE ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]

    def upsert_dictionary(self, spoken_form: str, written_form: str, app_profile: str = "all") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO dictionary (spoken_form, written_form, app_profile) VALUES (?, ?, ?)
                ON CONFLICT(spoken_form) DO UPDATE SET
                    written_form = excluded.written_form,
                    app_profile = excluded.app_profile
                """,
                (spoken_form.strip(), written_form.strip(), app_profile.strip() or "all"),
            )

    def record_candidate(
        self,
        spoken_form: str,
        written_form: str,
        threshold: int = 3,
        app_profile: str = "all",
    ) -> bool:
        """Record a user correction; promote to dictionary once hit_count reaches threshold."""
        s, w = spoken_form.strip(), written_form.strip()
        prof = app_profile.strip() or "all"
        if not s or not w or s == w:
            return False
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO correction_candidates (spoken_form, written_form, app_profile, hit_count, last_seen)
                VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP)
                ON CONFLICT(spoken_form, written_form) DO UPDATE SET
                    hit_count = hit_count + 1,
                    app_profile = CASE
                        WHEN correction_candidates.app_profile != excluded.app_profile THEN 'all'
                        ELSE correction_candidates.app_profile
                    END,
                    last_seen = CURRENT_TIMESTAMP
                """,
                (s, w, prof),
            )
            row = conn.execute(
                "SELECT hit_count, app_profile FROM correction_candidates WHERE spoken_form = ? AND written_form = ?",
                (s, w),
            ).fetchone()
            if row and int(row["hit_count"]) >= threshold:
                conn.execute(
                    """
                    INSERT INTO dictionary (spoken_form, written_form, app_profile) VALUES (?, ?, ?)
                    ON CONFLICT(spoken_form) DO UPDATE SET
                        written_form = excluded.written_form,
                        app_profile = excluded.app_profile
                    """,
                    (s, w, row["app_profile"]),
                )
                conn.execute(
                    "DELETE FROM correction_candidates WHERE spoken_form = ? AND written_form = ?",
                    (s, w),
                )
                return True
        return False

    def list_candidates(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM correction_candidates ORDER BY hit_count DESC, last_seen DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def promote_candidate(self, candidate_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT spoken_form, written_form, app_profile FROM correction_candidates WHERE id = ?",
                (candidate_id,),
            ).fetchone()
            if not row:
                return False
            conn.execute(
                """
                INSERT INTO dictionary (spoken_form, written_form, app_profile) VALUES (?, ?, ?)
                ON CONFLICT(spoken_form) DO UPDATE SET
                    written_form = excluded.written_form,
                    app_profile = excluded.app_profile
                """,
                (row["spoken_form"], row["written_form"], row["app_profile"]),
            )
            conn.execute("DELETE FROM correction_candidates WHERE id = ?", (candidate_id,))
            return True

    def dismiss_candidate(self, candidate_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM correction_candidates WHERE id = ?", (candidate_id,))

    def get_history_item(self, history_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM history WHERE id = ?", (history_id,)).fetchone()
            return dict(row) if row else None

    def update_history_text(self, history_id: int, new_text: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE history SET formatted_text = ? WHERE id = ?",
                (new_text, history_id),
            )

    def list_dictionary(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM dictionary ORDER BY spoken_form ASC").fetchall()
            return [dict(r) for r in rows]

    def delete_dictionary(self, entry_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM dictionary WHERE id = ?", (entry_id,))

    def upsert_snippet(self, trigger_phrase: str, expansion_text: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO snippets (trigger_phrase, expansion_text) VALUES (?, ?)
                ON CONFLICT(trigger_phrase) DO UPDATE SET expansion_text = excluded.expansion_text
                """,
                (trigger_phrase.strip(), expansion_text),
            )

    def list_snippets(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM snippets ORDER BY trigger_phrase ASC").fetchall()
            return [dict(r) for r in rows]

    def delete_snippet(self, entry_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM snippets WHERE id = ?", (entry_id,))

    def apply_deterministic_rules(self, text: str, app_profile: str = "default") -> str:
        """Apply exact snippet expansions (if full/trigger match) and profile-scoped dictionary replacements."""
        cleaned = text.strip()
        if not cleaned:
            return ""

        snippets = self.list_snippets()
        lower_cleaned = cleaned.lower().rstrip(".!?")
        for s in snippets:
            if lower_cleaned == s["trigger_phrase"].strip().lower():
                return s["expansion_text"]

        for entry in self.list_dictionary():
            entry_prof = entry.get("app_profile", "all")
            if entry_prof != "all" and entry_prof != app_profile:
                continue
            spoken = re.escape(entry["spoken_form"])
            cleaned = re.sub(rf"\b{spoken}\b", entry["written_form"], cleaned, flags=re.IGNORECASE)

        return cleaned
