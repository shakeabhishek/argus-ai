import argparse
import logging
import sys
from config import config
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.gateway.slack_app import create_slack_app, start_slack_socket_mode
from src.scheduler.cron_runner import SwarmScheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("SwarmMain")


def run_interactive_cli(orchestrator: ChiefOfStaff):
    """Fallback interactive terminal loop to test the swarm directly without Slack."""
    print("\n" + "=" * 60)
    print("👁️⚡️ ARGUS: THE ALL-SEEING AI CONTROL CENTER")
    print("=" * 60)
    print("Type your request or mention an agent domain.")

    print("Examples:")
    print("  - 'radar: what are the latest advances in speculative decoding?'")
    print("  - 'career: draft outreach to John Doe, VP Infra at Scale AI'")
    print("  - 'project: suggest projects for LLM inference optimization'")
    print("  - 'academic: check upcoming deadlines'")
    print("  - 'briefing: run morning briefing'")
    print("  - 'exit' or 'quit' to end session.")
    print("=" * 60 + "\n")

    while True:
        try:
            user_input = input("You > ").strip()
            if not user_input:
                continue
            if user_input.lower() in ["exit", "quit"]:
                print("👋 Shutting down Swarm. Goodbye!")
                break

            if user_input.lower() == "briefing":
                briefing = orchestrator.generate_full_morning_briefing()
                print("\n☀️ FULL MORNING BRIEFING:")
                print(f"📡 AI Radar:\n{briefing['radar']}\n")
                print("📅 Agenda:")
                for item in briefing["agenda"]:
                    print(f"  • {item['time']}: {item['title']}")
                print("\n📚 Deadlines:")
                for d in briefing["deadlines"]:
                    print(f"  • {d['course']}: {d['item']} ({d['due']})")
                print(f"\n🎯 Pipeline Stats: {briefing['pipeline']}")
                print("-" * 60)
                continue

            response = orchestrator.route_by_intent(user_input)
            agent_name = response.get("agent", "Agent")
            text = response.get("text", "")
            print(f"\n[{agent_name}] >\n{text}\n")
            print("-" * 60)

        except (KeyboardInterrupt, EOFError):
            print("\n👋 Session interrupted. Exiting.")
            break


def main():
    parser = argparse.ArgumentParser(description="Multi-Agent Swarm Gateway")
    parser.add_argument("--cli", action="store_true", help="Force interactive CLI mode instead of Slack gateway")
    args = parser.parse_args()

    logger.info("Initializing Agent Swarm...")
    orchestrator = ChiefOfStaff()

    # Check if Slack tokens are set and CLI mode is not forced
    has_slack_creds = bool(config.SLACK_BOT_TOKEN and config.SLACK_APP_TOKEN and not config.SLACK_BOT_TOKEN.startswith("xoxb-your"))

    if not has_slack_creds or args.cli:
        if not has_slack_creds and not args.cli:
            logger.info("Slack tokens not configured in .env. Starting in Interactive Terminal Mode.")
        run_interactive_cli(orchestrator)
        return

    # Start Slack Socket Mode & Scheduler
    slack_app = create_slack_app()
    scheduler = SwarmScheduler(orchestrator, slack_app)
    scheduler.start()

    try:
        logger.info("Starting Slack Socket Mode gateway...")
        start_slack_socket_mode(slack_app)
    except KeyboardInterrupt:
        logger.info("Shutting down scheduler...")
        scheduler.shutdown()
        sys.exit(0)


if __name__ == "__main__":
    main()
