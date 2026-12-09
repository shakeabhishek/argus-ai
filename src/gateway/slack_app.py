import copy
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple
from config import config
from src.orchestrator.chief_of_staff import ChiefOfStaff
from src.orchestrator.state_graph import ArgusStateGraph
from src.gateway.ui_cards import SlackCardBuilder
from src.gateway.slack_logger import slack_log_router
from src.utils.slack_formatter import SlackFormatter

logger = logging.getLogger(__name__)


def create_slack_app(orchestrator: Optional[ChiefOfStaff] = None):
    """Initializes and configures the Slack Bolt application with Assistant Shimmer support."""
    if not config.SLACK_BOT_TOKEN or not config.SLACK_APP_TOKEN:
        logger.warning(
            "SLACK_BOT_TOKEN or SLACK_APP_TOKEN not provided in .env. "
            "Slack Gateway will run in dry-run / simulation mode."
        )
        return None

    try:
        from slack_bolt import App, Assistant

        app = App(token=config.SLACK_BOT_TOKEN)
        slack_log_router.set_client(app.client)
        if orchestrator is None:
            orchestrator = ChiefOfStaff()
        graph = ArgusStateGraph(orchestrator)
        graph.recover_interrupted_runs_on_boot()

        # Cache of channels and thread participation
        channel_name_cache: Dict[str, str] = {}
        threads_store_path = Path("data/active_threads.json")
        active_argus_threads: Set[tuple] = set()

        if threads_store_path.exists():
            try:
                with open(threads_store_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for item in data.get("threads", []):
                        if isinstance(item, list) and len(item) == 2:
                            active_argus_threads.add((item[0], item[1]))
            except Exception as e:
                logger.debug(f"Could not load active_threads.json: {e}")

        threads_lock = threading.Lock()

        def save_active_threads():
            try:
                with threads_lock:
                    snapshot = [list(t) for t in active_argus_threads]
                threads_store_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = threads_store_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps({"threads": snapshot}, indent=2), encoding="utf-8")
                os.replace(tmp, threads_store_path)
            except Exception as e:
                logger.warning(f"Could not save active_threads.json: {e}")

        def mark_thread_active(ch_id: str, th_ts: str):
            if ch_id and th_ts:
                key = (ch_id, th_ts)
                with threads_lock:
                    if key in active_argus_threads:
                        return
                    active_argus_threads.add(key)
                save_active_threads()

        bot_user_id: Optional[str] = None
        try:
            auth_info = app.client.auth_test()
            bot_user_id = auth_info.get("user_id")
            from src.utils import citations as _citations
            _citations.SLACK_WORKSPACE_URL = auth_info.get("url") or ""
            logger.info(f"Connected to Slack as Bot User ID: {bot_user_id}")
        except Exception as e:
            logger.warning(f"Could not fetch bot user_id on initialization: {e}")

        def get_bot_id(client) -> Optional[str]:
            nonlocal bot_user_id
            if not bot_user_id:
                try:
                    auth_info = client.auth_test()
                    bot_user_id = auth_info.get("user_id")
                except Exception:
                    pass
            return bot_user_id

        def resolve_channel_name(client, channel_id: str) -> str:
            if not channel_id:
                return "general"
            if channel_id in channel_name_cache:
                return channel_name_cache[channel_id]
            name = "general"
            try:
                channel_info = client.conversations_info(channel=channel_id)
                name = channel_info.get("channel", {}).get("name", "general")
            except Exception as e:
                logger.debug(f"Could not resolve channel name for '{channel_id}' via API: {e}")
                name = orchestrator.channel_registry.resolve_channel_name(channel_id, default="general")
            channel_name_cache[channel_id] = name
            return name

        def clean_thread_reply_text(text: str) -> str:
            """Strips all user mentions (<@U...> tags) and cleanup artifacts so Argus never tags users in thread replies."""
            if not text:
                return ""
            cleaned = re.sub(r"<@[A-Za-z0-9_]+>", "", text)
            cleaned = re.sub(r"[ \t]+", " ", cleaned)
            cleaned = re.sub(r"^[\s,:–\-]+", "", cleaned)
            return cleaned.strip()

        def extract_slack_attachments(files_list: Optional[List[Dict[str, Any]]], status_cb=None) -> Dict[str, Any]:
            """Downloads & parses Slack file_share attachments (screenshots, PDFs, Excel/CSV, and voice audio clips)."""
            import csv
            import io
            import urllib.request

            result = {"image_paths": [], "attached_file_context": "", "voice_transcript": ""}
            if not files_list:
                return result

            upload_dir = config.DATA_DIR / "uploads"
            upload_dir.mkdir(parents=True, exist_ok=True)
            context_snippets: List[str] = []

            for fobj in files_list[:3]:
                url_priv = fobj.get("url_private_download") or fobj.get("url_private")
                fname = fobj.get("name") or fobj.get("title") or "attachment"
                mimetype = (fobj.get("mimetype") or "").lower()
                ext = Path(fname).suffix.lower()
                if not url_priv:
                    continue

                try:
                    req = urllib.request.Request(
                        url_priv,
                        headers={"Authorization": f"Bearer {config.SLACK_BOT_TOKEN}"},
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        raw_bytes = resp.read()
                except Exception as dl_err:
                    logger.warning(f"Failed to download Slack attachment '{fname}': {dl_err}")
                    continue

                safe_name = re.sub(r"[^\w\.\-]", "_", fname)
                saved_path = upload_dir / f"{int(datetime.now(timezone.utc).timestamp())}_{safe_name}"

                # 1. Voice Clip / Audio Note -> Transcribe with Gemini Audio
                if mimetype.startswith("audio/") or ext in {".m4a", ".mp3", ".wav", ".ogg", ".webm", ".aac", ".flac"}:
                    if status_cb:
                        status_cb("Transcribing voice note...")
                    saved_path.write_bytes(raw_bytes)
                    transcript = orchestrator.transcribe_audio(raw_bytes, mime_type=mimetype or "audio/mp4")
                    if transcript:
                        result["voice_transcript"] = (result["voice_transcript"] + " " + transcript).strip()
                    continue

                # 2. Image / Screenshot -> Pass to Gemini Vision
                if mimetype.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                    if status_cb:
                        status_cb(f"Inspecting image {fname[:22]}...")
                    saved_path.write_bytes(raw_bytes)
                    result["image_paths"].append(str(saved_path))
                    context_snippets.append(f"[Attached Image: {fname}]")
                    continue

                # 3. PDF -> Extract text via pypdf
                if ext == ".pdf" or "pdf" in mimetype:
                    if status_cb:
                        status_cb(f"Reading PDF {fname[:24]}...")
                    saved_path.write_bytes(raw_bytes)
                    try:
                        from pypdf import PdfReader
                        reader = PdfReader(io.BytesIO(raw_bytes))
                        pages_txt = []
                        for idx, pg in enumerate(reader.pages[:12]):
                            ptxt = (pg.extract_text() or "").strip()
                            if ptxt:
                                pages_txt.append(f"--- Page {idx + 1} ---\n{ptxt}")
                        if pages_txt:
                            context_snippets.append(f"[Attached PDF: {fname}]\n" + "\n".join(pages_txt)[:6000])
                    except Exception as pdf_err:
                        logger.warning(f"PDF extraction failed for {fname}: {pdf_err}")
                    continue

                # 4. Excel Workbook (.xlsx) -> Extract sheets via openpyxl
                if ext in {".xlsx", ".xlsm"} or "spreadsheet" in mimetype:
                    if status_cb:
                        status_cb(f"Reading Excel {fname[:22]}...")
                    saved_path.write_bytes(raw_bytes)
                    try:
                        import openpyxl
                        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
                        sheet_blocks = []
                        for sname in wb.sheetnames[:4]:
                            ws = wb[sname]
                            rows_out = []
                            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                                if r_idx >= 40:
                                    break
                                if any(c is not None for c in row):
                                    rows_out.append(" | ".join("" if c is None else str(c)[:40] for c in row[:12]))
                            if rows_out:
                                sheet_blocks.append(f"Sheet '{sname}':\n" + "\n".join(rows_out))
                        if sheet_blocks:
                            context_snippets.append(f"[Attached Excel: {fname}]\n" + "\n\n".join(sheet_blocks)[:6000])
                    except Exception as xl_err:
                        logger.warning(f"Excel extraction failed for {fname}: {xl_err}")
                    continue

                # 5. CSV / Text / Markdown / Python code
                if ext in {".csv", ".txt", ".md", ".py", ".json", ".sql"} or mimetype.startswith("text/"):
                    try:
                        txt_content = raw_bytes.decode("utf-8", errors="ignore")[:6000]
                        context_snippets.append(f"[Attached File: {fname}]\n{txt_content}")
                    except Exception:
                        pass

            result["attached_file_context"] = "\n\n".join(context_snippets)
            return result

        def upload_response_files(client, channel_id: str, file_paths: Optional[List[str]], thread_ts: Optional[str] = None):
            """Uploads any exported files (cheat sheet PDFs, Anki TSV decks) directly into the Slack thread."""
            if not file_paths:
                return
            failed, missing_scope = [], False
            for fp in file_paths:
                try:
                    p = Path(fp)
                    if not p.exists():
                        continue
                    kwargs = {"channel": channel_id, "file": str(p), "title": p.name}
                    if thread_ts:
                        kwargs["thread_ts"] = thread_ts
                    client.files_upload_v2(**kwargs)
                except Exception as up_err:
                    logger.warning(f"Could not upload export file '{fp}' to Slack: {up_err}")
                    failed.append(Path(fp).name)
                    missing_scope = missing_scope or "missing_scope" in str(up_err)
            if failed:
                # Say so in the thread: a log line alone leaves the user waiting for a file that never comes
                why = ("the Slack app doesn't have the `files:write` permission. Add it under OAuth & Permissions "
                       "at api.slack.com/apps, then reinstall the app." if missing_scope else "Slack refused the upload.")
                try:
                    client.chat_postMessage(
                        channel=channel_id, thread_ts=thread_ts,
                        text=f"I couldn't attach {', '.join(failed)}: {why} The download links above work in the meantime.",
                    )
                except Exception:
                    pass

        def clean_blocks_mentions(blocks: Optional[List[Dict[str, Any]]]) -> Optional[List[Dict[str, Any]]]:
            if not blocks:
                return blocks
            cleaned_blocks = copy.deepcopy(blocks)
            def _clean(obj):
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if k in ("image_url", "url", "action_id", "block_id", "type"):
                            continue
                        if isinstance(v, str):
                            obj[k] = clean_thread_reply_text(v)
                        elif isinstance(v, (dict, list)):
                            _clean(v)
                elif isinstance(obj, list):
                    for item in obj:
                        _clean(item)
            _clean(cleaned_blocks)
            return cleaned_blocks

        def get_thread_context_and_participation(
            client, channel_id: str, thread_ts: str, current_ts: str, current_bot_id: Optional[str]
        ):
            """Checks if Argus has participated in this thread and builds recent thread conversation context."""
            is_participant = (channel_id, thread_ts) in active_argus_threads
            thread_context_str = ""
            try:
                replies = client.conversations_replies(
                    channel=channel_id,
                    ts=thread_ts,
                    limit=30,
                )
                if replies.get("ok"):
                    messages = replies.get("messages", [])
                    history_lines = []
                    for m in messages:
                        u = m.get("user")
                        b = m.get("bot_id")
                        m_txt = m.get("text", "")
                        username = m.get("username", "")

                        is_argus_msg = bool(
                            (current_bot_id and u == current_bot_id)
                            or (b and username == "Argus")
                            or (current_bot_id and f"<@{current_bot_id}>" in m_txt)
                        )
                        if not is_participant and is_argus_msg:
                            is_participant = True

                        if m.get("ts") != current_ts:
                            sender = "Argus" if is_argus_msg else "User"
                            clean_m = clean_thread_reply_text(m_txt)
                            if clean_m:
                                history_lines.append(f"{sender}: {clean_m[:1500]}")
                    if history_lines:
                        if len(history_lines) > 8:
                            thread_context_str = "\n".join([history_lines[0]] + history_lines[-7:])
                        else:
                            thread_context_str = "\n".join(history_lines)
            except Exception as e:
                logger.debug(f"Could not inspect thread history for {channel_id}:{thread_ts}: {e}")

            if is_participant:
                mark_thread_active(channel_id, thread_ts)

            return is_participant, thread_context_str

        def get_user_display_name(client, user_id: str) -> Optional[str]:
            if not user_id:
                return None
            try:
                user_info = client.users_info(user=user_id)
                if user_info.get("ok"):
                    u = user_info.get("user", {})
                    return u.get("real_name") or u.get("profile", {}).get("display_name") or u.get("name")
            except Exception:
                pass
        processed_message_ts: set = set()
        processed_lock = threading.Lock()

        def claim_message(ts: str) -> bool:
            """True exactly once per message ts across the event handler and the poller."""
            if not ts:
                return False
            with processed_lock:
                if ts in processed_message_ts:
                    return False
                processed_message_ts.add(ts)
                return True

        def process_thread_reply(
            channel_id: str,
            thread_ts: str,
            msg_ts: str,
            text: str,
            user: str,
            client,
            say=None,
            files: Optional[List[Dict[str, Any]]] = None,
        ):
            """Processes an unmentioned user reply inside an active Argus thread."""
            if not claim_message(msg_ts):
                return

            current_bot = get_bot_id(client)
            if current_bot and (user == current_bot or f"<@{current_bot}>" in text):
                return

            mark_thread_active(channel_id, thread_ts)
            channel_name = resolve_channel_name(client, channel_id)
            user_name = get_user_display_name(client, user)

            # Record user message to slack workspace memory
            try:
                orchestrator.slack_memory.record_message(
                    channel_id=channel_id,
                    channel_name=channel_name,
                    user_id=user,
                    user_name=user_name,
                    text=text,
                    ts=msg_ts,
                    thread_ts=thread_ts,
                    is_bot=False,
                    client=client,
                )
            except Exception as e:
                logger.debug(f"Error recording thread reply to slack_memory: {e}")

            # Visual progress indicators
            try:
                client.reactions_add(channel=channel_id, name="eyes", timestamp=msg_ts)
            except Exception:
                pass
            def update_status(step_text: str):
                try:
                    s = " ".join((step_text or "").split())
                    if len(s) > 48:
                        s = s[:45].rstrip(".") + "..."
                    client.assistant_threads_setStatus(
                        channel_id=channel_id,
                        thread_ts=thread_ts,
                        status=s,
                        loading_messages=[s] if s else [],
                    )
                except Exception:
                    pass

            update_status(f"Reading thread history in #{channel_name}...")

            _, thread_ctx = get_thread_context_and_participation(
                client, channel_id, thread_ts, msg_ts, current_bot
            )

            clean_text = " ".join([word for word in text.split() if not word.startswith("<@")])
            att = extract_slack_attachments(files, status_cb=update_status)
            if att.get("voice_transcript"):
                clean_text = f"{clean_text} {att['voice_transcript']}".strip()
            if not clean_text and (att.get("image_paths") or att.get("attached_file_context")):
                clean_text = "Analyze the attached file/image and explain the key concepts or solution steps."

            ctx = {
                "user": user,
                "user_name": user_name,
                "channel": channel_name,
                "channel_id": channel_id,
                "thread_ts": thread_ts,
                "status_callback": update_status,
            }
            if att.get("image_paths"):
                ctx["image_paths"] = att["image_paths"]
            if att.get("attached_file_context"):
                ctx["attached_file_context"] = att["attached_file_context"]
            if thread_ctx:
                ctx["thread_context"] = thread_ctx
                ctx["thread_history"] = thread_ctx

            try:
                response = orchestrator.route_by_channel(
                    channel_name,
                    clean_text,
                    context=ctx,
                )
                formatted_text = SlackFormatter.format_for_slack(response.get("text", "Done."))
                clean_reply = clean_thread_reply_text(formatted_text)
                blocks = clean_blocks_mentions(response.get("blocks"))
                attachments = response.get("attachments")

                post_kwargs: Dict[str, Any] = {"thread_ts": thread_ts}
                if blocks:
                    post_kwargs["blocks"] = blocks
                    post_kwargs["text"] = clean_reply
                if attachments:
                    post_kwargs["attachments"] = attachments
                    if not blocks:
                        post_kwargs["text"] = ""
                if "text" not in post_kwargs:
                    post_kwargs["text"] = clean_reply

                if say:
                    say_res = say(**post_kwargs)
                else:
                    say_res = client.chat_postMessage(channel=channel_id, **post_kwargs)

                upload_response_files(client, channel_id, response.get("file_paths"), thread_ts=thread_ts)

                # Record bot response in channel thread
                try:
                    reply_ts = None
                    if hasattr(say_res, "get"):
                        reply_ts = say_res.get("ts")
                    elif hasattr(say_res, "data") and isinstance(say_res.data, dict):
                        reply_ts = say_res.data.get("ts")
                    if not reply_ts:
                        reply_ts = str(datetime.now(timezone.utc).timestamp())

                    orchestrator.slack_memory.record_message(
                        channel_id=channel_id,
                        channel_name=channel_name,
                        user_id=current_bot or "Argus",
                        user_name="Argus",
                        text=clean_reply,
                        ts=reply_ts,
                        thread_ts=thread_ts,
                        is_bot=True,
                        client=client,
                    )
                except Exception as e:
                    logger.debug(f"Error recording thread bot reply to slack_memory: {e}")
            except Exception as e:
                logger.exception(f"Thread reply failed: {e}")
                try:
                    client.chat_postMessage(channel=channel_id, thread_ts=thread_ts, text=f"Sorry, I hit an error handling that and could not answer: `{type(e).__name__}: {str(e)[:200]}`")
                except Exception:
                    pass
            finally:
                try:
                    client.assistant_threads_setStatus(channel_id=channel_id, thread_ts=thread_ts, status="")
                except Exception:
                    pass
                try:
                    client.reactions_remove(channel=channel_id, name="eyes", timestamp=msg_ts)
                except Exception:
                    pass

        # ==========================================
        # 1. Slack Assistant API (Native Shimmer Effect)
        # ==========================================
        assistant = Assistant()

        @assistant.thread_started
        def handle_assistant_thread_started(say, set_suggested_prompts):
            """Presents clickable suggestion chips when opening the Argus assistant."""
            set_suggested_prompts(
                prompts=[
                    {"title": "Morning Briefing", "message": "Give me today's morning briefing"},
                    {"title": "Unified Action Items", "message": "Show my unified todo list and deadlines"},
                    {"title": "CourseWorks Deadlines", "message": "Check my upcoming Columbia CourseWorks deadlines"},
                    {"title": "Apollo Lead Discovery", "message": "Find high-tier AI systems engineering leads on Apollo"},
                    {"title": "Triage Gmail", "message": "Triage my unread priority emails"},
                ],
                title="How can Argus assist your operations today?",
            )

        @assistant.user_message
        def handle_assistant_user_message(event, set_status, say, client):
            """Handles messages in the Slack Assistant experience with live step-by-step thinking status."""
            user = event.get("user")
            text = event.get("text", "")
            user_name = get_user_display_name(client, user)

            def update_status(step_text: str):
                try:
                    s = " ".join((step_text or "").split())
                    if len(s) > 48:
                        s = s[:45].rstrip(".") + "..."
                    set_status(status=s, loading_messages=[s] if s else [])
                except Exception:
                    pass

            update_status(f"Analyzing: '{text[:30]}'...")

            try:
                response = orchestrator.route_by_channel(
                    "assistant",
                    text,
                    context={"user": user, "user_name": user_name, "channel": "assistant", "status_callback": update_status},
                )
                formatted_text = SlackFormatter.format_for_slack(response.get("text", "Done."))
                clean_reply = clean_thread_reply_text(formatted_text)
                blocks = clean_blocks_mentions(response.get("blocks"))
                attachments = response.get("attachments")
                post_kwargs: Dict[str, Any] = {}
                if blocks:
                    post_kwargs["blocks"] = blocks
                    post_kwargs["text"] = clean_reply
                if attachments:
                    post_kwargs["attachments"] = attachments
                    if not blocks:
                        post_kwargs["text"] = ""
                if "text" not in post_kwargs:
                    post_kwargs["text"] = clean_reply
                say(**post_kwargs)
            except Exception as e:
                logger.exception(f"Assistant message failed: {e}")
                try:
                    say(text=f"Sorry, I hit an error handling that and could not answer: `{type(e).__name__}: {str(e)[:200]}`")
                except Exception:
                    pass
            finally:
                set_status(status="")

        app.assistant(assistant)

        # ==========================================
        # 2. Public / Private Channel Mentions
        # ==========================================
        @app.event("app_mention")
        def handle_app_mention(event, say, client):
            user = event.get("user")
            text = event.get("text", "")
            channel_id = event.get("channel")
            thread_ts = event.get("thread_ts") or event.get("ts")
            msg_ts = event.get("ts")
            current_bot_id = get_bot_id(client)

            # Mark this thread as active for Argus
            mark_thread_active(channel_id, thread_ts)

            # Remove bot mention from text
            clean_text = " ".join([word for word in text.split() if not word.startswith("<@")])

            channel_name = resolve_channel_name(client, channel_id)

            # Visual progress indicators
            try:
                client.reactions_add(channel=channel_id, name="eyes", timestamp=msg_ts)
            except Exception:
                pass

            def update_status(step_text: str):
                try:
                    s = " ".join((step_text or "").split())
                    if len(s) > 48:
                        s = s[:45].rstrip(".") + "..."
                    client.assistant_threads_setStatus(
                        channel_id=channel_id,
                        thread_ts=thread_ts,
                        status=s,
                        loading_messages=[s] if s else [],
                    )
                except Exception:
                    pass

            update_status(f"Routing in #{channel_name[:28]}...")

            user_name = get_user_display_name(client, user)

            # Record incoming user mention into Slack workspace memory
            try:
                orchestrator.slack_memory.record_message(
                    channel_id=channel_id,
                    channel_name=channel_name,
                    user_id=user,
                    user_name=user_name,
                    text=text,
                    ts=msg_ts,
                    thread_ts=thread_ts,
                    is_bot=False,
                    client=client,
                )
            except Exception as e:
                logger.debug(f"Error recording mention to slack_memory: {e}")

            # Retrieve thread context if replying inside an existing thread
            thread_ctx = ""
            if event.get("thread_ts") and event.get("thread_ts") != msg_ts:
                update_status(f"Loading thread history in #{channel_name}...")
                _, thread_ctx = get_thread_context_and_participation(client, channel_id, thread_ts, msg_ts, current_bot_id)
            elif len(clean_text.split()) <= 12:
                # Fallback: if top-level message is short, assume it might be a UI mistake and grab their last thread
                try:
                    recent_thread_ts = orchestrator.slack_memory.get_most_recent_thread_ts(channel_name, user)
                    if recent_thread_ts:
                        _, thread_ctx = get_thread_context_and_participation(client, channel_id, recent_thread_ts, msg_ts, current_bot_id)
                except Exception as e:
                    logger.debug(f"Failed to recover recent thread context: {e}")

            att = extract_slack_attachments(event.get("files"), status_cb=update_status)
            if att.get("voice_transcript"):
                clean_text = f"{clean_text} {att['voice_transcript']}".strip()
            if not clean_text and (att.get("image_paths") or att.get("attached_file_context")):
                clean_text = "Analyze the attached file/image and explain the key concepts or solution steps."

            ctx = {
                "user": user,
                "user_name": user_name,
                "channel": channel_name,
                "channel_id": channel_id,
                "thread_ts": thread_ts,
                "status_callback": update_status,
            }
            if att.get("image_paths"):
                ctx["image_paths"] = att["image_paths"]
            if att.get("attached_file_context"):
                ctx["attached_file_context"] = att["attached_file_context"]
            if thread_ctx:
                ctx["thread_context"] = thread_ctx
                ctx["thread_history"] = thread_ctx

            try:
                response = orchestrator.route_by_channel(
                    channel_name,
                    clean_text,
                    context=ctx,
                )
                formatted_text = SlackFormatter.format_for_slack(response.get("text", "Task completed."))
                clean_reply = clean_thread_reply_text(formatted_text)
                blocks = clean_blocks_mentions(response.get("blocks"))
                attachments = response.get("attachments")
                post_kwargs: Dict[str, Any] = {"thread_ts": thread_ts}
                if blocks:
                    post_kwargs["blocks"] = blocks
                    post_kwargs["text"] = clean_reply
                if attachments:
                    post_kwargs["attachments"] = attachments
                    if not blocks:
                        post_kwargs["text"] = ""
                if "text" not in post_kwargs:
                    post_kwargs["text"] = clean_reply
                say_res = say(**post_kwargs)

                upload_response_files(client, channel_id, response.get("file_paths"), thread_ts=thread_ts)

                # Record bot response into Slack workspace memory
                try:
                    reply_ts = None
                    if hasattr(say_res, "get"):
                        reply_ts = say_res.get("ts")
                    elif hasattr(say_res, "data") and isinstance(say_res.data, dict):
                        reply_ts = say_res.data.get("ts")
                    if not reply_ts:
                        reply_ts = str(datetime.now(timezone.utc).timestamp())

                    orchestrator.slack_memory.record_message(
                        channel_id=channel_id,
                        channel_name=channel_name,
                        user_id=current_bot_id or "Argus",
                        user_name="Argus",
                        text=clean_reply,
                        ts=reply_ts,
                        thread_ts=thread_ts,
                        is_bot=True,
                        client=client,
                    )
                except Exception as e:
                    logger.debug(f"Error recording bot reply to slack_memory: {e}")
            except Exception as e:
                logger.exception(f"App mention failed: {e}")
                try:
                    say(text=f"Sorry, I hit an error handling that and could not answer: `{type(e).__name__}: {str(e)[:200]}`", thread_ts=thread_ts)
                except Exception:
                    pass
            finally:
                try:
                    client.assistant_threads_setStatus(channel_id=channel_id, thread_ts=thread_ts, status="")
                except Exception:
                    pass
                try:
                    client.reactions_remove(channel=channel_id, name="eyes", timestamp=msg_ts)
                except Exception:
                    pass

        # ==========================================
        # 3. Direct Messages & Channel Thread Auto-Replies
        # ==========================================
        @app.event("message")
        def handle_message(event, say, client):
            # Ignore bot messages and non-standard subtypes (e.g. edits, deletions, joins, leaves)
            subtype = event.get("subtype")
            if event.get("bot_id") or (subtype and subtype not in ["file_share"]):
                return

            current_bot_id = get_bot_id(client)
            user = event.get("user")
            if current_bot_id and user == current_bot_id:
                return

            text = event.get("text", "")
            channel_id = event.get("channel")
            channel_type = event.get("channel_type")
            msg_ts = event.get("ts")
            thread_ts = event.get("thread_ts")

            channel_name = resolve_channel_name(client, channel_id)
            user_name = get_user_display_name(client, user)

            # Record every message across all channels for complete workspace situational awareness
            try:
                orchestrator.slack_memory.record_message(
                    channel_id=channel_id,
                    channel_name=channel_name,
                    user_id=user,
                    user_name=user_name,
                    text=text,
                    ts=msg_ts,
                    thread_ts=thread_ts,
                    is_bot=False,
                    client=client,
                )
            except Exception as e:
                logger.debug(f"Error recording message to slack_memory: {e}")

            # Avoid double responses: if the user explicitly mentioned the bot, app_mention handles it
            if current_bot_id and f"<@{current_bot_id}>" in text:
                return

            # Case A: Direct Messages (DMs)
            if channel_type == "im":
                dm_thread_ts = thread_ts or msg_ts
                try:
                    client.reactions_add(channel=channel_id, name="eyes", timestamp=msg_ts)
                except Exception:
                    pass
                def update_dm_status(step_text: str):
                    try:
                        s = " ".join((step_text or "").split())
                        if len(s) > 48:
                            s = s[:45].rstrip(".") + "..."
                        client.assistant_threads_setStatus(
                            channel_id=channel_id,
                            thread_ts=dm_thread_ts,
                            status=s,
                            loading_messages=[s] if s else [],
                        )
                    except Exception:
                        pass

                update_dm_status(f"Analyzing DM...")
                dm_att = extract_slack_attachments(event.get("files"), status_cb=update_dm_status)
                dm_text = text
                voice_prefix = ""
                if dm_att.get("voice_transcript"):
                    voice_prefix = f"🎙️ _Voice Note:_ \"{dm_att['voice_transcript']}\"\n\n"
                    dm_text = f"{dm_text} {dm_att['voice_transcript']}".strip()
                if not dm_text and (dm_att.get("image_paths") or dm_att.get("attached_file_context")):
                    dm_text = "Analyze the attached file or image."

                dm_ctx = {
                    "user": user,
                    "user_name": user_name,
                    "channel": "im",
                    "thread_ts": dm_thread_ts,
                    "status_callback": update_dm_status,
                }
                if dm_att.get("image_paths"):
                    dm_ctx["image_paths"] = dm_att["image_paths"]
                if dm_att.get("attached_file_context"):
                    dm_ctx["attached_file_context"] = dm_att["attached_file_context"]

                try:
                    response = orchestrator.route_by_channel(
                        "im",
                        dm_text,
                        context=dm_ctx,
                    )
                    formatted_text = SlackFormatter.format_for_slack(voice_prefix + response.get("text", "Done."))
                    clean_reply = clean_thread_reply_text(formatted_text)
                    blocks = clean_blocks_mentions(response.get("blocks"))
                    say_res = None
                    if thread_ts:
                        if blocks:
                            say_res = say(text=clean_reply, blocks=blocks, thread_ts=thread_ts)
                        else:
                            say_res = say(text=clean_reply, thread_ts=thread_ts)
                    else:
                        if blocks:
                            say_res = say(text=clean_reply, blocks=blocks)
                        else:
                            say_res = say(text=clean_reply)

                    upload_response_files(client, channel_id, response.get("file_paths"), thread_ts=thread_ts)

                    # Record bot response in DM
                    try:
                        reply_ts = None
                        if hasattr(say_res, "get"):
                            reply_ts = say_res.get("ts")
                        elif hasattr(say_res, "data") and isinstance(say_res.data, dict):
                            reply_ts = say_res.data.get("ts")
                        if not reply_ts:
                            reply_ts = str(datetime.now(timezone.utc).timestamp())

                        orchestrator.slack_memory.record_message(
                            channel_id=channel_id,
                            channel_name="im",
                            user_id=current_bot_id or "Argus",
                            user_name="Argus",
                            text=clean_reply,
                            ts=reply_ts,
                            thread_ts=dm_thread_ts,
                            is_bot=True,
                            client=client,
                        )
                    except Exception as e:
                        logger.debug(f"Error recording DM bot reply to slack_memory: {e}")
                except Exception as e:
                    logger.exception(f"DM failed: {e}")
                    try:
                        say(text=f"Sorry, I hit an error handling that and could not answer: `{type(e).__name__}: {str(e)[:200]}`")
                    except Exception:
                        pass
                finally:
                    try:
                        client.assistant_threads_setStatus(channel_id=channel_id, thread_ts=dm_thread_ts, status="")
                    except Exception:
                        pass
                    try:
                        client.reactions_remove(channel=channel_id, name="eyes", timestamp=msg_ts)
                    except Exception:
                        pass
                return

            # Case B: Channel Messages
            # If top-level message (not in a thread), process automatically ONLY if it's a file upload in an academic channel
            if not thread_ts or thread_ts == msg_ts:
                if subtype == "file_share" and event.get("files") and channel_name.lower().startswith("academic"):
                    mark_thread_active(channel_id, msg_ts)
                    process_thread_reply(
                        channel_id=channel_id,
                        thread_ts=msg_ts,
                        msg_ts=msg_ts,
                        text=text,
                        user=user,
                        client=client,
                        say=say,
                        files=event.get("files"),
                    )
                return

            # Unmentioned replies are answered only in threads Argus is part of (it replied there,
            # was mentioned there, or the thread is already tracked) - not every thread in the channel.
            if (channel_id, thread_ts) not in active_argus_threads:
                is_participant, _ = get_thread_context_and_participation(
                    client, channel_id, thread_ts, msg_ts, get_bot_id(client)
                )
                if not is_participant:
                    return

            process_thread_reply(
                channel_id=channel_id,
                thread_ts=thread_ts,
                msg_ts=msg_ts,
                text=text,
                user=user,
                client=client,
                say=say,
                files=event.get("files"),
            )

        # ==========================================
        # 4. Interactive Action Buttons
        # ==========================================
        def _find_paused_outreach_run(outreach_id: int):
            for tid in graph.list_interrupted_runs():
                st = graph.get_run_state(tid)
                if st and st.pending_action and st.pending_action.get("id") == outreach_id:
                    return tid
            return None

        @app.action("approve_outreach_action")
        def handle_approve_outreach(ack, body, say):
            ack()
            outreach_id = int(body["actions"][0]["value"])
            user = body.get("user", {}).get("username") or "user"
            # A paused LangGraph run owns the approval when one exists (it records SENT itself);
            # otherwise update the tracker directly. Either way the DRAFT->SENT change happens once.
            tid = _find_paused_outreach_run(outreach_id)
            if tid:
                st = graph.resume_after_approval(tid, action="approve")
                changed = bool(st and st.approval_status == "APPROVED")
                logger.info(f"[LangGraph] Resumed interrupted run '{tid}' on Slack approval.")
            else:
                changed = orchestrator.career_agent.approve_and_send(outreach_id)
            if changed:
                say(f"[Approved] Outreach `#{outreach_id}` marked SENT by @{user} (send it yourself if you haven't). Follow-up due in 5 days.")
            else:
                say(f"Outreach `#{outreach_id}` was not changed: it is no longer a DRAFT (already approved or skipped), or it doesn't exist.")

        @app.action("skip_outreach_action")
        def handle_skip_outreach(ack, body, say):
            ack()
            outreach_id = int(body["actions"][0]["value"])
            tid = _find_paused_outreach_run(outreach_id)
            if tid:
                st = graph.resume_after_approval(tid, action="skip")
                changed = bool(st and st.approval_status == "SKIPPED")
                logger.info(f"[LangGraph] Resumed interrupted run '{tid}' on Slack skip.")
            else:
                changed = orchestrator.career_agent.skip_outreach(outreach_id)
            if changed:
                say(f"[Skipped] Outreach `#{outreach_id}` skipped in the tracker.")
            else:
                say(f"Outreach `#{outreach_id}` was not changed: it is no longer a DRAFT (already approved or skipped), or it doesn't exist.")

        @app.action("edit_outreach_action")
        def handle_edit_outreach(ack, body, say):
            ack()
            outreach_id = int(body["actions"][0]["value"])
            say(f"Reply in thread with your revisions for Outreach ID `#{outreach_id}`.")

        # ==========================================
        # 5. App Home Opened, Interactive Todos & Quick Actions
        # ==========================================
        def refresh_app_home(user_id: str):
            """Refreshes the Slack App Home tab with real-time unified todos, agenda, and status."""
            if not user_id:
                return
            orchestrator._last_slack_user_id = user_id
            try:
                agenda = orchestrator.comms_agent.get_todays_agenda()
                deadlines = orchestrator.academic_agent.get_upcoming_deadlines()
                stats = orchestrator.career_agent.get_pipeline_summary()["stats"]
                todos = orchestrator.todo_manager.get_active_todos()
                completed = orchestrator.todo_manager.get_completed_todos(limit=6)
                view = SlackCardBuilder.build_app_home_view(
                    agenda, deadlines, stats, active_todos=todos, completed_todos=completed
                )
                app.client.views_publish(user_id=user_id, view=view)
            except Exception as e:
                logger.error(f"Error publishing App Home view: {e}")

        def force_home_refresh():
            uid = getattr(orchestrator, '_last_slack_user_id', None)
            if uid:
                refresh_app_home(uid)
                
        orchestrator.trigger_slack_home_refresh = force_home_refresh

        @app.event("app_home_opened")
        def handle_app_home_opened(client, event, logger):
            user_id = event.get("user")
            refresh_app_home(user_id)

        @app.action("open_add_task_modal")
        def handle_open_add_task_modal(ack, body, client):
            ack()
            trigger_id = body.get("trigger_id")
            if trigger_id:
                try:
                    modal = SlackCardBuilder.build_add_task_modal()
                    client.views_open(trigger_id=trigger_id, view=modal)
                except Exception as e:
                    logger.error(f"Error opening add task modal: {e}")

        @app.view("add_task_modal_submit")
        def handle_add_task_modal_submit(ack, body, client, view):
            ack()
            try:
                values = view.get("state", {}).get("values", {})
                title = values.get("task_title_block", {}).get("task_title_input", {}).get("value", "").strip()
                context = values.get("task_context_block", {}).get("task_context_input", {}).get("value") or "Personal"
                selected_opt = values.get("task_priority_block", {}).get("task_priority_input", {}).get("selected_option")
                priority = selected_opt.get("value") if selected_opt else "P1_HIGH"
                notes = values.get("task_notes_block", {}).get("task_notes_input", {}).get("value") or ""

                if title:
                    orchestrator.todo_manager.add_task(
                        title=title,
                        source="slack_manual",
                        context=context,
                        priority=priority,
                        notes=notes,
                    )
                user_id = body.get("user", {}).get("id")
                refresh_app_home(user_id)
            except Exception as e:
                logger.error(f"Error processing add task modal submission: {e}")

        @app.action("todo_complete_action")
        def handle_todo_complete(ack, body, client):
            ack()
            try:
                task_id = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                item = orchestrator.todo_manager.complete_task(task_id)
                if item and item.get("email_id"):
                    try:
                        orchestrator.comms_agent.google_workspace.mark_email_as_read(item["email_id"])
                    except Exception as e:
                        logger.warning(f"Could not mark email as read for todo '{task_id}': {e}")

                channel = body.get("channel", {})
                channel_id = channel.get("id") if isinstance(channel, dict) else body.get("channel")
                container = body.get("container", {})
                is_message = container.get("type") == "message" or bool(body.get("message"))
                if channel_id and is_message:
                    try:
                        title_clean = (item.get("title") if item else "Task") or "Task"
                        client.chat_postEphemeral(
                            channel=channel_id,
                            user=user_id,
                            text=f"✅ Marked *{title_clean}* as completed! 🎉",
                        )
                    except Exception:
                        pass

                refresh_app_home(user_id)
            except Exception as e:
                logger.error(f"Error completing todo from Slack: {e}")

        @app.action("todo_uncomplete_action")
        def handle_todo_uncomplete(ack, body, client):
            ack()
            try:
                task_id = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                orchestrator.todo_manager.uncomplete_task(task_id)
                refresh_app_home(user_id)
            except Exception as e:
                logger.error(f"Error uncompleting todo from Slack: {e}")

        @app.action("todo_sync_action")
        def handle_todo_sync(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                # Trigger live sync of CourseWorks and Gmail
                orchestrator.academic_agent.sync_deadlines_to_calendar()
                orchestrator.todo_manager.sync_courseworks_items(orchestrator.academic_agent.get_upcoming_deadlines())
                triage_res = orchestrator.comms_agent.triage_inbox()
                orchestrator.todo_manager.sync_gmail_emails(triage_res.get("threads", []))
                refresh_app_home(user_id)
            except Exception as e:
                logger.error(f"Error syncing todos from Slack: {e}")

        @app.action("todo_mark_read_action")
        def handle_todo_mark_read(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                orchestrator.comms_agent.google_workspace.auto_mark_newsletters_read()
                refresh_app_home(user_id)
            except Exception as e:
                logger.error(f"Error marking newsletters read from Slack: {e}")

        # ==========================================
        # Interactive Gmail Triage, Study Timeblocks, & Langfuse Feedback Actions
        # ==========================================
        def _already_handled(client, ch_id, user_id, status: str, what: str):
            if ch_id and user_id:
                msg = (f"This {what} is no longer available (it may have expired)." if status == "missing"
                       else f"This {what} was already handled (`{status}`); nothing was done.")
                try:
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text=msg)
                except Exception:
                    pass

        @app.action("gmail_send_draft")
        def handle_gmail_send_draft(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                rec, prev = pending_actions.claim(act_key, "sending")
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "email draft")
                    return
                p = rec.get("payload", {})
                to_raw = p.get("from", "")
                m_email = re.search(r"<([^>]+@[^>]+)>", to_raw)
                to_addr = m_email.group(1) if m_email else to_raw.strip()
                subj = p.get("subject", "Re: Follow-up")
                is_reply = bool(p.get("message_id") or p.get("thread_id"))
                if is_reply and not subj.lower().startswith("re:"):
                    subj = f"Re: {subj}"
                res = orchestrator.comms_agent.workspace.send_email(
                    to=to_addr,
                    subject=subj,
                    body=p.get("draft_text", ""),
                    thread_id=p.get("thread_id") or None,
                    approved_by_user=True,
                )
                if res.get("status") != "sent":
                    # Put it back so the user can retry once the problem is fixed.
                    pending_actions.mark_status(act_key, "pending")
                    if ch_id and user_id:
                        client.chat_postEphemeral(
                            channel=ch_id,
                            user=user_id,
                            text=f"Email to *{to_addr}* was NOT sent: {res.get('error') or res.get('status')}. The draft is still pending; you can retry.",
                        )
                    return
                if p.get("message_id"):
                    orchestrator.comms_agent.workspace.mark_email_as_read(p["message_id"])
                pending_actions.mark_status(act_key, "sent")
                if ch_id and user_id:
                    client.chat_postEphemeral(
                        channel=ch_id,
                        user=user_id,
                        text=f"✅ Sent email to *{to_addr}* (`{subj}`).",
                    )
            except Exception as e:
                logger.error(f"Error handling gmail_send_draft: {e}")

        @app.action("gmail_discard_draft")
        def handle_gmail_discard_draft(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                rec, prev = pending_actions.claim(act_key, "discarded")
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "email draft")
                    return
                if ch_id and user_id:
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text="🗑️ Outbound email draft discarded (nothing was sent).")
            except Exception as e:
                logger.error(f"Error handling gmail_discard_draft: {e}")

        @app.action("confirm_solve_assignment")
        def handle_confirm_solve_assignment(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                msg_obj = body.get("message") or {}
                th_ts = msg_obj.get("thread_ts") or msg_obj.get("ts")
                rec, prev = pending_actions.claim(act_key, "solving", from_statuses=("pending", "failed"))
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "solve request")
                    return
                payload_data = rec.get("payload", {})
                target_ch = ch_id or payload_data.get("channel_id")
                target_th = th_ts or payload_data.get("thread_ts")

                if target_ch and user_id:
                    client.chat_postEphemeral(
                        channel=target_ch,
                        user=user_id,
                        text=f"⚙️ Solving *{payload_data.get('target_doc') or 'assignment'}* and generating downloadable PDF & Markdown documents...",
                    )

                def _solve_worker():
                    try:
                        def _status(step_txt: str):
                            try:
                                s = " ".join((step_txt or "").split())
                                if len(s) > 48:
                                    s = s[:45].rstrip(".") + "..."
                                if target_ch and target_th:
                                    client.assistant_threads_setStatus(
                                        channel_id=target_ch, thread_ts=target_th, status=s, loading_messages=[s] if s else []
                                    )
                            except Exception:
                                pass

                        res = orchestrator.academic_agent.execute_confirmed_assignment_solve(
                            payload_data,
                            context={"channel_id": target_ch, "thread_ts": target_th, "user": user_id, "status_callback": _status},
                        )
                        formatted = orchestrator._format_result(res)
                        reply_txt = clean_thread_reply_text(SlackFormatter.format_for_slack(formatted.get("text", "Solution ready.")))
                        blocks = clean_blocks_mentions(formatted.get("blocks"))
                        if target_ch:
                            if blocks:
                                client.chat_postMessage(channel=target_ch, thread_ts=target_th, text=reply_txt, blocks=blocks)
                            else:
                                client.chat_postMessage(channel=target_ch, thread_ts=target_th, text=reply_txt)
                            upload_response_files(client, target_ch, res.get("file_paths"), thread_ts=target_th)
                        pending_actions.mark_status(act_key, "completed")
                    except Exception as worker_err:
                        logger.error(f"Assignment solve worker failed: {worker_err}")
                        pending_actions.mark_status(act_key, "failed")
                        if target_ch:
                            client.chat_postMessage(channel=target_ch, thread_ts=target_th, text=f"❌ Failed to solve assignment: `{worker_err}`")
                    finally:
                        try:
                            if target_ch and target_th:
                                client.assistant_threads_setStatus(channel_id=target_ch, thread_ts=target_th, status="")
                        except Exception:
                            pass

                threading.Thread(target=_solve_worker, daemon=True).start()
            except Exception as e:
                logger.error(f"Error handling confirm_solve_assignment: {e}")

        @app.action("cancel_solve_assignment")
        def handle_cancel_solve_assignment(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                rec, prev = pending_actions.claim(act_key, "cancelled")
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "solve request")
                    return
                if ch_id and user_id:
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text="⏭️ Cancelled assignment solution generation.")
            except Exception as e:
                logger.error(f"Error handling cancel_solve_assignment: {e}")

        @app.action("gmail_snooze_email")
        def handle_gmail_snooze_email(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                rec, prev = pending_actions.claim(act_key, "snoozed")
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "email")
                    return
                p = rec.get("payload", {})
                orchestrator.todo_manager.add_task(
                    title=f"Follow up email: {p.get('subject', 'Inbox Thread')}",
                    source="gmail_snooze",
                    context=p.get("from", "Gmail"),
                    priority="P1_HIGH",
                    notes=f"Snoozed 24h from Slack triage. Message ID: {p.get('message_id', '')}",
                )
                if ch_id and user_id:
                    client.chat_postEphemeral(
                        channel=ch_id,
                        user=user_id,
                        text=f"⏰ Snoozed *{p.get('subject', 'email')}* for 24h and added a follow-up task to your Unified Todo list.",
                    )
            except Exception as e:
                logger.error(f"Error handling gmail_snooze_email: {e}")

        @app.action("gmail_archive_email")
        def handle_gmail_archive_email(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                rec, prev = pending_actions.claim(act_key, "archived")
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "email")
                    return
                p = rec.get("payload", {})
                if p.get("message_id") and not orchestrator.comms_agent.workspace.archive_email(p["message_id"]):
                    pending_actions.mark_status(act_key, "pending")
                    if ch_id and user_id:
                        client.chat_postEphemeral(channel=ch_id, user=user_id, text=f"Could not archive *{p.get('subject', 'email')}* in Gmail (see logs). Nothing changed.")
                    return
                if ch_id and user_id:
                    client.chat_postEphemeral(
                        channel=ch_id,
                        user=user_id,
                        text=f"🗄️ Marked read & archived *{p.get('subject', 'email')}* in Gmail.",
                    )
            except Exception as e:
                logger.error(f"Error handling gmail_archive_email: {e}")

        @app.action("cal_book_study_block")
        def handle_cal_book_study_block(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                rec, prev = pending_actions.claim(act_key, "booking")
                if not rec:
                    _already_handled(client, ch_id, user_id, prev, "study block")
                    return
                p = rec.get("payload", {})
                created = orchestrator.comms_agent.workspace.create_calendar_event(
                    summary=p.get("summary", "Deep Work Study Block"),
                    start_time=p["start_iso"],
                    end_time=p["end_iso"],
                    description=p.get("description", "Focus block booked via Argus."),
                )
                if created.get("status") not in ("created", "exists", "updated"):
                    pending_actions.mark_status(act_key, "pending")
                    if ch_id and user_id:
                        client.chat_postEphemeral(channel=ch_id, user=user_id, text=f"Could not book *{p.get('summary')}*: {created.get('message', 'calendar error')}. You can retry.")
                    return
                pending_actions.mark_status(act_key, "booked")
                link_str = f" · <{created['html_link']}|View on Calendar>" if created.get("html_link") else ""
                if ch_id and user_id:
                    client.chat_postEphemeral(
                        channel=ch_id,
                        user=user_id,
                        text=f"📅 Booked *{p.get('summary')}* (`{p.get('slot_label')}`) on your Argus calendar!{link_str}",
                    )
            except Exception as e:
                logger.error(f"Error handling cal_book_study_block: {e}")

        @app.action("cal_skip_study_block")
        def handle_cal_skip_study_block(ack, body, client):
            ack()
            try:
                from src.services.pending_actions import pending_actions
                act_key = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id")
                ch_id = (body.get("channel") or {}).get("id")
                pending_actions.mark_status(act_key, "skipped")
                if ch_id and user_id:
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text="⏭️ Skipped proposed study block.")
            except Exception as e:
                logger.error(f"Error handling cal_skip_study_block: {e}")

        @app.action("argus_feedback")
        def handle_argus_feedback_native(ack, body, client):
            """Handles Slack's native `context_actions` `feedback_buttons` clicks (`up:<trace_id>` / `down:<trace_id>`)."""
            ack()
            try:
                from src.services.observability import telemetry
                raw_val = (body.get("actions") or [{}])[0].get("value", "")
                is_pos = raw_val.startswith("up:")
                trace_id = raw_val.split(":", 1)[1] if ":" in raw_val else raw_val
                user_id = body.get("user", {}).get("id", "")
                ch_id = (body.get("channel") or {}).get("id", "")
                telemetry.record_feedback(
                    trace_id=trace_id,
                    score=1.0 if is_pos else 0.0,
                    user_id=user_id,
                    channel=ch_id,
                )
                if ch_id and user_id:
                    msg = "Feedback recorded (Helpful)." if is_pos else "Feedback recorded (Needs Work) — logged for telemetry review."
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text=msg)
            except Exception as e:
                logger.debug(f"Native feedback error: {e}")

        @app.action("argus_feedback_up")
        def handle_argus_feedback_up(ack, body, client):
            ack()
            try:
                from src.services.observability import telemetry
                trace_id = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id", "")
                ch_id = (body.get("channel") or {}).get("id", "")
                telemetry.record_feedback(trace_id=trace_id, score=1.0, user_id=user_id, channel=ch_id)
                if ch_id and user_id:
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text="Feedback recorded (Helpful).")
            except Exception as e:
                logger.debug(f"Feedback up error: {e}")

        @app.action("argus_feedback_down")
        def handle_argus_feedback_down(ack, body, client):
            ack()
            try:
                from src.services.observability import telemetry
                trace_id = body["actions"][0]["value"]
                user_id = body.get("user", {}).get("id", "")
                ch_id = (body.get("channel") or {}).get("id", "")
                telemetry.record_feedback(trace_id=trace_id, score=0.0, user_id=user_id, channel=ch_id)
                if ch_id and user_id:
                    client.chat_postEphemeral(channel=ch_id, user=user_id, text="Feedback recorded (Needs Work) — logged for telemetry review.")
            except Exception as e:
                logger.debug(f"Feedback down error: {e}")

        @app.action("home_briefing_action")
        def handle_home_briefing(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                res = orchestrator.comms_agent.get_agenda_response()
                if user_id:
                    SlackCardBuilder.post_payload(client, user_id, res)
            except Exception as e:
                logger.error(f"Error handling home briefing action: {e}")

        @app.action("home_courseworks_action")
        def handle_home_courseworks(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                res = orchestrator.academic_agent.execute("check deadlines")
                if user_id:
                    SlackCardBuilder.post_payload(client, user_id, res)
            except Exception as e:
                logger.error(f"Error handling home courseworks action: {e}")
            except Exception as e:
                logger.error(f"Error handling home courseworks action: {e}")

        @app.action("home_inbox_action")
        def handle_home_inbox(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                res = orchestrator.comms_agent.execute("triage inbox")
                if user_id:
                    client.chat_postMessage(
                        channel=user_id,
                        text=SlackFormatter.format_for_slack(res.get("text", "Inbox zero."))
                    )
            except Exception as e:
                logger.error(f"Error handling home inbox action: {e}")

        @app.action("home_apollo_action")
        def handle_home_apollo(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                res = orchestrator.career_agent.execute("find fresh leads on apollo")
                if user_id:
                    client.chat_postMessage(
                        channel=user_id,
                        text=SlackFormatter.format_for_slack(res.get("text", "No leads discovered."))
                    )
            except Exception as e:
                logger.error(f"Error handling home apollo action: {e}")

        @app.action("home_todo_action")
        def handle_home_todo(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                todo_text = orchestrator.todo_manager.format_slack_todo_list()
                if user_id:
                    client.chat_postMessage(
                        channel=user_id,
                        text=SlackFormatter.format_for_slack(todo_text)
                    )
            except Exception as e:
                logger.error(f"Error handling home todo action: {e}")

        @app.action("home_rules_action")
        def handle_home_rules(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                rules_text = orchestrator.learnings.format_rules_for_slack()
                if user_id:
                    client.chat_postMessage(
                        channel=user_id,
                        text=SlackFormatter.format_for_slack(rules_text)
                    )
            except Exception as e:
                logger.error(f"Error handling home rules action: {e}")

        @app.action("home_logs_action")
        def handle_home_logs(ack, body, client):
            ack()
            try:
                user_id = body.get("user", {}).get("id")
                logs_text = orchestrator.daily_logger.format_logs_for_slack()
                if user_id:
                    client.chat_postMessage(
                        channel=user_id,
                        text=SlackFormatter.format_for_slack(logs_text)
                    )
            except Exception as e:
                logger.error(f"Error handling home logs action: {e}")

        # Trigger background backfill of recent messages across all channels
        try:
            threading.Thread(
                target=orchestrator.slack_memory.backfill_from_slack,
                args=(app.client, 25),
                daemon=True,
                name="slack_backfill_thread",
            ).start()
            logger.info("Initiated background Slack workspace conversation backfill thread.")
        except Exception as e:
            logger.warning(f"Could not start Slack backfill thread: {e}")

        # Background active thread watcher: guarantees thread auto-replies without mentions
        def active_thread_poller():
            """Safety net for thread replies whose Slack events were missed.

            - Starts each thread's watermark at boot time: messages older than this process are
              never treated as new (no replying to old messages after a restart).
            - Polls busy threads often and idle ones rarely; drops threads idle > 48h.
            - Honours Slack rate limits instead of failing silently.
            """
            import time
            from slack_sdk.errors import SlackApiError

            boot_ts = f"{time.time():.6f}"
            watermark: Dict[Tuple[str, str], str] = {}
            next_poll: Dict[Tuple[str, str], float] = {}
            THREAD_TTL = 172800  # 48h

            logger.info("🧵 Active thread watcher running: polling for unmentioned replies...")
            while True:
                try:
                    time.sleep(2.0)
                    now = time.time()
                    current_bot = get_bot_id(app.client)
                    with threads_lock:
                        active_keys = list(active_argus_threads)

                    stale = []
                    for key in active_keys:
                        ch_id, th_ts = key
                        last_activity = float(watermark.get(key) or th_ts or 0)
                        if now - max(last_activity, float(th_ts or 0)) > THREAD_TTL:
                            stale.append(key)
                            continue
                        if next_poll.get(key, 0) > now:
                            continue

                        oldest_ts = watermark.setdefault(key, max(boot_ts, th_ts, key=float))
                        try:
                            replies = app.client.conversations_replies(channel=ch_id, ts=th_ts, oldest=oldest_ts, limit=50)
                        except SlackApiError as api_err:
                            if api_err.response is not None and api_err.response.status_code == 429:
                                retry_after = float(api_err.response.headers.get("Retry-After", 30))
                                logger.warning(f"ActiveThreadPoller rate-limited by Slack; pausing {retry_after:.0f}s.")
                                time.sleep(retry_after)
                                break
                            logger.warning(f"ActiveThreadPoller error for {ch_id}:{th_ts}: {api_err}")
                            next_poll[key] = now + 60
                            continue

                        msgs = replies.get("messages", []) if replies.get("ok") else []
                        newest = oldest_ts
                        for m in msgs:
                            m_ts = m.get("ts")
                            if not m_ts or m_ts == th_ts or float(m_ts) <= float(oldest_ts):
                                continue
                            newest = max(newest, m_ts, key=float)
                            u = m.get("user")
                            m_txt = m.get("text", "")
                            if m.get("bot_id") or (current_bot and u == current_bot):
                                continue
                            if current_bot and f"<@{current_bot}>" in m_txt:
                                continue  # app_mention handles it
                            if m_ts in processed_message_ts:
                                continue
                            logger.info(f"🧵 [ActiveThreadPoller] Detected unmentioned reply in {ch_id}:{th_ts}: '{m_txt[:50]}'")
                            process_thread_reply(
                                channel_id=ch_id,
                                thread_ts=th_ts,
                                msg_ts=m_ts,
                                text=m_txt,
                                user=u,
                                client=app.client,
                                say=None,
                                files=m.get("files"),
                            )
                        watermark[key] = newest
                        idle = now - float(newest)
                        next_poll[key] = now + (3 if idle < 600 else 15 if idle < 7200 else 60)

                    if stale:
                        with threads_lock:
                            for key in stale:
                                active_argus_threads.discard(key)
                                watermark.pop(key, None)
                                next_poll.pop(key, None)
                        save_active_threads()
                except Exception as ex:
                    logger.warning(f"ActiveThreadPoller loop error: {ex}")

        try:
            threading.Thread(
                target=active_thread_poller,
                daemon=True,
                name="active_thread_poller",
            ).start()
            logger.info("Initiated background active thread watcher for unmentioned replies.")
        except Exception as e:
            logger.warning(f"Could not start active thread watcher: {e}")

        return app

    except Exception as e:
        logger.error(f"Failed to create Slack app: {e}")
        return None


def start_slack_socket_mode(app):
    """Starts Socket Mode client to listen without port-forwarding with auto-recovery."""
    if not app:
        logger.info("Skipping Slack Socket Mode listener (tokens not set).")
        return

    import time
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    while True:
        try:
            handler = SocketModeHandler(app, config.SLACK_APP_TOKEN)
            logger.info("⚡️ Slack Socket Mode gateway connected and listening for events...")
            handler.start()
        except KeyboardInterrupt:
            logger.info("Shutting down Slack Socket Mode...")
            break
        except Exception as e:
            logger.warning(f"Slack Socket Mode connection dropped: {e}. Re-establishing in 5s...")
            time.sleep(5)
