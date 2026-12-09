import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from config import config
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.gateway.ui_cards import SlackCardBuilder
from src.gateway.slack_logger import slack_log_router
from src.utils.event_filters import is_office_hours

logger = logging.getLogger(__name__)


class SwarmScheduler:
    """Manages proactive recurring cron jobs for morning briefings and deadline checks,
    with automatic missed-job catch-up when the host system wakes from sleep.
    """

    DEFAULT_STATE_PATH = config.DATA_DIR / "cron_state.json"

    def __init__(
        self,
        orchestrator: ChiefOfStaff,
        slack_app=None,
        state_path: Optional[Path] = None,
        timezone_str: Optional[str] = None,
    ):
        self.orchestrator = orchestrator
        self.slack_app = slack_app
        self.state_path = state_path or self.DEFAULT_STATE_PATH
        self.timezone_str = timezone_str or getattr(config, "USER_TIMEZONE", "America/New_York")
        try:
            self.tz = ZoneInfo(self.timezone_str)
        except Exception:
            logger.warning(f"Could not load ZoneInfo('{self.timezone_str}'), falling back to UTC")
            self.tz = ZoneInfo("UTC")

        self._lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._job_locks: Dict[str, threading.Lock] = {}
        self._state: Dict[str, Any] = {}
        self._load_state()
        self._install_job_guards()

        self._scheduler = None
        self._stop_event = threading.Event()
        self._watcher_thread: Optional[threading.Thread] = None

        self._init_scheduler()

    def _load_state(self):
        """Loads persistent cron execution timestamps from disk."""
        if self.state_path.exists():
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    self._state = json.load(f)
                logger.info(f"Loaded persistent cron state with {len(self._state)} tracked jobs.")
                return
            except Exception as e:
                bad = self.state_path.with_suffix(f".corrupt-{int(time.time())}.json")
                try:
                    os.replace(self.state_path, bad)
                except Exception:
                    pass
                logger.error(f"Cron state unreadable ({e}); moved to {bad.name}. Jobs will be treated as not yet run.")
        self._state = {}

    def _save_state(self):
        """Persists cron execution timestamps to disk (atomic; safe across scheduler threads)."""
        with self._state_lock:
            try:
                self.state_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.state_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
                os.replace(tmp, self.state_path)
            except Exception as e:
                logger.error(f"Failed to save cron state: {e}")

    def record_job_run(self, job_id: str, status: str = "success", details: str = ""):
        """Records execution timestamp and status for a cron job. Only a success moves
        `last_success`, which is what catch-up uses: a failed run is retried, not skipped."""
        now_iso = datetime.now(self.tz).isoformat()
        with self._state_lock:
            prev = self._state.get(job_id) or {}
            entry = {
                "last_run": now_iso,
                "last_status": status,
                "last_details": details,
                "last_success": prev.get("last_success") or (prev.get("last_run") if prev.get("last_status") == "success" else None),
            }
            if status == "success":
                entry["last_success"] = now_iso
            self._state[job_id] = entry
            self._save_state()

    # Jobs that both APScheduler (12h misfire grace) and the wake/startup catch-up can fire.
    # (method name, state job id, minimum gap between successful runs; "daily" = once per local date)
    _GUARDED_JOBS = [
        ("trigger_morning_briefing", "daily_morning_briefing", "daily"),
        ("trigger_deadline_scan", "afternoon_deadline_scan", "daily"),
        ("trigger_ai_radar_newsletter", "ai_radar_newsletter", 24 * 3600),
        ("trigger_courseworks_sync", "periodic_courseworks_sync", 30 * 60),
        ("trigger_slack_backfill", "periodic_slack_backfill", 10 * 60),
        ("trigger_pre_class_prep_check", "pre_class_prep_briefs", None),
        ("trigger_meeting_dossier_check", "meeting_dossier_check", None),
        ("trigger_health_watchdog", "health_watchdog", None),
    ]

    def _install_job_guards(self):
        """Wrap each job so it never runs twice concurrently, and never re-runs inside its
        period after a success (e.g. APScheduler's misfire catch-up AND the wake watcher both
        firing the morning briefing after the laptop wakes)."""
        import functools

        for method_name, job_id, min_gap in self._GUARDED_JOBS:
            original = getattr(self, method_name, None)
            if original is None:
                continue
            lock = self._job_locks.setdefault(job_id, threading.Lock())

            def make_guard(fn, job_id=job_id, min_gap=min_gap, lock=lock):
                @functools.wraps(fn)
                def guarded(*args, **kwargs):
                    if not lock.acquire(blocking=False):
                        logger.info(f"⏭️ [{job_id}] already running; skipping duplicate trigger.")
                        return None
                    try:
                        last_ok = self.get_last_run(job_id)
                        if last_ok and min_gap is not None:
                            now = datetime.now(self.tz)
                            done = (last_ok.date() == now.date()) if min_gap == "daily" else ((now - last_ok).total_seconds() < min_gap)
                            if done:
                                logger.info(f"⏭️ [{job_id}] already succeeded at {last_ok.isoformat()}; skipping duplicate trigger.")
                                return None
                        return fn(*args, **kwargs)
                    finally:
                        lock.release()
                return guarded

            setattr(self, method_name, make_guard(original))

    def get_last_run(self, job_id: str) -> Optional[datetime]:
        """Returns the datetime of the last SUCCESSFUL execution (failures don't count)."""
        entry = self._state.get(job_id)
        if not entry:
            return None
        stamp = entry.get("last_success")
        if not stamp and entry.get("last_status") == "success":
            stamp = entry.get("last_run")  # state written before last_success existed
        if not stamp:
            return None
        try:
            dt = datetime.fromisoformat(stamp)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=self.tz)
            else:
                dt = dt.astimezone(self.tz)
            return dt
        except Exception as e:
            logger.warning(f"Could not parse last_run timestamp for '{job_id}': {e}")
            return None

    def _resolve_channel(self, channel_name: str) -> str:
        """Resolves a channel name to its Slack channel ID using ChannelRegistry."""
        if hasattr(self.orchestrator, "channel_registry") and self.orchestrator.channel_registry:
            cid = self.orchestrator.channel_registry.resolve_channel_id(channel_name)
            if cid:
                return cid
        return channel_name

    def _init_scheduler(self):
        """Configures APScheduler with user timezone and long misfire grace periods."""
        try:
            from apscheduler.schedulers.background import BackgroundScheduler

            job_defaults = {
                "misfire_grace_time": 3600 * 12,  # 12-hour grace period for host sleep
                "coalesce": True,
                "max_instances": 1,
            }
            self._scheduler = BackgroundScheduler(
                timezone=self.tz,
                job_defaults=job_defaults,
            )

            # 1. Daily Morning Briefing at 8:00 AM local time (#calendar-inbox & #academic-copilot)
            self._scheduler.add_job(
                self.trigger_morning_briefing,
                "cron",
                hour=8,
                minute=0,
                id="daily_morning_briefing",
            )

            # 2. Daily Afternoon Deadline Scan at 3:00 PM local time (#academic-copilot)
            self._scheduler.add_job(
                self.trigger_deadline_scan,
                "cron",
                hour=15,
                minute=0,
                id="afternoon_deadline_scan",
            )

            # 3. Periodic CourseWorks Scrape & Calendar Sync (every 6 hours -> #academic-copilot)
            self._scheduler.add_job(
                self.trigger_courseworks_sync,
                "interval",
                hours=6,
                id="periodic_courseworks_sync",
            )

            # 4. Periodic Workspace Slack Ingestion & Memory Sync (every 30 mins, silent backfill)
            self._scheduler.add_job(
                self.trigger_slack_backfill,
                "interval",
                minutes=30,
                id="periodic_slack_backfill",
            )

            # 5. AI Radar Newsletter (Every 3 Days at 9:00 AM -> #ai-radar)
            self._scheduler.add_job(
                self.trigger_ai_radar_newsletter,
                "cron",
                day="*/3",
                hour=9,
                minute=0,
                id="ai_radar_newsletter",
            )

            # 6. Pre-Class Prep Briefs (checks every 3 hours for classes ~12h out -> #academic-copilot)
            self._scheduler.add_job(
                self.trigger_pre_class_prep_check,
                "interval",
                hours=3,
                id="pre_class_prep_briefs",
            )

            # 7. Auto Meeting & Coffee-Chat Dossiers (checks every 15 mins for meetings ~30m out -> #calendar-inbox)
            self._scheduler.add_job(
                self.trigger_meeting_dossier_check,
                "interval",
                minutes=15,
                id="meeting_dossier_check",
            )

            # 8. Unified Health & Credential Watchdog (every 6 hours, alerts only on failure)
            self._scheduler.add_job(
                self.trigger_health_watchdog,
                "interval",
                hours=6,
                id="health_watchdog",
            )

            logger.info(f"Cron scheduler configured for #academic-copilot and #calendar-inbox (Timezone: {self.timezone_str}).")

        except Exception as e:
            logger.warning(f"Failed to initialize BackgroundScheduler: {e}")

    def trigger_morning_briefing(self, is_catchup: bool = False):
        """Generates and delivers morning updates to #calendar-inbox and #academic-copilot."""
        tag = "⚡️ [Catch-Up]" if is_catchup else "⏰ [Scheduled]"
        logger.info(f"{tag} Triggering Morning Briefings for #calendar-inbox and #academic-copilot...")
        channels_contacted = []

        try:
            # 1. Executive Calendar Agenda & Priority Inbox Sweep -> #calendar-inbox
            agenda = self.orchestrator.comms_agent.get_todays_agenda()
            conflicts_data = None
            inbox_triage = None
            try:
                if hasattr(self.orchestrator.comms_agent, "workspace") and self.orchestrator.comms_agent.workspace:
                    conflicts_data = self.orchestrator.comms_agent.workspace.analyze_calendar_schedule(agenda)
                    
                    if hasattr(self.orchestrator.comms_agent, "get_triaged_inbox_with_drafts"):
                        inbox_triage = self.orchestrator.comms_agent.get_triaged_inbox_with_drafts()
                    else:
                        inbox_triage = self.orchestrator.comms_agent.workspace.triage_inbox()
            except Exception as e:
                logger.warning(f"Could not fetch inbox triage or calendar conflict data: {e}")

            cal_payload = SlackCardBuilder.build_calendar_morning_payload(
                agenda,
                inbox_triage=inbox_triage,
                conflicts_data=conflicts_data,
                is_catchup=is_catchup,
            )
            cal_cid = self._resolve_channel("calendar-inbox")
            if self.slack_app:
                try:
                    SlackCardBuilder.post_payload(self.slack_app.client, cal_cid, cal_payload)
                    channels_contacted.append(f"#{self.orchestrator.channel_registry.resolve_channel_name(cal_cid, default='calendar-inbox')}")
                    logger.info(f"✅ Delivered daily agenda and inbox sweep to channel '{cal_cid}' (#calendar-inbox).")
                except Exception as e:
                    logger.error(f"Failed to deliver calendar agenda to Slack: {e}")

            # 2. Academic Deadlines & CourseWorks Readings -> #academic-copilot
            deadlines = self.orchestrator.academic_agent.get_upcoming_deadlines()
            pending_todos = []
            if hasattr(self.orchestrator, "todo_manager") and self.orchestrator.todo_manager:
                todos = self.orchestrator.todo_manager.get_active_todos() if hasattr(self.orchestrator.todo_manager, "get_active_todos") else []
                pending_todos = [
                    t for t in todos
                    if t.get("status") in ["pending", "PENDING", "IN_PROGRESS"]
                    and (t.get("source") or "").upper() == "COURSEWORKS"
                ]
            acad_payload = SlackCardBuilder.build_academic_morning_payload(
                deadlines=deadlines,
                pending_todos=pending_todos,
                is_catchup=is_catchup,
            )
            acad_cid = self._resolve_channel("academic-copilot")
            if self.slack_app:
                try:
                    SlackCardBuilder.post_payload(self.slack_app.client, acad_cid, acad_payload)
                    channels_contacted.append(f"#{self.orchestrator.channel_registry.resolve_channel_name(acad_cid, default='academic-copilot')}")
                    logger.info(f"✅ Delivered academic digest to channel '{acad_cid}' (#academic-copilot).")
                except Exception as e:
                    logger.error(f"Failed to deliver academic digest to Slack: {e}")

            details = f"Delivered morning briefings to {', '.join(channels_contacted)} (catchup={is_catchup})"
            self.orchestrator.daily_logger.log_cron("daily_morning_briefing", details=details)
            delivered = bool(channels_contacted) or not self.slack_app
            self.record_job_run("daily_morning_briefing", status="success" if delivered else "error",
                                details=details if delivered else "No briefing could be posted to Slack.")
            slack_log_router.post_log(
                category="Morning Briefing",
                summary=f"Dispatched to {', '.join(channels_contacted) or 'none'}",
                level="success",
                metrics={"events": len(agenda), "deadlines": len(deadlines), "todos": len(pending_todos)},
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )
        except Exception as e:
            logger.error(f"Morning briefings execution failed: {e}", exc_info=True)
            self.record_job_run("daily_morning_briefing", status="error", details=str(e))
            slack_log_router.post_log(
                category="Morning Briefing",
                summary=f"Execution failed: {str(e)[:200]}",
                level="error",
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )

    def trigger_deadline_scan(self, is_catchup: bool = False):
        """Scans academic deadlines, career follow-ups, and unified action items, posting lean table widgets."""
        tag = "⚡️ [Catch-Up]" if is_catchup else "⏰ [Scheduled]"
        logger.info(f"{tag} Scanning academic deadlines & outreach follow-ups...")
        try:
            deadlines = self.orchestrator.academic_agent.get_upcoming_deadlines()
            followups = self.orchestrator.career_agent.tracker.get_pending_followups()
            if hasattr(self.orchestrator, "todo_manager") and self.orchestrator.todo_manager:
                if hasattr(self.orchestrator.todo_manager, "get_active_todos"):
                    todos = self.orchestrator.todo_manager.get_active_todos()
                elif hasattr(self.orchestrator.todo_manager, "get_all_todos"):
                    todos = self.orchestrator.todo_manager.get_all_todos()
                else:
                    todos = []
            else:
                todos = []
            pending_todos = [
                t for t in todos
                if t.get("status") in ["pending", "PENDING", "IN_PROGRESS"]
                and (t.get("source") or "").upper() == "COURSEWORKS"
            ]

            detail = f"Scanned: {len(deadlines)} deadlines, {len(followups)} followups, {len(pending_todos)} pending todos."
            self.orchestrator.daily_logger.log_cron("afternoon_deadline_scan", details=detail)

            scan_payload = SlackCardBuilder.build_deadline_scan_payload(
                deadlines=deadlines,
                pending_todos=pending_todos,
                title="Afternoon Priority & Deadline Scan",
                is_catchup=is_catchup,
            )

            delivered = not self.slack_app
            if self.slack_app:
                academic_cid = self._resolve_channel("academic-copilot")
                try:
                    SlackCardBuilder.post_payload(self.slack_app.client, academic_cid, scan_payload)
                    delivered = True
                    logger.info(f"✅ Delivered afternoon academic deadline scan to channel '{academic_cid}' (#academic-copilot).")
                except Exception as e:
                    logger.error(f"Failed to post afternoon academic scan to Slack: {e}")

                # Send Career Follow-ups to Career Outreach channel as a clean table card
                if followups:
                    career_payload = SlackCardBuilder.build_career_followups_payload(followups)
                    career_cid = self._resolve_channel("career-outreach")
                    try:
                        SlackCardBuilder.post_payload(self.slack_app.client, career_cid, career_payload)
                        logger.info(f"✅ Delivered afternoon career scan to channel '{career_cid}' (#career-outreach).")
                    except Exception as e:
                        logger.error(f"Failed to post afternoon career scan to Slack: {e}")

            self.record_job_run("afternoon_deadline_scan", status="success" if delivered else "error",
                                details=detail if delivered else "Scan could not be posted to Slack.")
            slack_log_router.post_log(
                category="Deadline Scan",
                summary="Afternoon priority scan completed",
                level="info",
                metrics={"deadlines": len(deadlines), "todos": len(pending_todos), "followups": len(followups)},
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )
        except Exception as e:
            logger.error(f"Afternoon deadline scan execution failed: {e}", exc_info=True)
            self.record_job_run("afternoon_deadline_scan", status="error", details=str(e))
            slack_log_router.post_log(
                category="Deadline Scan",
                summary=f"Failed: {str(e)[:200]}",
                level="error",
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )

    def trigger_linkedin_suggestion(self, is_catchup: bool = False):
        """Generates and delivers bi-weekly technical LinkedIn post suggestions to #linkedin-content."""
        tag = "⚡️ [Catch-Up]" if is_catchup else "⏰ [Scheduled]"
        logger.info(f"{tag} Generating scheduled LinkedIn post suggestion...")
        try:
            post = self.orchestrator.linkedin_agent.suggest_post()
            blocks = SlackCardBuilder.build_linkedin_suggestion_card(post)
            if is_catchup:
                blocks.insert(
                    1,
                    {
                        "type": "context",
                        "elements": [{"type": "mrkdwn", "text": "⚡️ _Caught up automatically after host laptop wake._"}],
                    },
                )
            channel_id = self._resolve_channel("linkedin-content")
            if self.slack_app:
                try:
                    self.slack_app.client.chat_postMessage(
                        channel=channel_id,
                        blocks=blocks,
                        text="🚀 New LinkedIn Post Suggestion" if not is_catchup else "🚀 LinkedIn Post Suggestion (Catch-up after wake)",
                    )
                    logger.info(f"✅ Delivered LinkedIn suggestion to channel '{channel_id}' (#linkedin-content).")
                except Exception as e:
                    logger.error(f"Failed to deliver LinkedIn suggestion to Slack: {e}")

            self.orchestrator.daily_logger.log_cron("biweekly_linkedin_post", details=f"Post topic: {post.get('topic')}")
            self.record_job_run("biweekly_linkedin_post", status="success", details=f"Post topic: {post.get('topic')}")
        except Exception as e:
            logger.error(f"LinkedIn suggestion execution failed: {e}", exc_info=True)
            self.record_job_run("biweekly_linkedin_post", status="error", details=str(e))

    def trigger_courseworks_sync(self, is_catchup: bool = False):
        """Scrapes CourseWorks materials, syncs deadlines to Google Calendar, and updates Unified Todos."""
        tag = "⚡️ [Catch-Up]" if is_catchup else "⏰ [Scheduled]"
        logger.info(f"{tag} Triggering CourseWorks materials scrape & calendar sync...")
        try:
            cw = getattr(self.orchestrator.academic_agent, "courseworks", None)
            if cw and cw.is_configured and hasattr(cw, "verify_token"):
                auth_check = cw.verify_token()
                if not auth_check.get("valid"):
                    err_msg = auth_check.get("error", "CourseWorks token returned 401/403")
                    logger.error(f"CourseWorks sync aborted due to invalid/expired token: {err_msg}")
                    self.record_job_run("periodic_courseworks_sync", status="auth_error", details=err_msg)
                    return

            cal_res = self.orchestrator.academic_agent.sync_deadlines_to_calendar()
            mat_res = self.orchestrator.academic_agent.sync_courseworks_materials()
            if hasattr(self.orchestrator, "todo_manager") and self.orchestrator.todo_manager:
                deadlines = self.orchestrator.academic_agent.get_upcoming_deadlines()
                if hasattr(self.orchestrator.todo_manager, "sync_courseworks"):
                    self.orchestrator.todo_manager.sync_courseworks(deadlines)
                elif hasattr(self.orchestrator.todo_manager, "sync_courseworks_items"):
                    self.orchestrator.todo_manager.sync_courseworks_items(deadlines)

            new_chunks = mat_res.get("ingest", {}).get("new_chunks_indexed", 0)
            created_cnt = cal_res.get("sync_details", {}).get("events_created", 0)
            detail = f"Materials: {new_chunks} new chunks; Calendar: {created_cnt} events created."
            self.orchestrator.daily_logger.log_cron("periodic_courseworks_sync", details=detail)

            slack_log_router.post_log(
                category="CourseWorks & Calendar Sync",
                summary="Completed CourseWorks materials scrape and Google Calendar deadline sync",
                level="success" if (created_cnt > 0 or new_chunks > 0) else "info",
                metrics={"new_chunks": new_chunks, "calendar_events": created_cnt},
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )
            self.record_job_run("periodic_courseworks_sync", status="success", details=detail)
        except Exception as e:
            logger.error(f"Periodic CourseWorks sync failed: {e}")
            self.record_job_run("periodic_courseworks_sync", status="error", details=str(e))
            slack_log_router.post_log(
                category="CourseWorks & Calendar Sync",
                summary=f"Sync failed: {str(e)[:200]}",
                level="error",
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )

    def trigger_slack_backfill(self, is_catchup: bool = False):
        """Backfills cross-channel Slack messages into the Swarm vector & conversation memory."""
        tag = "⚡️ [Catch-Up]" if is_catchup else "⏰ [Scheduled]"
        logger.info(f"{tag} Triggering periodic Slack workspace message sync...")
        if self.slack_app:
            try:
                res = self.orchestrator.slack_memory.backfill_from_slack(self.slack_app.client, limit_per_channel=20)
                new_msgs = res.get("messages_ingested", 0)
                ch_cnt = res.get("channels_scanned", 0)
                detail = f"Channels: {ch_cnt}, New msgs: {new_msgs}"
                self.orchestrator.daily_logger.log_cron("periodic_slack_backfill", details=detail)
                self.record_job_run("periodic_slack_backfill", status="success", details=detail)
                if new_msgs > 0:
                    slack_log_router.post_log(
                        category="Slack Memory Backfill",
                        summary=f"Indexed {new_msgs} new messages across {ch_cnt} channels",
                        level="info",
                        client=self.slack_app.client,
                        channel_registry=getattr(self.orchestrator, "channel_registry", None),
                    )
                logger.info(f"Periodic Slack workspace backfill complete: {detail}")
            except Exception as e:
                logger.error(f"Periodic Slack backfill failed: {e}")
                self.record_job_run("periodic_slack_backfill", status="error", details=str(e))
        else:
            logger.info("Slack app not available for periodic Slack backfill.")

    def check_and_run_missed_jobs(self) -> Dict[str, str]:
        """Evaluates all scheduled swarm jobs and executes any that were missed due to machine sleep."""
        with self._lock:
            now = datetime.now(self.tz)
            logger.info(f"🔍 [SwarmScheduler] Checking for missed cron jobs at {now.isoformat()} ({self.timezone_str})...")
            results: Dict[str, str] = {}

            # 1. Daily Morning Briefing (Target: Daily 08:00 local time)
            if now.hour >= 8:
                last_run = self.get_last_run("daily_morning_briefing")
                if not last_run or last_run.date() < now.date():
                    logger.info("⚡️ Missed job detected: 'daily_morning_briefing' has not run today. Executing catch-up...")
                    self.trigger_morning_briefing(is_catchup=True)
                    results["daily_morning_briefing"] = "caught_up"
                else:
                    results["daily_morning_briefing"] = "already_ran_today"
            else:
                results["daily_morning_briefing"] = "scheduled_later_today"

            # 2. Daily Afternoon Deadline Scan (Target: Daily 15:00 local time)
            if now.hour >= 15:
                last_run = self.get_last_run("afternoon_deadline_scan")
                if not last_run or last_run.date() < now.date():
                    logger.info("⚡️ Missed job detected: 'afternoon_deadline_scan' has not run today. Executing catch-up...")
                    self.trigger_deadline_scan(is_catchup=True)
                    results["afternoon_deadline_scan"] = "caught_up"
                else:
                    results["afternoon_deadline_scan"] = "already_ran_today"
            else:
                results["afternoon_deadline_scan"] = "scheduled_later_today"

            # 3. AI Radar Newsletter (Target: */3 Days 09:00 local time)
            last_run = self.get_last_run("ai_radar_newsletter")
            if not last_run:
                logger.info("⚡️ Initializing 'ai_radar_newsletter' for the first time...")
                self.trigger_ai_radar_newsletter(is_catchup=True)
                results["ai_radar_newsletter"] = "caught_up_initial"
            else:
                days_since = (now.date() - last_run.date()).days
                if days_since > 3 or (days_since == 3 and now.hour >= 9):
                    logger.info(f"⚡️ Missed job detected: 'ai_radar_newsletter' ({days_since} days since last). Catching up...")
                    self.trigger_ai_radar_newsletter(is_catchup=True)
                    results["ai_radar_newsletter"] = "caught_up"
                else:
                    results["ai_radar_newsletter"] = "up_to_date"


            # 3. Periodic CourseWorks Scrape & Calendar Sync (Target: Every 6 hours -> #academic-copilot)
            last_run = self.get_last_run("periodic_courseworks_sync")
            if not last_run or (now - last_run).total_seconds() >= 6 * 3600:
                logger.info("⚡️ Interval elapsed: 'periodic_courseworks_sync' due for execution. Running...")
                self.trigger_courseworks_sync(is_catchup=True)
                results["periodic_courseworks_sync"] = "caught_up"
            else:
                results["periodic_courseworks_sync"] = "fresh"

            # 5. Periodic Slack Ingestion (Target: Every 30 minutes)
            last_run = self.get_last_run("periodic_slack_backfill")
            if not last_run or (now - last_run).total_seconds() >= 30 * 60:
                logger.info("⚡️ Interval elapsed: 'periodic_slack_backfill' due for execution. Running...")
                self.trigger_slack_backfill(is_catchup=True)
                results["periodic_slack_backfill"] = "caught_up"
            else:
                results["periodic_slack_backfill"] = "fresh"

            logger.info(f"✅ [SwarmScheduler] Missed job check completed: {results}")
            return results

    def _sleep_wake_watcher(self):
        """Background daemon loop that detects when host system resumes from sleep and triggers catch-up."""
        logger.info("💤 Host sleep/wake monitor thread started (ticking every 5s).")
        while not self._stop_event.is_set():
            t0_wall = time.time()
            t0_mono = time.monotonic()

            if self._stop_event.wait(5.0):
                break

            t1_wall = time.time()
            t1_mono = time.monotonic()

            delta_wall = t1_wall - t0_wall
            delta_mono = t1_mono - t0_mono
            elapsed = max(delta_wall, delta_mono)

            # If the loop requested 5.0s wait but >= 20.0s elapsed, the host machine slept
            if elapsed >= 20.0:
                logger.info(
                    f"💤 ➔ ⚡️ Laptop wake detected! Host was asleep for ~{elapsed:.1f}s. "
                    "Waiting 15 seconds for Wi-Fi/Network to reconnect before catching up..."
                )
                if not self._stop_event.wait(15.0):
                    logger.info("⚡️ Network grace period over. Checking and executing missed swarm jobs...")
                    try:
                        self.check_and_run_missed_jobs()
                    except Exception as e:
                        logger.error(f"Failed to run missed jobs after wake: {e}", exc_info=True)

    def start(self):
        """Starts the APScheduler, sleep/wake detector thread, and performs initial catch-up check."""
        if self._scheduler and not self._scheduler.running:
            self._scheduler.start()
            logger.info(f"⏰ Swarm background cron scheduler running (Timezone: {self.timezone_str}).")

        # Start host sleep/wake monitor thread
        if not self._watcher_thread or not self._watcher_thread.is_alive():
            self._stop_event.clear()
            self._watcher_thread = threading.Thread(
                target=self._sleep_wake_watcher,
                name="ArgusSleepWakeWatcher",
                daemon=True,
            )
            self._watcher_thread.start()

        # Immediate startup catch-up in background thread to avoid blocking application boot
        threading.Thread(
            target=self.check_and_run_missed_jobs,
            name="ArgusStartupCatchup",
            daemon=True,
        ).start()

    def shutdown(self):
        """Stops the scheduler and terminates the sleep/wake detector thread cleanly."""
        self._stop_event.set()
        if self._watcher_thread and self._watcher_thread.is_alive():
            self._watcher_thread.join(timeout=2.0)
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown()
            logger.info("⏰ Swarm background cron scheduler stopped.")

    def trigger_ai_radar_newsletter(self, is_catchup: bool = False):
        """Fetches the AI Radar morning briefing and posts it to the #ai-radar channel."""
        tag = "⚡️ [Catch-Up]" if is_catchup else "⏰ [Scheduled]"
        logger.info(f"{tag} Triggering AI Radar Newsletter for #ai-radar...")
        try:
            from src.agents.ai_radar import AIRadarAgent
            radar_agent = AIRadarAgent()
            briefing = radar_agent.generate_morning_briefing()

            radar_payload = SlackCardBuilder.build_ai_radar_newsletter_payload(briefing, is_catchup=is_catchup)
            radar_cid = self._resolve_channel("ai-radar")

            delivered = not self.slack_app
            if self.slack_app:
                try:
                    SlackCardBuilder.post_payload(self.slack_app.client, radar_cid, radar_payload)
                    delivered = True
                    logger.info(f"✅ Delivered AI Radar newsletter to channel '{radar_cid}' (#ai-radar).")
                except Exception as e:
                    logger.error(f"Failed to deliver AI Radar newsletter to Slack: {e}")

            details = f"Delivered AI Radar newsletter to {radar_cid} (catchup={is_catchup})"
            if hasattr(self.orchestrator, "daily_logger"):
                self.orchestrator.daily_logger.log_cron("ai_radar_newsletter", details=details)
            self.record_job_run("ai_radar_newsletter", status="success" if delivered else "error",
                                details=details if delivered else "Newsletter could not be posted to Slack.")
            slack_log_router.post_log(
                category="AI Radar",
                summary="Delivered technical digest to #ai-radar",
                level="info",
                client=self.slack_app.client if self.slack_app else None,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )
        except Exception as e:
            logger.error(f"AI Radar newsletter execution failed: {e}", exc_info=True)
            self.record_job_run("ai_radar_newsletter", status="error", details=str(e))

    def trigger_pre_class_prep_check(self):
        """Checks for upcoming class sessions in the next 14 hours and posts minimalist Pre-Class Prep Cards."""
        try:
            sent_keys = set(self._state.get("sent_pre_class_briefs", []))
            items = self.orchestrator.academic_agent.courseworks.get_upcoming_items()
            sent_now = 0
            for it in items:
                if it.get("category") != "CLASS_SESSION":
                    continue
                hrs = float(it.get("hours_remaining", 999))
                if not (1.0 <= hrs <= 14.0):
                    continue
                key = f"{it.get('course', '')}:{it.get('title', '')}:{it.get('start_at', '')[:10]}"
                if key in sent_keys:
                    continue
                course_short = SlackCardBuilder.shorten_course_name(it.get("course", "Course"))
                brief_res = self.orchestrator.academic_agent.generate_pre_class_brief(
                    course_name=it.get("course", "Course"),
                    session_title=it.get("title", "Class Session"),
                )
                if self.slack_app and brief_res.get("text"):
                    acad_cid = self._resolve_channel("academic-copilot")
                    payload = {
                        "text": f"Pre-Class Brief — {course_short}",
                        "attachments": [
                            SlackCardBuilder.accent_card(SlackCardBuilder.COLOR_PRIMARY, [
                                {
                                    "type": "context",
                                    "elements": [{"type": "mrkdwn", "text": f"*Pre-Class Prep*  ·  {course_short}  ·  {it.get('title', 'Session')}"}],
                                },
                                {
                                    "type": "section",
                                    "text": {"type": "mrkdwn", "text": brief_res["text"][:2900]},
                                },
                            ])
                        ],
                    }
                    SlackCardBuilder.post_payload(self.slack_app.client, acad_cid, payload)
                    sent_keys.add(key)
                    sent_now += 1
                if sent_now >= 2:
                    break
            if sent_now > 0:
                self._state["sent_pre_class_briefs"] = list(sent_keys)[-100:]
                self._save_state()
                slack_log_router.post_log(
                    category="Pre-Class Prep",
                    summary=f"Posted {sent_now} pre-class brief(s) to #academic-copilot",
                    level="info",
                    client=self.slack_app.client if self.slack_app else None,
                    channel_registry=getattr(self.orchestrator, "channel_registry", None),
                )
            self.record_job_run("pre_class_prep_briefs", status="success", details=f"Sent {sent_now} pre-class briefs")
        except Exception as e:
            logger.warning(f"Pre-class prep check failed: {e}")

    _MEETING_WORDS = re.compile(
        r"\b(interview|coffee|chat|call|meeting|meet|1:1|1-1|one[- ]on[- ]one|sync|catch[- ]?up|intro|networking|with)\b",
        re.IGNORECASE,
    )

    @classmethod
    def _is_dossier_worthy(cls, ev: Dict[str, Any], title: str) -> bool:
        """A dossier is about the people you're meeting. Classes (course-coded titles like
        "MRKT8609B · Section 002"), Argus's own "[Course] Due/Quiz" entries, errands and parties are not."""
        if re.search(r"\b[A-Z]{4}\s?[A-Z]?\d{4}[A-Z]?\b|\bsection\s+\d{3}\b", title, re.IGNORECASE):
            return False
        if re.match(r"^\W*\[[^\]]+\]", title):
            return False
        return bool(ev.get("attendees")) or bool(cls._MEETING_WORDS.search(title))

    def trigger_meeting_dossier_check(self):
        """Checks Google Calendar for non-class meetings starting in 15–45 mins and posts a lean prep dossier."""
        try:
            sent_keys = set(self._state.get("sent_meeting_dossiers", []))
            events = self.orchestrator.comms_agent.workspace.get_todays_calendar_events()
            now_dt = datetime.now(self.tz)
            sent_now = 0
            for ev in events:
                title = ev.get("title") or ev.get("summary") or ""
                t_low = title.lower()
                if is_office_hours(title) or any(skip in t_low for skip in ["due:", "reading:", "quiz:", "deep work:", "lecture", "session "]):
                    continue
                if not self._is_dossier_worthy(ev, title):
                    continue
                st_raw = ev.get("start") or ""
                try:
                    st_dt = datetime.fromisoformat(st_raw.replace("Z", "+00:00")).astimezone(self.tz)
                    mins_until = (st_dt - now_dt).total_seconds() / 60.0
                except Exception:
                    continue
                if not (15.0 <= mins_until <= 45.0):
                    continue
                key = f"{title}:{st_raw[:16]}"
                if key in sent_keys:
                    continue
                dossier = self.orchestrator.comms_agent.generate_meeting_dossier(ev)
                if self.slack_app and dossier.get("text"):
                    cal_cid = self._resolve_channel("calendar-inbox")
                    payload = {
                        "text": f"Meeting Dossier — {title}",
                        "attachments": [
                            SlackCardBuilder.accent_card(SlackCardBuilder.COLOR_INFO, [
                                {
                                    "type": "context",
                                    "elements": [{"type": "mrkdwn", "text": f"*Meeting Dossier*  ·  {title}  ·  Starts in {int(mins_until)}m"}],
                                },
                                {
                                    "type": "section",
                                    "text": {"type": "mrkdwn", "text": dossier["text"][:2900]},
                                },
                            ])
                        ],
                    }
                    SlackCardBuilder.post_payload(self.slack_app.client, cal_cid, payload)
                    sent_keys.add(key)
                    sent_now += 1
            if sent_now > 0:
                self._state["sent_meeting_dossiers"] = list(sent_keys)[-100:]
                self._save_state()
                slack_log_router.post_log(
                    category="Meeting Dossier",
                    summary=f"Delivered {sent_now} meeting dossier(s) to #calendar-inbox",
                    level="info",
                    client=self.slack_app.client if self.slack_app else None,
                    channel_registry=getattr(self.orchestrator, "channel_registry", None),
                )
            self.record_job_run("meeting_dossier_check", status="success", details=f"Sent {sent_now} meeting dossiers")
        except Exception as e:
            logger.warning(f"Meeting dossier check failed: {e}")

    def trigger_health_watchdog(self):
        """Runs the unified HealthWatchdog and routes status/alerts cleanly to #argus-logs."""
        try:
            from src.services.health_watchdog import HealthWatchdog
            wd = HealthWatchdog(orchestrator=self.orchestrator)
            client = self.slack_app.client if self.slack_app else None
            rep = wd.alert_if_degraded(slack_client=client)
            level = "success" if rep.get("overall") == "healthy" else ("error" if rep.get("overall") == "critical" else "warn")
            slack_log_router.post_log(
                category="Health Watchdog",
                summary=f"{rep.get('healthy_count')}/{rep.get('total_count')} services healthy ({rep.get('overall')})",
                level=level,
                client=client,
                channel_registry=getattr(self.orchestrator, "channel_registry", None),
            )
            self.record_job_run(
                "health_watchdog",
                status="success" if rep.get("overall") == "healthy" else "warn",
                details=f"{rep.get('healthy_count')}/{rep.get('total_count')} services healthy ({rep.get('overall')})",
            )
        except Exception as e:
            logger.warning(f"Health watchdog job failed: {e}")
