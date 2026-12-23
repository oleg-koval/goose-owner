import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path


class InsightsTest(unittest.TestCase):
    def test_week_only_recent_user_usage_and_allowlisted_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / ".local/share/goose-owner/profile/data/sessions"
            folder.mkdir(parents=True)
            db = sqlite3.connect(folder / "sessions.db")
            db.executescript("""CREATE TABLE sessions(id, session_type);
            INSERT INTO sessions VALUES ('secret', 'user'), ('private', 'hidden');
            CREATE TABLE usage_ledger(session_id,created_timestamp,input_tokens,output_tokens,cache_read_tokens,is_compaction);""")
            now = int(time.time())
            db.executemany(
                "INSERT INTO usage_ledger VALUES(?,?,?,3,5,0)",
                [
                    ("secret", now, 11),
                    ("secret", now - 700000, 20),
                    ("private", now, 100),
                ],
            )
            db.commit()
            db.close()
            event = {"at": datetime.now(timezone.utc).isoformat(), "category": "secret"}
            (Path(d) / "lifecycle-failures.jsonl").write_text(
                "broken\n" + json.dumps(event) + "\n"
            )
            output = subprocess.check_output(
                [
                    sys.executable,
                    Path(__file__).resolve().parents[1] / "insights.py",
                    "--week",
                ],
                env={**os.environ, "HOME": d, "GOOSE_OWNER_STATE": d},
                text=True,
            )
            self.assertIn("'input': 11", output)
            self.assertIn("'unknown': 1", output)
            self.assertNotIn("secret", output)
