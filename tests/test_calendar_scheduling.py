import unittest
from src.agents.comms_calendar import CommsCalendarAgent
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.utils.slack_formatter import SlackFormatter

class TestCalendarScheduling(unittest.TestCase):
    def test_calendar_capability_inquiry_detection(self):
        queries = [
            "Can you add calendar entries if I asked you to?",
            "can you add entries to calendar?",
            "Can you schedule events on my calendar?",
            "are you able to add calendar entries",
            "how do I add to calendar",
        ]
        for q in queries:
            self.assertTrue(CommsCalendarAgent.is_calendar_capability_inquiry(q), f"Failed for query: {q}")

    def test_calendar_schedule_request_detection(self):
        queries = [
            "Schedule coffee with Sarah tomorrow at 3pm",
            "Add study session for Tech Ethics on Sunday from 2 to 4pm",
            "Put meeting with Professor Baldenius on Monday at 2pm on my calendar",
            "Schedule dinner at Osteria Morini on Saturday at 7:30pm",
            "Schedule 30-min sync with Alex today at 5pm",
            "Add to calendar: Review robotics paper tomorrow at 11am",
        ]
        for q in queries:
            self.assertTrue(CommsCalendarAgent.is_calendar_schedule_request(q), f"Failed for query: {q}")

    def test_capability_inquiry_not_flagged_as_schedule(self):
        q = "Can you add calendar entries if I asked you to?"
        self.assertFalse(CommsCalendarAgent.is_calendar_schedule_request(q))

    def test_academic_channel_routing_calendar_inquiry(self):
        cos = ChiefOfStaff()
        ctx = {'user': 'U0C09A08U4F', 'user_name': 'Abhishek Pillai', 'channel': 'academic-copilot', 'channel_id': 'C0C0SNS07J5'}
        res = cos.route_by_channel('academic-copilot', 'Can you add calendar entries if I asked you to?', context=ctx)
        self.assertEqual(res.get('agent'), 'CommsCalendarAgent')
        self.assertTrue('Google Calendar Scheduling' in res.get('text') or 'Google Calendar' in res.get('text'))
        self.assertIsNotNone(res.get('blocks'))
        self.assertGreaterEqual(len(res.get('blocks')), 3)

    def test_academic_channel_routing_schedule_request(self):
        from unittest.mock import patch
        cos = ChiefOfStaff()
        ctx = {'user': 'U0C09A08U4F', 'user_name': 'Abhishek Pillai', 'channel': 'academic-copilot', 'channel_id': 'C0C0SNS07J5'}
        with patch('src.services.google_workspace.GoogleWorkspaceClient.create_calendar_event') as mock_create:
            mock_create.return_value = {
                'id': 'test_mock_event_123',
                'summary': 'Coffee with Sarah',
                'htmlLink': 'https://calendar.google.com/calendar/event?eid=mock',
                'calendar_id': 'Argus',
                'status': 'confirmed',
            }
            res = cos.route_by_channel('academic-copilot', 'Schedule coffee with Sarah tomorrow at 3pm', context=ctx)
            self.assertEqual(res.get('agent'), 'CommsCalendarAgent')
            self.assertIn('Scheduled on Google Calendar', res.get('text'))
            self.assertIsNotNone(res.get('blocks'))
            mock_create.assert_called_once()

    def test_slack_formatter_inline_code_protection(self):
        raw = "• *Reminders Configured:* `24 hours` and `3 hours` before each due date"
        formatted = SlackFormatter.format_for_slack(raw)
        self.assertIn("`24 hours`", formatted)
        self.assertIn("`3 hours`", formatted)
        self.assertNotIn("__SLACK_INLINE_CODE", formatted)

if __name__ == '__main__':
    unittest.main()
