import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import unittest
from src.orchestrator.state_graph import ArgusStateGraph, ArgusState


class TestArgusStateGraph(unittest.TestCase):

    def setUp(self):
        self.graph = ArgusStateGraph()

    def test_end_to_end_radar_flow(self):
        # 1. Run standard AI Radar query
        state = self.graph.run(
            user_query="What are the latest arXiv papers in distributed systems?",
            channel="ai-radar",
        )
        self.assertEqual(state.active_domain, "ai_radar")
        self.assertEqual(state.status, "completed")
        self.assertIsNotNone(state.agent_output)

    def test_human_approval_interrupt_and_resume(self):
        # 1. Run a flow that triggers cold outreach drafting (high-stakes action)
        state = self.graph.run(
            user_query="Draft cold outreach to VP of AI Infra at Scale AI",
            channel="career-outreach",
        )
        # Should be interrupted for human approval
        self.assertEqual(state.active_domain, "career_outreach")
        self.assertEqual(state.status, "interrupted_for_approval")
        self.assertEqual(state.approval_status, "PENDING")
        self.assertIsNotNone(state.pending_action)

        session_id = state.session_id

        # 2. Simulate User clicking [Approve] in Slack 3 hours later
        resumed_state = self.graph.resume_after_approval(session_id, action="approve")
        self.assertIsNotNone(resumed_state)
        self.assertEqual(resumed_state.status, "completed")
        self.assertEqual(resumed_state.approval_status, "APPROVED")

    def test_crash_recovery_across_instances(self):
        """Tests that an interrupted run survives a simulated process crash/restart
        and can be rehydrated and completed by a fresh ArgusStateGraph instance."""
        import tempfile
        from unittest.mock import patch, MagicMock

        with tempfile.TemporaryDirectory() as tmpdir:
            test_db = Path(tmpdir) / "argus_crash_test.db"

            # 1. Process 1: Start graph and hit human-in-the-loop interrupt
            graph1 = ArgusStateGraph(db_path=test_db)
            mock_draft = {
                "id": 999,
                "name": "Alex Smith",
                "company": "Scale AI",
                "role": "Head of AI Infra",
                "status": "DRAFT",
                "draft_message": "Hi Alex, love the vLLM work at Scale AI.",
                "created_at": "2026-09-11T12:00:00",
            }
            with patch.object(graph1.orchestrator.career_agent, "draft_outreach", return_value=mock_draft):
                state1 = graph1.run(
                    user_query="Draft cold outreach to Alex Smith at Scale AI",
                    channel="career-outreach",
                )

            self.assertEqual(state1.status, "interrupted_for_approval")
            self.assertEqual(state1.approval_status, "PENDING")
            session_id = state1.session_id

            # 2. Simulate crash / container termination: close process 1 connection
            graph1.checkpointer.close()
            del graph1

            # 3. Process 2: Fresh container/process bootup against the same SQLite database
            graph2 = ArgusStateGraph(db_path=test_db)

            # Bootup scan must detect the interrupted thread from prior session
            interrupted_threads = graph2.recover_interrupted_runs_on_boot()
            self.assertIn(session_id, interrupted_threads)

            # Check snapshot rehydration
            rehydrated = graph2.get_run_state(session_id)
            self.assertIsNotNone(rehydrated)
            self.assertEqual(rehydrated.pending_action.get("id"), 999)
            self.assertEqual(rehydrated.approval_status, "PENDING")

            # 4. Resume execution in Process 2 with human approval
            with patch.object(graph2.orchestrator.career_agent, "approve_and_send") as mock_send, \
                 patch.object(graph2.vector_store, "index_document") as mock_idx:
                resumed = graph2.resume_after_approval(session_id, action="approve")

            self.assertIsNotNone(resumed)
            self.assertEqual(resumed.status, "completed")
            self.assertEqual(resumed.approval_status, "APPROVED")
            mock_send.assert_called_once_with(999)
            mock_idx.assert_called_once()

            # Verify no longer interrupted
            self.assertNotIn(session_id, graph2.list_interrupted_runs())
            graph2.checkpointer.close()


if __name__ == "__main__":
    unittest.main()
