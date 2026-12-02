import tempfile
import unittest
from pathlib import Path
from src.services.todo_manager import UnifiedTodoManager
from src.services.google_workspace import GoogleWorkspaceClient
from src.services.courseworks_client import CourseWorksClient


class TestUnifiedTodoManager(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage_file = Path(self.temp_dir.name) / "test_todo_list.json"
        self.mock_ws = GoogleWorkspaceClient(mock_mode=True)
        self.mock_cw = CourseWorksClient(mock_mode=True)
        self.tm = UnifiedTodoManager(
            storage_file=self.storage_file,
            courseworks_client=self.mock_cw,
            workspace_client=self.mock_ws,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_sync_courseworks_items(self):
        count = self.tm.sync_courseworks()
        self.assertGreaterEqual(count, 3)

        active = self.tm.get_active_todos(source=UnifiedTodoManager.SOURCE_COURSEWORKS)
        self.assertGreaterEqual(len(active), 3)

        # Verify task attributes
        t0 = active[0]
        self.assertTrue(t0["id"].startswith("cw_"))
        self.assertIn("COMS", t0["context"] + t0["title"])
        self.assertIn(t0["priority"], [UnifiedTodoManager.PRIORITY_P0, UnifiedTodoManager.PRIORITY_P1])

    def test_sync_gmail_actionable_items(self):
        count = self.tm.sync_gmail()
        self.assertGreaterEqual(count, 2)

        active = self.tm.get_active_todos(source=UnifiedTodoManager.SOURCE_GMAIL)
        self.assertGreaterEqual(len(active), 2)

        # Check recruiter item is P0
        recruiter_tasks = [t for t in active if "Recruiter" in t["title"]]
        self.assertTrue(len(recruiter_tasks) > 0)
        self.assertEqual(recruiter_tasks[0]["priority"], UnifiedTodoManager.PRIORITY_P0)

    def test_complete_task_and_state_preservation(self):
        self.tm.sync_all()
        initial_active = self.tm.get_active_todos()
        self.assertGreaterEqual(len(initial_active), 4)

        # Complete the first task
        first_id = initial_active[0]["id"]
        completed = self.tm.complete_task(first_id)
        self.assertIsNotNone(completed)
        self.assertEqual(completed["status"], UnifiedTodoManager.STATUS_COMPLETED)

        # Active count should decrease by 1
        active_after = self.tm.get_active_todos()
        self.assertEqual(len(active_after), len(initial_active) - 1)

        # Re-syncing should PRESERVE completed state (idempotency)
        self.tm.sync_all()
        active_after_resync = self.tm.get_active_todos()
        self.assertEqual(len(active_after_resync), len(initial_active) - 1)
        self.assertEqual(self.tm._tasks[first_id]["status"], UnifiedTodoManager.STATUS_COMPLETED)

    def test_add_manual_task(self):
        task = self.tm.add_manual_task(
            title="Cancel Google Pro subscription",
            priority=UnifiedTodoManager.PRIORITY_P0,
            notes="Reminder before trial charges card",
        )
        self.assertIn("Cancel Google Pro subscription", task["title"])
        self.assertEqual(task["priority"], UnifiedTodoManager.PRIORITY_P0)
        self.assertEqual(task["source"], UnifiedTodoManager.SOURCE_MANUAL)

        # Check it appears in active todos
        active = self.tm.get_active_todos(priority=UnifiedTodoManager.PRIORITY_P0)
        self.assertTrue(any(t["id"] == task["id"] for t in active))

    def test_format_slack_todo_list_and_briefing(self):
        self.tm.sync_all()
        slack_msg = self.tm.format_slack_todo_list()
        self.assertIn("Argus Unified Intelligent Action Items", slack_msg)
        self.assertIn("P0 CRITICAL", slack_msg)
        self.assertIn("Quick Actions", slack_msg)

        briefing_snip = self.tm.format_briefing_snippet(max_items=3)
        self.assertTrue(len(briefing_snip) > 10)
        self.assertIn("cw_", briefing_snip)

    def test_uncomplete_task(self):
        self.tm.sync_all()
        initial_active = len(self.tm.get_active_todos())
        task_id = self.tm.get_active_todos()[0]["id"]

        # Complete task
        self.tm.complete_task(task_id)
        self.assertEqual(len(self.tm.get_active_todos()), initial_active - 1)
        self.assertEqual(len(self.tm.get_completed_todos()), 1)

        # Uncomplete / mark undone
        reopened = self.tm.uncomplete_task(task_id)
        self.assertIsNotNone(reopened)
        self.assertEqual(reopened["status"], UnifiedTodoManager.STATUS_PENDING)
        self.assertIsNone(reopened["completed_at"])
        self.assertEqual(len(self.tm.get_active_todos()), initial_active)
        self.assertEqual(len(self.tm.get_completed_todos()), 0)


if __name__ == "__main__":
    unittest.main()
