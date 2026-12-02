import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from src.memory.channel_registry import ChannelRegistry
from src.memory.auto_learning import AutoLearningEngine
from src.memory.learnings_manager import LearningsManager
from src.memory.daily_logger import DailyLogManager
from src.orchestrator.chief_of_staff import ChiefOfStaff


class TestAutoLearningAndChannels(unittest.TestCase):

    def setUp(self):
        self.tmp_dir = BASE_DIR / "data" / "test_scratch"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        
        self.channel_map_path = self.tmp_dir / "test_channel_map.json"
        self.learnings_json = self.tmp_dir / "test_learnings.json"
        self.learnings_md = self.tmp_dir / "test_LEARNINGS.md"
        self.daily_log_dir = self.tmp_dir / "test_logs"
        
        self.registry = ChannelRegistry(map_path=self.channel_map_path)
        self.learnings = LearningsManager(json_path=self.learnings_json, md_path=self.learnings_md)
        self.logger = DailyLogManager(logs_dir=self.daily_log_dir)
        self.auto_engine = AutoLearningEngine(
            learnings_manager=self.learnings,
            daily_logger=self.logger,
            channel_registry=self.registry,
        )

    def tearDown(self):
        import shutil
        if self.tmp_dir.exists():
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_channel_registry_mapping_and_resolve(self):
        # 1. Register a Slack channel ID
        self.registry.register_channel_id("C08D64Y705P", "ai-radar")
        
        # 2. Resolve it
        resolved = self.registry.resolve_channel_name("C08D64Y705P")
        self.assertEqual(resolved, "ai-radar")
        
        # 3. Retrieve channel info
        info = self.registry.get_channel_info(resolved)
        self.assertIsNotNone(info)
        self.assertEqual(info["agent"], "AIRadarAgent")
        self.assertIn("arXiv", info["description"])

    def test_auto_learning_channel_identity(self):
        # User says: "Hey Argus, this channel is for ai radar research"
        res = self.auto_engine.inspect_and_learn(
            user_message="Hey Argus, this channel is for ai radar research papers",
            user_name="Abhishek",
            channel_id="C_RADAR_123",
        )
        self.assertTrue(res["learned"])
        self.assertEqual(res["channel"], "ai-radar")
        
        # Verify it persisted in ChannelRegistry
        resolved = self.registry.resolve_channel_name("C_RADAR_123")
        self.assertEqual(resolved, "ai-radar")

    def test_auto_learning_operational_rule_without_command(self):
        initial_count = len(self.learnings.list_rules())
        
        # User corrects Argus naturally without saying 'rule:'
        user_feedback = "Never use markdown headers in slack messages, always format with bullet points"
        res = self.auto_engine.inspect_and_learn(
            user_message=user_feedback,
            user_name="Abhishek Pillai",
            channel="ai-radar",
        )
        
        self.assertTrue(res["learned"])
        self.assertIn("auto-learned", res["notice"].lower())
        
        # Verify rule was added to LearningsManager
        new_rules = self.learnings.list_rules()
        self.assertEqual(len(new_rules), initial_count + 1)
        self.assertTrue(self.learnings_md.exists())

    def test_chief_of_staff_auto_learning_integration(self):
        cos = ChiefOfStaff(
            learnings=self.learnings,
            daily_logger=self.logger,
        )
        cos.channel_registry = self.registry
        cos.auto_learning = self.auto_engine

        # Teach channel ID mapping via conversational mention
        res1 = cos.route_by_channel(
            channel_name="general",
            message="Argus, this channel is for ai radar research",
            context={"channel_id": "C_AUTO_RADAR", "user": "U_TEST", "user_name": "Abhishek"},
        )
        self.assertIn("ai-radar", res1.get("text", "").lower())

        # Next message in same channel ID automatically routes to AIRadarAgent!
        res2 = cos.route_by_channel(
            channel_name="general",  # Slack gives 'general' because of missing scope
            message="What is this channel?",
            context={"channel_id": "C_AUTO_RADAR", "user": "U_TEST", "user_name": "Abhishek"},
        )
        # Because C_AUTO_RADAR was learned as ai-radar, it now identifies as ai radar!
        self.assertTrue("ai radar" in res2.get("text", "").lower() or "ai-radar" in res2.get("text", "").lower())


if __name__ == "__main__":
    unittest.main()
