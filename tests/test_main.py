import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from datetime import datetime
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
        self.enterContext(patch.object(bot, "collect_environmentjob", return_value=[]))
        self.enterContext(patch.object(bot, "collect_countryside", return_value=[]))
        self.enterContext(patch.object(bot, "collect_employer_boards", return_value=[]))
        self.enterContext(patch.dict("os.environ", {"GITHUB_EVENT_NAME": "workflow_dispatch"}))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_scheduled_slot_matches_london_summer_and_winter(self):
        self.assertEqual(bot.scheduled_slot(datetime(2026, 7, 1, tzinfo=bot.LONDON)), "20 10 * * *")
        self.assertEqual(bot.scheduled_slot(datetime(2026, 12, 1, tzinfo=bot.LONDON)), "20 11 * * *")

    def test_early_schedule_does_not_publish(self):
        with (
            patch.dict("os.environ", {"GITHUB_EVENT_NAME": "schedule", "DIGEST_CRON": "20 11 * * *"}),
            patch.object(bot, "datetime") as clock,
            patch("sys.argv", ["src/main.py"]),
        ):
            clock.now.return_value = datetime(2026, 12, 16, 5, 5, tzinfo=bot.LONDON)
            self.assertEqual(bot.main(), 0)
        self.telegram.assert_not_called()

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

    def run_digest(self):
        with (
            patch.object(bot, "BOT_TOKEN", "test-token"),
            patch.object(bot, "CHAT_ID", "@careers"),
            patch("sys.argv", ["src/main.py"]),
        ):
            return bot.main()

    def mock_jobs(self, count):
        jobs = [
            job(f"Fresh vacancy {index}", f"https://example.test/jobs/{index}/")
            for index in range(count)
        ]
        self.enterContext(patch.object(bot, "collect_greenjobs", return_value=jobs))
        self.enterContext(patch.object(bot, "collect_isep", return_value=[]))
        self.enterContext(patch.object(bot.time, "sleep"))
        self.telegram.side_effect = [
            {"chat": {"type": "channel", "username": "careers"}, "message_id": number}
            for number in range(101, 105)
        ]
        return jobs

    def test_delivers_twenty_jobs_four_pages_and_leaves_overflow_unseen(self):
        jobs = self.mock_jobs(22)
        with patch.object(bot, "telegram_request") as api:
            self.assertEqual(self.run_digest(), 0)

        calls = self.telegram.call_args_list
        self.assertEqual(len(calls), 4)
        for index, params in enumerate(calls):
            text = params.args[0]
            self.assertIn(f"Сторінка {index + 1}/4", text)
            self.assertIn(f"{index * 5 + 1}–{index * 5 + 5} із 20", text)
            self.assertEqual(params.kwargs["silent"], index > 0)
            self.assertLessEqual(bot.telegram_length(text), bot.MESSAGE_LIMIT)
            for item in jobs[index * 5:index * 5 + 5]:
                self.assertIn(item["link"], text)
            self.assertEqual(text.count("Переглянути вакансію"), 5)
            if index:
                self.assertEqual(
                    params.kwargs["keyboard"]["inline_keyboard"][0][0]["url"],
                    "https://t.me/careers/101",
                )
        api.assert_called_once_with("editMessageReplyMarkup", {
            "chat_id": "@careers",
            "message_id": 101,
            "reply_markup": {"inline_keyboard": [[
                {"text": f"{number} →", "url": f"https://t.me/careers/{number + 100}"}
                for number in range(2, 5)
            ]]},
        })
        self.assertEqual(
            set(json.loads(self.history.read_text(encoding="utf-8"))),
            {job_key(item) for item in jobs[:20]},
        )

    def test_failed_second_page_does_not_mark_unsent_jobs(self):
        jobs = self.mock_jobs(8)
        self.telegram.side_effect = [
            {"chat": {"type": "channel", "id": -100123456}, "message_id": 101},
            RuntimeError("Telegram unavailable"),
        ]
        with patch.object(bot, "telegram_request") as api:
            with self.assertRaisesRegex(RuntimeError, "Telegram unavailable"):
                self.run_digest()
        api.assert_not_called()
        self.assertEqual(
            set(json.loads(self.history.read_text(encoding="utf-8"))),
            {job_key(item) for item in jobs[:5]},
        )

    def test_no_jobs_sends_only_status(self):
        self.mock_jobs(0)
        with patch.object(bot, "telegram_request") as api:
            self.assertEqual(self.run_digest(), 0)
        api.assert_not_called()
        self.telegram.assert_called_once()
        self.assertIn("нових відповідних вакансій не знайдено", self.telegram.call_args.args[0])
        self.assertFalse(self.history.exists())

    def test_preview_through_main_renders_escapes_and_omits_unknown_details(self):
        new = job("Climate <Research> & Policy", "https://example.test/?x=1&y=2")
        new.update(location="Cambridge", summary="Climate <Research> & Policy: " + "🌱" * 150)
        with (
            patch.object(bot, "collect_greenjobs", return_value=[new]),
            patch.object(bot, "collect_isep", return_value=[]),
            patch("sys.argv", ["src/main.py", "--preview"]),
        ):
            self.assertEqual(bot.main(), 0)
        output = self.output.getvalue()
        self.assertIn("1–1 із 1 · Сторінка 1/1", output)
        self.assertIn("Climate <Research> & Policy\nCambridge\n🌱", output)
        self.assertIn(new["link"], output)
        self.assertIn("…", output)
        self.assertNotIn("None", output)
        self.telegram.assert_not_called()
        self.assertFalse(self.history.exists())

    def test_private_channel_and_unsupported_chat_links(self):
        self.assertEqual(
            bot.message_link({"chat": {"type": "channel", "id": -100123456}, "message_id": 8}),
            "https://t.me/c/123456/8",
        )
        self.assertIsNone(bot.message_link({"chat": {"type": "private", "id": 123}, "message_id": 8}))
