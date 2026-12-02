import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Base class for all specialist agents in the swarm."""

    _model_cooldowns: Dict[str, float] = {}

    def __init__(self, name: str, role: str, system_prompt: str):
        self.name = name
        self.role = role
        self.system_prompt = system_prompt
        self._client = None
        self._init_client()

    def _init_client(self):
        """Initializes the Gemini GenAI client with fast single-attempt HTTP options (no hidden 5x SDK backoff)."""
        if config.GEMINI_API_KEY:
            try:
                from google import genai
                from google.genai import types
                self._client = genai.Client(
                    api_key=config.GEMINI_API_KEY,
                    http_options=types.HttpOptions(
                        timeout=18000,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
            except Exception as e:
                logger.warning(f"[{self.name}] Failed to initialize Google GenAI client: {e}")
        else:
            logger.info(f"[{self.name}] GEMINI_API_KEY not configured; running in mock/preview mode.")

    def report_status(self, context: Optional[Dict[str, Any]], step_text: str):
        """Reports a live step-by-step status update to Slack (strictly <= 48 chars per Slack API limit)."""
        if context and callable(context.get("status_callback")) and step_text:
            try:
                clean_step = " ".join(step_text.split())
                if len(clean_step) > 48:
                    clean_step = clean_step[:45].rstrip(".") + "..."
                context["status_callback"](clean_step)
            except Exception:
                pass

    def generate_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Calls the LLM with fast single-attempt primary and parallel failover racing."""
        import time
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from src.utils.slack_formatter import SlackFormatter

        slack_formatting_guidelines = (
            "\n\n[SLACK FORMATTING & VISUAL TYPOGRAPHY RULES]\n"
            "Format your response so it is visually scannable, organized, and never looks like a wall of text:\n"
            "1. Section Headers: Use bold headers on their own line (*1. Core Concept*, *2. Formula & Mechanics*) with a blank line before each section.\n"
            "2. Mathematical Formulas & Equations:\n"
            "   - NEVER write formulas as plain inline prose or nested bullet blobs.\n"
            "   - For key standalone equations or fractions, write a ```latex\\n...\\n``` block (e.g. ```latex\\n\\text{OH Rate} = \\frac{\\text{Budgeted OH Costs}}{\\text{Budgeted Allocation Base}}\\n```), which Argus automatically renders into a crisp typeset LaTeX equation image AND a blockquote formula.\n"
            "   - For short inline formulas or variable multiplications, wrap them in inline code backticks with clean mathematical symbols (e.g. `Direct Costs = Actual Rate × Actual Input`).\n"
            "3. Side-by-Side Comparisons (e.g., Actual vs. Normal vs. Budgeted Costing):\n"
            "   - NEVER use repetitive nested bullets for multi-dimensional comparisons.\n"
            "   - Instead, write a standard Markdown pipe table (`| Costing System | Direct Costs | Overhead Costs |`), which Argus automatically converts into a clean aligned monospace table.\n"
            "4. Bullet Points & Hierarchy:\n"
            "   - Top-level bullets: `• *Key Term:* concise explanation`\n"
            "   - Sub-bullets: indent by 2 spaces (`  ◦ sub-item`)\n"
            "5. Slack Syntax Constraints:\n"
            "   - Bold: *text* (NEVER use double asterisks **text**)\n"
            "   - Links: <URL|text>\n"
            "   - Mentions: Do NOT ping or mention the user using @ or <@...>\n"
        )
        user_ctx = (context or {}).get("user_context", "")
        user_block = f"\n\n{user_ctx}\n" if user_ctx else ""
        rules_ctx = (context or {}).get("rules_context", "")
        rules_block = f"\n\n{rules_ctx}\n" if rules_ctx else ""
        thread_ctx = (context or {}).get("thread_context", "")
        thread_block = f"\n\n[RECENT THREAD CONVERSATION]\n{thread_ctx}\n" if thread_ctx else ""
        cross_channel_ctx = (context or {}).get("cross_channel_context", "")
        cross_channel_block = f"\n\n{cross_channel_ctx}\n" if cross_channel_ctx else ""

        # Keep only compact metadata (avoid duplicating thread_context/rules_context/user_context/image_paths)
        meta_ctx = {
            k: v for k, v in (context or {}).items()
            if k in {"user_name", "channel"} and v
        }
        full_prompt = (
            f"System: {self.system_prompt}{slack_formatting_guidelines}"
            f"{rules_block}{user_block}{thread_block}{cross_channel_block}"
            f"\n\nMetadata: {meta_ctx}\n\nUser Request: {user_prompt}"
        )

        if self._client:
            contents = [full_prompt]
            if context and "image_paths" in context:
                try:
                    from PIL import Image
                    for path in context["image_paths"][:2]:
                        try:
                            img = Image.open(path)
                            img.load()  # verify it's readable
                            contents.append(img)
                        except Exception as e:
                            logger.warning(f"Could not load image {path}: {e}")
                except ImportError:
                    logger.warning("PIL not installed, skipping image attachment")

            primary_model = config.GEMINI_MODEL or "gemini-3.8-flash"
            fallback_pool = [
                m for m in [
                    "gemini-3.5-flash-lite",
                    "gemini-flash-lite-latest",
                    "gemini-3.6-flash",
                ]
                if m != primary_model
            ]

            now_ts = time.time()
            t_start = time.time()
            last_err = None
            from src.services.observability import telemetry
            ch_name = str((context or {}).get("channel", ""))
            u_name = str((context or {}).get("user_name", ""))
            cit_count = len((context or {}).get("_grounded_results", []) or [])

            # 1. Try primary model first if not currently on cooldown
            if self._model_cooldowns.get(primary_model, 0) <= now_ts:
                try:
                    if not (context and context.get("_custom_gen_status_sent")):
                        self.report_status(context, f"Synthesizing with {primary_model}...")
                    response = self._client.models.generate_content(
                        model=primary_model,
                        contents=contents,
                    )
                    if response and response.text:
                        tid = telemetry.record_generation(
                            agent=self.name,
                            model=primary_model,
                            latency_ms=(time.time() - t_start) * 1000.0,
                            prompt_preview=user_prompt,
                            response_preview=response.text,
                            status="ok",
                            fallback_used=False,
                            channel=ch_name,
                            user_name=u_name,
                            citations_count=cit_count,
                        )
                        if context is not None:
                            context["_last_trace_id"] = tid
                        return SlackFormatter.format_for_slack(response.text)
                except Exception as e:
                    last_err = e
                    err_str = str(e)
                    logger.warning(f"[{self.name}] Primary model '{primary_model}' failed: {e}")
                    if any(code in err_str for code in ["503", "UNAVAILABLE", "429", "DEADLINE_EXCEEDED"]):
                        self._model_cooldowns[primary_model] = time.time() + 90.0

            # 2. Race independent fallback models in parallel (text-only) so first 200 OK wins immediately
            self.report_status(context, "Racing backup Gemini models...")

            def _call_fallback(model_name: str):
                resp = self._client.models.generate_content(
                    model=model_name,
                    contents=[full_prompt],
                )
                if resp and resp.text:
                    return model_name, resp.text
                raise RuntimeError(f"Empty response from {model_name}")

            executor = ThreadPoolExecutor(max_workers=len(fallback_pool))
            future_to_model = {executor.submit(_call_fallback, m): m for m in fallback_pool}
            try:
                for fut in as_completed(future_to_model, timeout=20):
                    mname = future_to_model[fut]
                    try:
                        winner_model, winner_text = fut.result()
                        logger.info(f"[{self.name}] Parallel failover succeeded via '{winner_model}'")
                        tid = telemetry.record_generation(
                            agent=self.name,
                            model=winner_model,
                            latency_ms=(time.time() - t_start) * 1000.0,
                            prompt_preview=user_prompt,
                            response_preview=winner_text,
                            status="ok",
                            fallback_used=True,
                            channel=ch_name,
                            user_name=u_name,
                            citations_count=cit_count,
                        )
                        if context is not None:
                            context["_last_trace_id"] = tid
                        executor.shutdown(wait=False, cancel_futures=True)
                        return SlackFormatter.format_for_slack(winner_text)
                    except Exception as fe:
                        last_err = fe
                        logger.warning(f"[{self.name}] Fallback model '{mname}' failed: {fe}")
            except Exception as timeout_err:
                last_err = timeout_err
                logger.warning(f"[{self.name}] Parallel failover race timed out: {timeout_err}")
            finally:
                executor.shutdown(wait=False, cancel_futures=True)

            logger.error(f"[{self.name}] All Gemini models failed. Falling back to deterministic response: {last_err}")
            tid = telemetry.record_generation(
                agent=self.name,
                model=primary_model,
                latency_ms=(time.time() - t_start) * 1000.0,
                prompt_preview=user_prompt,
                response_preview="[deterministic_fallback]",
                status="error",
                fallback_used=True,
                channel=ch_name,
                user_name=u_name,
                citations_count=cit_count,
                error=str(last_err),
            )
            if context is not None:
                context["_last_trace_id"] = tid
            return SlackFormatter.format_for_slack(self.fallback_response(user_prompt, context))

        return SlackFormatter.format_for_slack(self.fallback_response(user_prompt, context))

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str = "audio/mp4") -> str:
        """Transcribes a Slack voice clip or audio attachment using Gemini multimodal audio."""
        if not self._client or not audio_bytes:
            return ""
        try:
            from google.genai import types
            part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
            for model_name in [config.GEMINI_MODEL or "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]:
                try:
                    resp = self._client.models.generate_content(
                        model=model_name,
                        contents=["Transcribe this voice note accurately and concisely. Output only the spoken text.", part],
                    )
                    if resp and resp.text:
                        return resp.text.strip()
                except Exception as e:
                    logger.warning(f"[{self.name}] Audio transcription failed on {model_name}: {e}")
        except Exception as e:
            logger.warning(f"[{self.name}] Audio transcription setup error: {e}")
        return ""

    @abstractmethod
    def fallback_response(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> str:
        """Deterministic response returned when API key is not yet set up."""
        pass

    @abstractmethod
    def execute(self, user_prompt: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Main execution entrypoint for this specialist."""
        pass
