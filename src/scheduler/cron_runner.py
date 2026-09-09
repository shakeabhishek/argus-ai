import logging
from typing import Optional
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.gateway.ui_cards import SlackCardBuilder

logger = logging.getLogger(__name__)


class SwarmScheduler:
    """Manages proactive recurring cron jobs for morning briefings and deadline checks."""

    def __init__(self, orchestrator: ChiefOfStaff, slack_app=None):
        self.orchestrator = orchestrator
        self.slack_app = slack_app
        self._scheduler = None
        self._init_scheduler()

    def _init_scheduler(self):
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
            self._scheduler = BackgroundScheduler()

            # 1. Daily Morning Briefing at 8:00 AM
            self._scheduler.add_job(
                self.trigger_morning_briefing,
                "cron",
                hour=8,
                minute=0,
                id="daily_morning_briefing",
            )

            # 2. Daily Afternoon Follow-up & Deadline Scan at 3:00 PM
            self._scheduler.add_job(
                self.trigger_deadline_scan,
                "cron",
                hour=15,
                minute=0,
                id="afternoon_deadline_scan",
            )

            # 3. Bi-weekly LinkedIn Post Suggestion (Tues & Thurs at 9:30 AM)
            self._scheduler.add_job(
                self.trigger_linkedin_suggestion,
                "cron",
                day_of_week="tue,thu",
                hour=9,
                minute=30,
                id="biweekly_linkedin_post",
            )

            logger.info("Cron scheduler configured with 3 scheduled swarm jobs.")

        except Exception as e:
            logger.warning(f"Failed to initialize BackgroundScheduler: {e}")

    def trigger_morning_briefing(self):
        logger.info("⏰ Triggering scheduled Morning Briefing...")
        briefing = self.orchestrator.generate_full_morning_briefing()
        blocks = SlackCardBuilder.build_morning_briefing_card(briefing)

        if self.slack_app:
            try:
                # Post to ai-radar or general channel
                self.slack_app.client.chat_postMessage(
                    channel="ai-radar",
                    blocks=blocks,
                    text="☀️ Daily Morning Briefing",
                )
            except Exception as e:
                logger.error(f"Failed to deliver scheduled briefing to Slack: {e}")
        else:
            logger.info(f"Morning Briefing summary generated successfully: {briefing.get('radar')[:100]}...")

    def trigger_deadline_scan(self):
        logger.info("⏰ Scanning academic deadlines & outreach follow-ups...")
        followups = self.orchestrator.career_agent.tracker.get_pending_followups()
        if followups:
            logger.info(f"Found {len(followups)} cold outreach follow-ups due today!")

    def trigger_linkedin_suggestion(self):
        logger.info("⏰ Generating scheduled LinkedIn post suggestion...")
        post = self.orchestrator.linkedin_agent.suggest_post()
        blocks = SlackCardBuilder.build_linkedin_suggestion_card(post)
        if self.slack_app:
            try:
                self.slack_app.client.chat_postMessage(
                    channel="linkedin-content",
                    blocks=blocks,
                    text="🚀 New LinkedIn Post Suggestion",
                )
            except Exception as e:
                logger.error(f"Failed to deliver LinkedIn suggestion to Slack: {e}")

    def start(self):
        if self._scheduler and not self._scheduler.running:
            self._scheduler.start()
            logger.info("⏰ Swarm background cron scheduler running.")

    def shutdown(self):
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown()
            logger.info("⏰ Swarm background cron scheduler stopped.")
