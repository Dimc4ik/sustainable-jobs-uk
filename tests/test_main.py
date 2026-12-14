import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import main as bot


def job(title, link):
    return {"title": title, "link": link, "summary": ""}


def job_key(item):
    return hashlib.sha256((item["title"].lower() + item["link"]).encode()).hexdigest()


class JobSelectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = Path(folder.name) / "seen.json"
        self.enterContext(patch.object(bot, "SEEN_PATH", str(self.history)))
        self.telegram = self.enterContext(patch.object(bot, "telegram"))
        self.enterContext(patch.dict("os.environ", {"GITHUB_EVENT_NAME": "workflow_dispatch"}))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_preview_finds_fresh_isep_job_after_twenty_seen_greenjobs(self):
        old_jobs = [
            job(f"Old GreenJobs vacancy {index}", f"https://example.test/greenjobs/{index}")
            for index in range(20)
        ]
        fresh_job = job("Fresh ISEP vacancy", "https://example.test/isep/fresh")
        old_history = json.dumps([job_key(item) for item in old_jobs])
        self.history.write_text(old_history, encoding="utf-8")

        with (
            patch.object(bot, "collect_greenjobs", return_value=old_jobs),
            patch.object(bot, "collect_isep", return_value=[fresh_job]),
            patch("sys.argv", ["src/main.py", "--preview"]),
        ):
            self.assertEqual(bot.main(), 0)

        self.assertIn("Preview: 1 candidate(s)", self.output.getvalue())
        self.assertIn(fresh_job["link"], self.output.getvalue())
        self.assertEqual(self.history.read_text(encoding="utf-8"), old_history)
        self.telegram.assert_not_called()

    def test_digest_keeps_six_job_limit_and_only_marks_selected_jobs_seen(self):
        jobs = [
            job(f"Fresh vacancy {index}", f"https://example.test/jobs/{index}")
            for index in range(7)
        ]

        with (
            patch.object(bot, "collect_greenjobs", return_value=jobs),
            patch.object(bot, "collect_isep", return_value=[]),
            patch.object(bot, "BOT_TOKEN", "test-token"),
            patch.object(bot, "CHAT_ID", "test-chat"),
            patch("sys.argv", ["src/main.py"]),
        ):
            self.assertEqual(bot.main(), 0)

        self.telegram.assert_called_once()
        digest = self.telegram.call_args.args[0]
        for item in jobs[:6]:
            self.assertIn(item["link"], digest)
        self.assertNotIn(jobs[6]["link"], digest)
        self.assertEqual(
            set(json.loads(self.history.read_text(encoding="utf-8"))),
            {job_key(item) for item in jobs[:6]},
        )
