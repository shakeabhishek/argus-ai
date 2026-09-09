import logging
from typing import Optional
from config import config
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.gateway.ui_cards import SlackCardBuilder

logger = logging.getLogger(__name__)


def create_slack_app():
    """Initializes and configures the Slack Bolt application."""
    if not config.SLACK_BOT_TOKEN or not config.SLACK_APP_TOKEN:
        logger.warning(
            "SLACK_BOT_TOKEN or SLACK_APP_TOKEN not provided in .env. "
            "Slack Gateway will run in dry-run / simulation mode."
        )
        return None

    try:
        from slack_bolt import App

        app = App(token=config.SLACK_BOT_TOKEN)
        orchestrator = ChiefOfStaff()

        # Handle mentions in public/private channels
        @app.event("app_mention")
        def handle_app_mention(event, say, client):
            user = event.get("user")
            text = event.get("text", "")
            channel_id = event.get("channel")
            thread_ts = event.get("thread_ts") or event.get("ts")

            # Remove bot mention from text
            clean_text = " ".join([word for word in text.split() if not word.startswith("<@")])

            # Get channel name if available
            channel_name = "general"
            try:
                channel_info = client.conversations_info(channel=channel_id)
                channel_name = channel_info["channel"]["name"]
            except Exception:
                pass

            response = orchestrator.route_by_channel(channel_name, clean_text, context={"user": user, "channel": channel_name})
            say(text=response.get("text", "Task completed."), thread_ts=thread_ts)

        # Handle direct messages (DMs)
        @app.event("message")
        def handle_direct_message(event, say):
            # Ignore bot messages and subtype edits
            if event.get("bot_id") or event.get("subtype"):
                return

            channel_type = event.get("channel_type")
            if channel_type == "im":
                text = event.get("text", "")
                user = event.get("user")
                response = orchestrator.route_by_intent(text, context={"user": user})
                say(text=response.get("text", "Done."))

        # Handle Interactive Button: Approve Outreach
        @app.action("approve_outreach_action")
        def handle_approve_outreach(ack, body, say):
            ack()
            outreach_id = int(body["actions"][0]["value"])
            user = body["user"]["username"]
            orchestrator.career_agent.approve_and_send(outreach_id)
            say(f"✅ Outreach ID `#{outreach_id}` approved by @{user}. Marked as SENT in Excel tracker. Follow-up scheduled.")

        # Handle Interactive Button: Skip Outreach
        @app.action("skip_outreach_action")
        def handle_skip_outreach(ack, body, say):
            ack()
            outreach_id = int(body["actions"][0]["value"])
            orchestrator.career_agent.tracker.update_status(outreach_id, "SKIPPED")
            say(f"❌ Outreach ID `#{outreach_id}` skipped and archived in Excel tracker.")

        # Handle Interactive Button: Edit Draft
        @app.action("edit_outreach_action")
        def handle_edit_outreach(ack, body, say):
            ack()
            outreach_id = int(body["actions"][0]["value"])
            say(f"✏️ Reply in thread with your revisions for Outreach ID `#{outreach_id}`.")

        return app

    except Exception as e:
        logger.error(f"Failed to create Slack app: {e}")
        return None


def start_slack_socket_mode(app):
    """Starts Socket Mode client to listen without port-forwarding."""
    if not app:
        logger.info("Skipping Slack Socket Mode listener (tokens not set).")
        return

    try:
        from slack_bolt.adapter.socket_mode import SocketModeHandler
        handler = SocketModeHandler(app, config.SLACK_APP_TOKEN)
        logger.info("⚡️ Slack Socket Mode gateway connected and listening for events...")
        handler.start()
    except Exception as e:
        logger.error(f"Error starting Socket Mode handler: {e}")
