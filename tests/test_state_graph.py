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


if __name__ == "__main__":
    unittest.main()
