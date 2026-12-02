import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from src.agents.academic import AcademicAgent
from src.memory.vector_store import ArgusVectorStore
from src.orchestrator.state_graph import ArgusStateGraph
from src.services.academic_ingestor import AcademicIngestor
from src.services.courseworks_client import CourseWorksClient
from src.services.google_workspace import GoogleWorkspaceClient


class TestAcademicCopilot(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.collection_name = f"test_acad_{uuid.uuid4().hex[:8]}"
        self.vector_store = ArgusVectorStore(collection_name=self.collection_name)
        self.courseworks_client = CourseWorksClient(docs_dir=self.temp_dir, mock_mode=True)
        self.ingestor = AcademicIngestor(
            vector_store=self.vector_store,
            docs_dir=self.temp_dir,
            state_file=self.temp_dir / "ingest_state.json",
        )
        self.workspace_client = GoogleWorkspaceClient(
            credentials_file=self.temp_dir / "cred.json",
            token_file=self.temp_dir / "token.json",
            synced_events_file=self.temp_dir / "synced_events.json",
        )
        self.agent = AcademicAgent(
            vector_store=self.vector_store,
            courseworks_client=self.courseworks_client,
            ingestor=self.ingestor,
            workspace_client=self.workspace_client,
        )

    def tearDown(self):
        self.vector_store.delete_collection()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_courseworks_client_deadlines_and_sync(self):
        self.assertEqual(self.courseworks_client.base_url, "https://courseworks2.columbia.edu")
        courses = self.courseworks_client.get_active_courses()
        self.assertGreaterEqual(len(courses), 2)
        self.assertTrue(any("COMS" in c["name"] for c in courses))

        items = self.courseworks_client.get_upcoming_items()
        self.assertGreaterEqual(len(items), 3)
        categories = [it["category"] for it in items]
        self.assertIn("ASSIGNMENT", categories)
        self.assertIn("READING", categories)
        self.assertIn("QUIZ", categories)

        deadlines = self.courseworks_client.get_upcoming_deadlines()
        self.assertGreaterEqual(len(deadlines), 2)
        self.assertIn(deadlines[0]["urgency"], ["CRITICAL", "WARNING", "UPCOMING", "OVERDUE"])
        self.assertTrue(any("FlashAttention" in d["item"] or "Page Table" in d["item"] for d in deadlines))

        # Sync materials into temp dir
        sync_res = self.courseworks_client.sync_course_materials()
        self.assertEqual(sync_res["status"], "success")
        self.assertGreaterEqual(sync_res["files_synced"], 2)

    def test_academic_ingestor_incremental_and_rerank(self):
        # Seed materials via client
        self.courseworks_client.sync_course_materials()

        # Ingest into Qdrant first time
        ingest_res1 = self.ingestor.scan_and_ingest()
        self.assertEqual(ingest_res1["status"], "success")
        self.assertGreaterEqual(ingest_res1["files_scanned"], 2)
        self.assertGreaterEqual(ingest_res1["new_chunks_indexed"], 2)

        # Second ingest without changes must be 100% incremental (0 new chunks!)
        ingest_res2 = self.ingestor.scan_and_ingest()
        self.assertEqual(ingest_res2["status"], "success")
        self.assertGreaterEqual(ingest_res2["files_skipped_unchanged"], 2)
        self.assertEqual(ingest_res2["new_chunks_indexed"], 0)

        # Test hybrid semantic + lexical reranking
        results = self.ingestor.search_academic("Explain slide 14 of lecture 3 on FlashAttention online softmax", limit=3)
        self.assertTrue(len(results) > 0)
        top = results[0]
        self.assertIn("COMS", top["course"])
        self.assertIn("Slide", top["page"])
        self.assertIn("citation", top)
        self.assertIn("rerank_score", top)
        self.assertIn("lexical_score", top)
        self.assertGreater(top["rerank_score"], 0.0)

    def test_academic_agent_qa_deadlines_and_calendar_sync(self):
        # Seed materials so vector search has documents
        self.courseworks_client.sync_course_materials()
        self.ingestor.scan_and_ingest(force_reindex=True)

        # 1. Ask grounded question
        res = self.agent.execute("Explain slide 14 of lecture 3 on FlashAttention-2 invariants")
        self.assertEqual(res["agent"], "AcademicAgent")
        self.assertTrue(any(w in res["text"] for w in ["Citation", "Slide", "COMS 6998"]))
        self.assertTrue(len(res.get("citations", [])) > 0)

        # 2. Ask for deadlines
        deadline_res = self.agent.execute("What are my upcoming CourseWorks homework deadlines?")
        self.assertEqual(deadline_res["agent"], "AcademicAgent")
        self.assertIn("CourseWorks Milestone Tracker", deadline_res["text"])

        # 3. Calendar auto-sync
        cal_res = self.agent.execute("Sync my upcoming coursework deadlines, readings, and quizzes to my calendar")
        self.assertEqual(cal_res["agent"], "AcademicAgent")
        self.assertIn("Google Calendar CourseWorks Auto-Sync Complete!", cal_res["text"])
        self.assertGreaterEqual(cal_res["sync_details"]["events_created"], 2)

    def test_stategraph_courseworks_e2e(self):
        graph = ArgusStateGraph()
        state = graph.run("Check my courseworks deadlines for this week")
        self.assertEqual(state.active_domain, "academic")
        self.assertEqual(state.status, "completed")
        self.assertIn("AcademicAgent", str(state.agent_output))


if __name__ == "__main__":
    unittest.main()
