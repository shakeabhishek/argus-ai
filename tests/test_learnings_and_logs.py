import unittest
from pathlib import Path
from src.memory.learnings_manager import LearningsManager
from src.memory.daily_logger import DailyLogManager


class TestLearningsAndLogs(unittest.TestCase):
    def setUp(self):
        self.test_json = Path("data/test_learnings.json")
        self.test_md = Path("data/TEST_LEARNINGS.md")
        self.test_logs = Path("data/test_logs")

        if self.test_json.exists():
            self.test_json.unlink()
        if self.test_md.exists():
            self.test_md.unlink()

        self.learnings = LearningsManager(json_path=self.test_json, md_path=self.test_md)
        self.logger_mgr = DailyLogManager(logs_dir=self.test_logs)

    def tearDown(self):
        if self.test_json.exists():
            self.test_json.unlink()
        if self.test_md.exists():
            self.test_md.unlink()
        if self.test_logs.exists():
            for f in self.test_logs.glob("*"):
                f.unlink()
            self.test_logs.rmdir()

    def test_learnings_creation_and_sync(self):
        # Verify seed rules loaded
        rules = self.learnings.list_rules()
        self.assertTrue(len(rules) >= 4)
        self.assertTrue(self.test_md.exists())

        # Add a new rule
        new_r = self.learnings.add_rule("Never write more than 80 words in cold emails", author="Abhishek")
        self.assertEqual(new_r["category"], "CAREER")
        self.assertIn("Never write more than 80 words", self.learnings.format_rules_for_system_prompt())

        # Slack presentation
        slack_text = self.learnings.format_rules_for_slack()
        self.assertIn("Argus Operational Rules", slack_text)
        self.assertIn("Never write more than 80 words", slack_text)

        # Deactivate rule
        self.learnings.remove_rule(new_r["id"])
        self.assertNotIn("Never write more than 80 words", self.learnings.format_rules_for_system_prompt())

    def test_daily_logger(self):
        self.logger_mgr.log_interaction(
            user_id="U123",
            user_name="Abhishek",
            channel="ai-radar",
            agent="AIRadarAgent",
            query="Scan arXiv",
            response_summary="Found 3 papers",
        )
        self.logger_mgr.log_cron("trigger_morning_briefing")

        summary = self.logger_mgr.get_daily_summary()
        self.assertEqual(summary["interactions_count"], 1)
        self.assertEqual(summary["cron_jobs_count"], 1)
        self.assertIn("Abhishek", summary["unique_users"])

        slack_log = self.logger_mgr.format_logs_for_slack()
        self.assertIn("Argus Daily Operational Audit", slack_log)
        self.assertIn("AIRadarAgent", slack_log)


if __name__ == "__main__":
    unittest.main()
