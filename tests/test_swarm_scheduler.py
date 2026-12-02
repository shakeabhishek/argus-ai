import json
import shutil
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from src.memory.channel_registry import ChannelRegistry
from src.scheduler.cron_runner import SwarmScheduler


class TestSwarmScheduler(unittest.TestCase):

    def setUp(self):
        self.test_dir = BASE_DIR / "data" / "test_scheduler_scratch"
        self.test_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.test_dir / "test_cron_state.json"
        self.channel_map_file = self.test_dir / "test_channel_map.json"

        # Mock ChannelRegistry
        with open(self.channel_map_file, "w", encoding="utf-8") as f:
            json.dump({
                "C_AI_RADAR": "ai-radar",
                "C_CAREER": "career-outreach",
                "C_ACADEMIC": "academic-copilot",
                "C_CALENDAR": "calendar-inbox",
                "C_LINKEDIN": "linkedin-content",
            }, f)
        self.registry = ChannelRegistry(map_path=self.channel_map_file)

        # Mock Orchestrator and agents
        self.mock_orchestrator = MagicMock()
        self.mock_orchestrator.channel_registry = self.registry
        self.mock_orchestrator.generate_full_morning_briefing.return_value = {
            "radar": "Paper 1: Distributed KV Cache",
            "agenda": [{"time": "10:00 AM", "title": "Class"}],
            "deadlines": [{"course": "Systems", "item": "HW1", "due": "Tonight"}],
            "pipeline": "3 pending followups",
            "todos": "• Complete HW1",
        }
        self.mock_orchestrator.career_agent.tracker.get_pending_followups.return_value = [
            {"name": "Alice", "company": "Scale AI", "status": "Follow-up Due"}
        ]
        self.mock_orchestrator.academic_agent.get_upcoming_deadlines.return_value = [
            {"course": "Corporate Innovator", "item": "Schultz Reading", "due_human": "Monday"}
        ]
        self.mock_orchestrator.todo_manager.get_all_todos.return_value = [
            {"category": "Academic", "title": "Read excerpt", "status": "pending"}
        ]
        self.mock_orchestrator.academic_agent.sync_courseworks_materials.return_value = {
            "ingest": {"new_chunks_indexed": 4}
        }
        self.mock_orchestrator.academic_agent.sync_deadlines_to_calendar.return_value = {
            "sync_details": {"events_created": 2}
        }
        self.mock_orchestrator.linkedin_agent.suggest_post.return_value = {
            "topic": "Triton GPU Kernel Tuning",
            "draft": "Here is how to optimize GEMM in Triton...",
            "visual_recommendation": "Code block comparison",
        }

        # Mock Slack App
        self.mock_slack_app = MagicMock()

        self.scheduler = SwarmScheduler(
            orchestrator=self.mock_orchestrator,
            slack_app=self.mock_slack_app,
            state_path=self.state_file,
            timezone_str="America/New_York",
        )

    def tearDown(self):
        if self.scheduler:
            self.scheduler.shutdown()
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_channel_id_resolution(self):
        """Ensures logical channel names resolve correctly to Slack channel IDs."""
        self.assertEqual(self.registry.resolve_channel_id("ai-radar"), "C_AI_RADAR")
        self.assertEqual(self.registry.resolve_channel_id("#ai-radar"), "C_AI_RADAR")
        self.assertEqual(self.registry.resolve_channel_id("career-outreach"), "C_CAREER")
        self.assertEqual(self.registry.resolve_channel_id("academic-copilot"), "C_ACADEMIC")
        self.assertEqual(self.registry.resolve_channel_id("calendar-inbox"), "C_CALENDAR")
        self.assertEqual(self.registry.resolve_channel_id("linkedin-content"), "C_LINKEDIN")
        # Direct channel ID passthrough
        self.assertEqual(self.registry.resolve_channel_id("C_AI_RADAR"), "C_AI_RADAR")

    def test_cron_state_recording_and_persistence(self):
        """Tests that job execution timestamps persist to disk and reload accurately."""
        self.scheduler.record_job_run("test_job", status="success", details="completed 1 item")
        
        # Verify file exists
        self.assertTrue(self.state_file.exists())
        
        # Verify get_last_run
        last_run = self.scheduler.get_last_run("test_job")
        self.assertIsNotNone(last_run)
        self.assertIsInstance(last_run, datetime)
        
        # Verify fresh scheduler instance reloads the same state
        new_scheduler = SwarmScheduler(
            orchestrator=self.mock_orchestrator,
            slack_app=self.mock_slack_app,
            state_path=self.state_file,
            timezone_str="America/New_York",
        )
        self.assertIsNotNone(new_scheduler.get_last_run("test_job"))
        new_scheduler.shutdown()

    def test_morning_briefing_delivery_and_channel_targeting(self):
        """Tests that morning briefings deliver exclusively to calendar-inbox and academic-copilot."""
        self.scheduler.trigger_morning_briefing(is_catchup=False)
        
        # Delivered to 2 specialist channels: calendar-inbox, academic-copilot
        self.assertEqual(self.mock_slack_app.client.chat_postMessage.call_count, 2)
        calls = self.mock_slack_app.client.chat_postMessage.call_args_list
        channels_contacted = [c[1]["channel"] for c in calls]
        self.assertNotIn("C_AI_RADAR", channels_contacted)
        self.assertIn("C_CALENDAR", channels_contacted)
        self.assertIn("C_ACADEMIC", channels_contacted)
        
        # State recorded
        last_run = self.scheduler.get_last_run("daily_morning_briefing")
        self.assertIsNotNone(last_run)

    def test_afternoon_deadline_scan_delivery(self):
        """Tests that afternoon deadline scan posts to academic-copilot."""
        self.scheduler.trigger_deadline_scan(is_catchup=False)
        
        self.assertEqual(self.mock_slack_app.client.chat_postMessage.call_count, 1)
        calls = self.mock_slack_app.client.chat_postMessage.call_args_list
        channels_contacted = [c[1]["channel"] for c in calls]
        self.assertIn("C_ACADEMIC", channels_contacted)
        self.assertNotIn("C_CAREER", channels_contacted)

    def test_linkedin_suggestion_delivery(self):
        """Tests that LinkedIn suggestions deliver to #linkedin-content."""
        self.scheduler.trigger_linkedin_suggestion(is_catchup=False)
        
        self.mock_slack_app.client.chat_postMessage.assert_called_once()
        call_args = self.mock_slack_app.client.chat_postMessage.call_args[1]
        self.assertEqual(call_args["channel"], "C_LINKEDIN")
        self.assertIn("LinkedIn", call_args["text"])

    def test_missed_jobs_catchup_logic(self):
        """Simulates waking from sleep at 11:30 AM EDT on a Tuesday with no jobs having run today."""
        # Fake Tuesday at 11:30 AM EDT
        fake_now = datetime(2026, 9, 15, 11, 30, 0, tzinfo=ZoneInfo("America/New_York"))
        
        # Pre-seed last_run as yesterday
        yesterday = fake_now - timedelta(days=1)
        self.scheduler._state = {
            "daily_morning_briefing": {"last_run": yesterday.isoformat(), "last_status": "success"},
            "afternoon_deadline_scan": {"last_run": yesterday.isoformat(), "last_status": "success"},
            "periodic_courseworks_sync": {"last_run": (fake_now - timedelta(hours=7)).isoformat(), "last_status": "success"},
            "periodic_slack_backfill": {"last_run": (fake_now - timedelta(minutes=45)).isoformat(), "last_status": "success"},
        }
        self.scheduler._save_state()

        with patch("src.scheduler.cron_runner.datetime") as mock_datetime:
            mock_datetime.now.return_value = fake_now
            mock_datetime.fromisoformat = datetime.fromisoformat
            
            results = self.scheduler.check_and_run_missed_jobs()
            
            # Morning briefing (8:00 AM) missed -> should be caught up
            self.assertEqual(results.get("daily_morning_briefing"), "caught_up")
            
            # Afternoon scan (15:00) -> not yet due at 11:30 AM
            self.assertEqual(results.get("afternoon_deadline_scan"), "scheduled_later_today")
            
            # CourseWorks sync (>6h elapsed) -> should be caught up
            self.assertEqual(results.get("periodic_courseworks_sync"), "caught_up")
            
            # Slack backfill (>30m elapsed) -> should be caught up
            self.assertEqual(results.get("periodic_slack_backfill"), "caught_up")

        # Calling again on same day should report already ran today
        with patch("src.scheduler.cron_runner.datetime") as mock_datetime:
            mock_datetime.now.return_value = fake_now + timedelta(minutes=5)
            mock_datetime.fromisoformat = datetime.fromisoformat
            
            subsequent_results = self.scheduler.check_and_run_missed_jobs()
            self.assertEqual(subsequent_results.get("daily_morning_briefing"), "already_ran_today")


if __name__ == "__main__":
    unittest.main()
