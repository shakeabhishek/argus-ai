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


from src.orchestrator.state_graph import ArgusStateGraph


def run_interactive_cli(graph: ArgusStateGraph):
    """Interactive terminal loop running through the Argus StateGraph with memory & approval."""
    print("\n" + "=" * 60)
    print("👁️⚡️ ARGUS: THE ALL-SEEING AI CONTROL CENTER")
    print("=" * 60)
    print("Type your request or mention an agent domain.")
    print("Examples:")
    print("  - 'radar: what are the latest papers on KV cache?'")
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
                print("👋 Shutting down Argus. Goodbye!")
                break

            if user_input.lower() == "briefing":
                briefing = graph.orchestrator.generate_full_morning_briefing()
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

            # Run query through StateGraph
            state = graph.run(user_input)
            output = state.agent_output
            text = output.get("text", "")
            print(f"\n[Argus :: {state.active_domain}] >\n{text}\n")

            # Check if interrupted for human approval
            if state.status == "interrupted_for_approval" and state.pending_action:
                print("⚠️ [HUMAN APPROVAL REQUIRED]")
                print(f"Action: Draft cold outreach to {state.pending_action.get('name')} @ {state.pending_action.get('company')}")
                print(f"Draft:\n{state.pending_action.get('draft_message')}\n")
                choice = input("Approve and log to Excel? [y/N] > ").strip().lower()
                action = "approve" if choice in ["y", "yes"] else "skip"
                resumed_state = graph.resume_after_approval(state.session_id, action=action)
                if resumed_state:
                    print(f"✅ Action {resumed_state.approval_status}. Updated Excel tracker and indexed into Qdrant.")

            print("-" * 60)

        except (KeyboardInterrupt, EOFError):
            print("\n👋 Session interrupted. Exiting.")
            break



def main():
    parser = argparse.ArgumentParser(description="Multi-Agent Swarm Gateway")
    parser.add_argument("--cli", action="store_true", help="Force interactive CLI mode instead of Slack gateway")
    args = parser.parse_args()

    logger.info("Initializing Argus AI Control Center...")
    orchestrator = ChiefOfStaff()
    graph = ArgusStateGraph(orchestrator)
    graph.recover_interrupted_runs_on_boot()

    # Start Mission Control Web Dashboard in background (http://localhost:8000)
    try:
        from src.gateway.web_server import start_dashboard_in_background
        web_server = start_dashboard_in_background(chief_of_staff=orchestrator, port=8000)
        logger.info("🌐 Mission Control Web Dashboard active on http://localhost:8000")
    except Exception as e:
        logger.warning(f"Could not start Mission Control Web Dashboard: {e}")

    # Check if Slack tokens are set and CLI mode is not forced
    has_slack_creds = bool(config.SLACK_BOT_TOKEN and config.SLACK_APP_TOKEN and not config.SLACK_BOT_TOKEN.startswith("xoxb-your"))

    if not has_slack_creds or args.cli:
        if not has_slack_creds and not args.cli:
            logger.info("Slack tokens not configured in .env. Starting in Interactive Terminal Mode.")
        run_interactive_cli(graph)
        return

    # Start Slack Socket Mode & Scheduler
    slack_app = create_slack_app(orchestrator)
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
