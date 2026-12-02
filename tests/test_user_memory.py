import unittest
from pathlib import Path
from src.memory.user_memory import UserMemoryStore


class TestUserMemory(unittest.TestCase):
    def setUp(self):
        self.test_path = Path("data/test_user_profiles.json")
        if self.test_path.exists():
            self.test_path.unlink()
        self.store = UserMemoryStore(profiles_path=self.test_path)

    def tearDown(self):
        if self.test_path.exists():
            self.test_path.unlink()

    def test_user_creation_and_isolation(self):
        # User 1: Abhishek
        u1 = self.store.get_or_create_user("U12345", name="Abhishek Pillai", username="abhishek")
        self.assertEqual(u1["name"], "Abhishek Pillai")
        self.assertTrue(len(u1["facts"]) > 0)  # Has owner seed facts

        # User 2: Sarah
        u2 = self.store.get_or_create_user("U67890", name="Sarah Chen", username="sarah")
        self.assertEqual(u2["name"], "Sarah Chen")
        self.assertEqual(len(u2["facts"]), 0)  # Clean state

        # Add facts to Sarah
        self.store.add_fact("U67890", "Working on distributed training with Megatron-LM")
        self.assertIn("Working on distributed training with Megatron-LM", self.store.profiles["U67890"]["facts"])

        # Ensure Abhishek does not have Sarah's fact
        self.assertNotIn("Working on distributed training with Megatron-LM", self.store.profiles["U12345"]["facts"])

    def test_fact_extraction(self):
        u_id = "U_NEW_GUEST"
        self.store.get_or_create_user(u_id)

        # Extraction from natural language
        self.store.extract_facts_from_message(u_id, "Remember that I am preparing for an AI infra interview at Modal next week.")
        self.assertTrue(any("Modal" in f for f in self.store.profiles[u_id]["facts"]))

        # Work extraction
        self.store.extract_facts_from_message(u_id, "I focus on CUDA shared memory bank conflicts and kernel profiling.")
        self.assertTrue(any("CUDA shared memory" in f for f in self.store.profiles[u_id]["facts"]))

    def test_context_generation(self):
        u_id = "U999"
        self.store.get_or_create_user(u_id, name="David")
        self.store.add_fact(u_id, "Enrolled in distributed systems course")

        ctx = self.store.get_user_context(u_id, query="How do I optimize CUDA?")
        self.assertIn("David", ctx)
        self.assertIn("Enrolled in distributed systems course", ctx)
        self.assertIn("U999", ctx)


if __name__ == "__main__":
    unittest.main()
