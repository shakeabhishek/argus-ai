import unittest
from src.agents.ai_radar import AIRadarAgent
from src.agents.career_outreach import CareerOutreachAgent
from src.orchestrator.state_graph import ArgusStateGraph
from src.services.apollo_client import ApolloClient
from src.services.github_scanner import GitHubScanner


class TestSpecialistsDeepDive(unittest.TestCase):
    def setUp(self):
        self.apollo_client = ApolloClient()
        self.career_agent = CareerOutreachAgent(apollo_client=self.apollo_client)
        self.github_scanner = GitHubScanner()
        self.radar_agent = AIRadarAgent(github_scanner=self.github_scanner)

    def test_apollo_lead_generation_and_queueing(self):
        leads = self.apollo_client.search_leads(limit=3)
        self.assertGreaterEqual(len(leads), 3)
        self.assertIn("company", leads[0])
        self.assertIn("role", leads[0])

        # Test queueing into Excel tracker
        queued = self.career_agent.discover_and_queue_leads(count=2)
        self.assertEqual(len(queued), 2)
        self.assertEqual(queued[0]["status"], "DRAFT")
        self.assertTrue(len(queued[0]["draft_message"]) > 20)

        # Test on-demand agent command
        res = self.career_agent.execute("Find fresh engineering leads on Apollo")
        self.assertEqual(res["agent"], "CareerOutreachAgent")
        self.assertIn("Apollo Lead Discovery", res["text"])

    def test_github_release_scanner_and_radar(self):
        releases = self.github_scanner.fetch_latest_releases()
        self.assertGreaterEqual(len(releases), 2)
        repos = [r["repo"] for r in releases]
        self.assertTrue(any("vllm" in r or "triton" in r for r in repos))

        trending = self.github_scanner.fetch_trending_systems_repos(limit=2)
        self.assertGreaterEqual(len(trending), 1)

        # Test on-demand agent query
        res = self.radar_agent.execute("What are the latest vllm framework releases on github?")
        self.assertEqual(res["agent"], "AIRadarAgent")
        self.assertIn("AI Systems Releases", res["text"])

        # Test morning briefing synthesis
        briefing = self.radar_agent.generate_morning_briefing()
        self.assertIn("AI Knowledge Radar Briefing", briefing)
        self.assertIn("Framework Releases", briefing)

    def test_stategraph_deepdive_routing(self):
        graph = ArgusStateGraph()

        state_apollo = graph.run("Find leads on Apollo for VP of Infra")
        self.assertEqual(state_apollo.active_domain, "career_outreach")
        self.assertEqual(state_apollo.status, "completed")

        state_gh = graph.run("Check GitHub release notes for vLLM and Triton")
        self.assertEqual(state_gh.active_domain, "ai_radar")
        self.assertEqual(state_gh.status, "completed")


if __name__ == "__main__":
    unittest.main()
