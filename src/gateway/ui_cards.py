from typing import Any, Dict, List


class SlackCardBuilder:
    """Builds interactive Slack Block Kit message payloads."""

    @staticmethod
    def build_outreach_approval_card(
        outreach_id: int,
        name: str,
        company: str,
        role: str,
        email: str,
        draft_message: str,
        linkedin_url: str = "",
    ) -> List[Dict[str, Any]]:
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "🎯 Cold Outreach Approval Required",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Target:*\n{name}"},
                    {"type": "mrkdwn", "text": f"*Role & Company:*\n{role} @ {company}"},
                    {"type": "mrkdwn", "text": f"*Email:*\n{email or 'N/A'}"},
                    {"type": "mrkdwn", "text": f"*LinkedIn:*\n<{linkedin_url}|View Profile>" if linkedin_url else "*LinkedIn:*\nN/A"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Draft Message:*\n```{draft_message}```",
                },
            },
            {
                "type": "actions",
                "block_id": f"outreach_actions_{outreach_id}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "✅ Approve & Send", "emoji": True},
                        "style": "primary",
                        "value": str(outreach_id),
                        "action_id": "approve_outreach_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "✏️ Edit Draft", "emoji": True},
                        "value": str(outreach_id),
                        "action_id": "edit_outreach_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "❌ Skip", "emoji": True},
                        "style": "danger",
                        "value": str(outreach_id),
                        "action_id": "skip_outreach_action",
                    },
                ],
            },
            {"type": "divider"},
        ]
        return blocks

    @staticmethod
    def build_morning_briefing_card(briefing: Dict[str, Any]) -> List[Dict[str, Any]]:
        agenda_items = briefing.get("agenda", [])
        deadlines = briefing.get("deadlines", [])
        radar_text = briefing.get("radar", "No updates")

        agenda_text = "\n".join([f"• *{a['time']}*: {a['title']}" for a in agenda_items]) or "No scheduled events."
        deadline_text = "\n".join([f"• *{d['course']}*: {d['item']} (Due: {d['due']})" for d in deadlines]) or "No upcoming deadlines."

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "☀️ Daily Morning Briefing", "emoji": True},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*📅 Today's Agenda:*\n{agenda_text}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*📚 Academic Deadlines:*\n{deadline_text}"},
            },
            {"type": "divider"},
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*📡 AI Knowledge Radar:*\n{radar_text}"},
            },
        ]
        return blocks

    @staticmethod
    def build_linkedin_suggestion_card(suggestion: Dict[str, Any]) -> List[Dict[str, Any]]:
        topic = suggestion.get("topic", "AI Systems")
        draft = suggestion.get("draft", "")
        visual = suggestion.get("visual_recommendation", "")

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"🚀 LinkedIn Post Idea: {topic}", "emoji": True},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Draft Content:*\n{draft}"},
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"🖼️ *Visual Suggestion:* {visual}"}
                ],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "✅ Schedule Post", "emoji": True},
                        "style": "primary",
                        "action_id": "schedule_linkedin_action",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "🔄 Another Angle", "emoji": True},
                        "action_id": "reroll_linkedin_action",
                    },
                ],
            },
        ]
        return blocks
