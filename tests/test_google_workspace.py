import unittest
from src.agents.comms_calendar import CommsCalendarAgent
from src.orchestrator.state_graph import ArgusStateGraph
from src.services.google_workspace import GoogleWorkspaceClient


class TestGoogleWorkspace(unittest.TestCase):
    def setUp(self):
        self.client = GoogleWorkspaceClient(mock_mode=True)
        self.agent = CommsCalendarAgent(workspace_client=self.client)

    def test_calendar_events_and_turnaround_analysis(self):
        events = self.client.get_todays_calendar_events()
        self.assertGreaterEqual(len(events), 2)
        self.assertIn("Lecture", events[0]["title"])

        # Check turnaround and conflict analysis
        analysis = self.client.analyze_calendar_schedule(events)
        self.assertIn("tight_turnarounds", analysis)
        self.assertIn("conflicts", analysis)
        self.assertTrue(analysis["has_tight_buffers"])

    def test_gmail_inbox_triage_and_classification(self):
        triage = self.client.triage_inbox()
        self.assertGreaterEqual(triage["total_unread"], 3)
        self.assertGreaterEqual(triage["priority_count"], 2)
        self.assertGreaterEqual(triage["muted_count"], 1)

        # Verify professor and recruiter categorization
        categories = [m["category"] for m in triage["priority"]]
        self.assertIn("ACADEMIC_HIGH_PRIORITY", categories)
        self.assertIn("CAREER_HIGH_PRIORITY", categories)

        # Verify suggested replies exist for priority items
        for p in triage["priority"]:
            self.assertTrue(len(p.get("suggested_reply", "")) > 10)

    def test_mark_email_as_read(self):
        res = self.client.mark_email_as_read("email_201")
        self.assertTrue(res)

        batch_res = self.client.mark_emails_as_read(["email_201", "email_203"])
        self.assertEqual(batch_res["marked_count"], 2)

    def test_comms_agent_mark_read_flows(self):
        # 1. Mark specific email read
        res = self.agent.execute("mark email email_201 as read")
        self.assertEqual(res["status"], "success")
        self.assertIn("marked as read", res["text"])

        # 2. Mark processed / muted read
        res2 = self.agent.execute("mark processed emails as read")
        self.assertEqual(res2["status"], "success")
        self.assertIn("marked", res2["text"])

    def test_comms_agent_execution_flows(self):
        # 1. Inbox Triage request
        inbox_res = self.agent.execute("Triage my unread Gmail messages")
        self.assertEqual(inbox_res["agent"], "CommsCalendarAgent")
        self.assertIn("Priority Inbox Triage", inbox_res["text"])
        self.assertIn("HIGH-PRIORITY", inbox_res["text"])

        # 2. Calendar Schedule request
        cal_res = self.agent.execute("Show my calendar agenda for today")
        self.assertEqual(cal_res["agent"], "CommsCalendarAgent")
        self.assertIn("Calendar Agenda", cal_res["text"])
        self.assertIn("TIGHT TURNAROUND", cal_res["text"])

        # 3. Draft Reply request
        draft_res = self.agent.execute("Draft a reply accepting the recruiter screen")
        self.assertEqual(draft_res["agent"], "CommsCalendarAgent")
        self.assertIn("Draft reply prepared", draft_res["text"])

    def test_calendar_event_creation_and_sync(self):
        # 1. Test single event creation
        ev = self.client.create_calendar_event(
            summary="📝 Test Due: Homework 1",
            start_time="2026-09-15T18:00:00Z",
            end_time="2026-09-15T19:00:00Z",
            description="Test assignment event",
        )
        self.assertIn(ev["status"], ["created", "exists"])

        # 2. Test batch sync from CourseWorks items
        items = [
            {
                "id": "test_cw_1",
                "title": "Lab 2 Kernel Optimization",
                "course": "COMS 6998",
                "category": "ASSIGNMENT",
                "due_at": "2026-09-18T23:59:00Z",
                "points_possible": 100,
                "url": "https://courseworks2.columbia.edu/test",
            },
            {
                "id": "test_cw_2",
                "title": "Required Reading: Chapter 4",
                "course": "EMBA FP&A",
                "category": "READING",
                "due_at": "2026-09-19T18:00:00Z",
                "points_possible": 0,
            },
            {
                "id": "test_cw_3",
                "title": "Pre-Class Survey",
                "course": "Corporate Innovator",
                "category": "QUIZ",
                "due_at": "2026-09-20T12:00:00Z",
                "points_possible": 5,
            },
        ]
        sync_res = self.client.sync_courseworks_items_to_calendar(items)
        self.assertEqual(sync_res["status"], "success")
        self.assertEqual(sync_res["total_items"], 3)
        self.assertEqual(sync_res["events_created"] + sync_res["events_already_existed"], 3)

        # 3. Test sending an email
        send_res = self.client.send_email(
            to="test_professor@columbia.edu",
            subject="Question on Lab 2",
            body="Hello Professor, here is my clarification question.",
        )
        self.assertIn(send_res["status"], ["sent", "simulated_sent"])
        self.assertEqual(send_res["to"], "test_professor@columbia.edu")

    def test_stategraph_comms_routing(self):
        graph = ArgusStateGraph()

        state_email = graph.run("Check my gmail for urgent messages")
        self.assertEqual(state_email.active_domain, "comms_calendar")
        self.assertEqual(state_email.status, "completed")

        state_cal = graph.run("Check my calendar for meeting conflicts today")
        self.assertEqual(state_cal.active_domain, "comms_calendar")
        self.assertEqual(state_cal.status, "completed")


if __name__ == "__main__":
    unittest.main()
