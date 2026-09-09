import sys
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import unittest
from src.storage.excel_tracker import ExcelCareerTracker
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.gateway.ui_cards import SlackCardBuilder


class TestSwarmSystem(unittest.TestCase):

    def setUp(self):
        self.test_excel_path = BASE_DIR / "data" / "test_tracker.xlsx"
        if self.test_excel_path.exists():
            self.test_excel_path.unlink()
        self.tracker = ExcelCareerTracker(self.test_excel_path)
        self.orchestrator = ChiefOfStaff()

    def tearDown(self):
        if self.test_excel_path.exists():
            self.test_excel_path.unlink()

    def test_excel_tracker_lifecycle(self):
        # 1. Add outreach
        outreach_id = self.tracker.add_outreach(
            name="Alex Chen",
            company="Scale AI",
            role="VP Infrastructure",
            email="alex@scale.com",
            linkedin_url="https://linkedin.com/in/alexchen",
            draft_message="Hi Alex, loved your talk on continuous batching.",
            notes="Targeting AI Systems Engineer role",
        )
        self.assertEqual(outreach_id, 1)

        # 2. Verify row retrieved
        record = self.tracker.get_outreach_by_id(1)
        self.assertIsNotNone(record)
        self.assertEqual(record["Target Name"], "Alex Chen")
        self.assertEqual(record["Status"], ExcelCareerTracker.STATUS_DRAFT)

        # 3. Update status to SENT
        success = self.tracker.update_status(1, ExcelCareerTracker.STATUS_SENT)
        self.assertTrue(success)

        record_sent = self.tracker.get_outreach_by_id(1)
        self.assertEqual(record_sent["Status"], ExcelCareerTracker.STATUS_SENT)
        self.assertIsNotNone(record_sent["Date Sent"])
        self.assertIsNotNone(record_sent["Follow-up Due"])

        # 4. Check stats
        stats = self.tracker.get_summary_stats()
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["sent"], 1)

    def test_orchestrator_channel_routing(self):
        # Test routing to AI Radar
        res_radar = self.orchestrator.route_by_channel("ai-radar", "what papers came out today?")
        self.assertEqual(res_radar["agent"], "AIRadarAgent")

        # Test routing to Career
        res_career = self.orchestrator.route_by_channel("career-outreach", "draft outreach to Sam")
        self.assertEqual(res_career["agent"], "CareerOutreachAgent")

        # Test routing to Academic
        res_academic = self.orchestrator.route_by_channel("academic-copilot", "when is my lab due?")
        self.assertEqual(res_academic["agent"], "AcademicAgent")

        # Test routing to Calendar
        res_comms = self.orchestrator.route_by_channel("calendar-inbox", "what is my schedule?")
        self.assertEqual(res_comms["agent"], "CommsCalendarAgent")

        # Test routing to LinkedIn
        res_linkedin = self.orchestrator.route_by_channel("linkedin-content", "give me a post idea")
        self.assertEqual(res_linkedin["agent"], "LinkedInContentAgent")

    def test_orchestrator_intent_routing(self):
        res_project = self.orchestrator.route_by_intent("I want to build a Triton kernel project for my portfolio")
        self.assertEqual(res_project["agent"], "ProjectMentorAgent")

    def test_card_builder(self):
        blocks = SlackCardBuilder.build_outreach_approval_card(
            outreach_id=1,
            name="John Doe",
            company="Modal",
            role="Founding Infra Engineer",
            email="john@modal.com",
            draft_message="Hello John...",
        )
        self.assertTrue(any(b.get("type") == "actions" for b in blocks))
        self.assertTrue(any("Approve & Send" in str(b) for b in blocks))

    def test_vector_store_indexing_and_search(self):
        from src.memory.vector_store import ArgusVectorStore
        vs = ArgusVectorStore()
        # Test document indexing
        success = vs.index_document(
            doc_id="test-doc-123",
            title="FlashAttention-3 Implementation Notes",
            text="FlashAttention-3 leverages asynchronous WGMMA instructions on Hopper H100 GPUs.",
            domain="research_paper",
        )
        self.assertTrue(success)
        self.assertTrue(vs.document_exists("test-doc-123"))

        # Test semantic search
        results = vs.search("Hopper GPU attention", domain="research_paper", limit=3)
        self.assertGreater(len(results), 0)


if __name__ == "__main__":
    unittest.main()

