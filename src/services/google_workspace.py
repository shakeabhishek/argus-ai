import base64
import hashlib
import json
import logging
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from config import config
from src.utils.event_filters import is_office_hours

logger = logging.getLogger(__name__)


def _same_instant(a: Optional[str], b: Optional[str]) -> bool:
    """True when two ISO datetimes (or all-day dates) denote the same start."""
    if not a or not b:
        return False
    try:
        da = datetime.fromisoformat(str(a).replace("Z", "+00:00"))
        db = datetime.fromisoformat(str(b).replace("Z", "+00:00"))
        if (da.tzinfo is None) != (db.tzinfo is None):
            return da.replace(tzinfo=None) == db.replace(tzinfo=None)
        return da == db
    except Exception:
        return str(a)[:16] == str(b)[:16]


class GoogleWorkspaceClient:
    """Universal Google Calendar and Gmail client.
    
    Supports:
    - OAuth2 Token loading and automatic token refresh
    - Google Calendar API: agenda retrieval, conflict detection, tight turnaround alerts
    - Gmail API: unread message retrieval, priority triage, automated reply draft creation
    - Never fabricates data: when credentials are missing or a call fails, results are empty
      or carry status 'failed' so callers can report the failure.
    """

    SCOPES = [
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/gmail.modify",
    ]

    CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"
    GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
    TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"

    def __init__(
        self,
        credentials_file: Optional[Path] = None,
        token_file: Optional[Path] = None,
        synced_events_file: Optional[Path] = None,
        mock_mode: bool = False,
    ):
        self.mock_mode = mock_mode
        self.credentials_file = credentials_file or config.GOOGLE_CREDENTIALS_FILE
        self.token_file = token_file or config.GOOGLE_TOKEN_FILE
        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = config.GOOGLE_REFRESH_TOKEN or None
        self.client_id: Optional[str] = config.GOOGLE_CLIENT_ID or None
        self.client_secret: Optional[str] = config.GOOGLE_CLIENT_SECRET or None
        self.synced_events_file = synced_events_file or (config.DATA_DIR / "synced_calendar_events.json")
        self._synced_events = self._load_synced_events()

        # Secondary Academic Google Account (e.g. Columbia University LionMail)
        self.academic_token_file = config.DATA_DIR / "academic_token.json"
        if not self.academic_token_file.exists() and (config.BASE_DIR / "academic_token.json").exists():
            self.academic_token_file = config.BASE_DIR / "academic_token.json"
        self.academic_access_token: Optional[str] = None
        self.academic_refresh_token: Optional[str] = None
        self.has_academic_account: bool = False

        if not self.mock_mode:
            self._load_tokens()

    def _load_synced_events(self) -> Dict[str, Any]:
        """Loads persistent record of synced events to guarantee idempotency across daemon restarts."""
        if self.synced_events_file.exists():
            try:
                return json.loads(self.synced_events_file.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"Could not load synced events file: {e}")
        return {}

    def _save_synced_events(self):
        """Persists synced event records to disk."""
        try:
            self.synced_events_file.parent.mkdir(parents=True, exist_ok=True)
            self.synced_events_file.write_text(json.dumps(self._synced_events, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to save synced events: {e}")

    def _load_tokens(self):
        """Loads cached OAuth2 tokens from token.json or config if available."""
        if self.token_file.exists():
            try:
                data = json.loads(self.token_file.read_text(encoding="utf-8"))
                self.access_token = data.get("access_token")
                self.refresh_token = data.get("refresh_token") or self.refresh_token
                self.client_id = data.get("client_id") or self.client_id
                self.client_secret = data.get("client_secret") or self.client_secret
            except Exception as e:
                logger.warning(f"Failed to read {self.token_file}: {e}")

        # Check secondary academic token
        if self.academic_token_file.exists():
            try:
                acad_data = json.loads(self.academic_token_file.read_text(encoding="utf-8"))
                self.academic_access_token = acad_data.get("access_token") or acad_data.get("token")
                self.academic_refresh_token = acad_data.get("refresh_token")
                self.has_academic_account = bool(self.academic_access_token or self.academic_refresh_token)
                if self.has_academic_account:
                    logger.info("Loaded secondary Academic Google Workspace account (Columbia LionMail).")
            except Exception as e:
                logger.warning(f"Failed to read academic token file: {e}")

        # Try to read client credentials from credentials.json
        if not self.client_id and self.credentials_file.exists():
            try:
                cred_data = json.loads(self.credentials_file.read_text(encoding="utf-8"))
                installed = cred_data.get("installed") or cred_data.get("web") or {}
                self.client_id = installed.get("client_id")
                self.client_secret = installed.get("client_secret")
            except Exception as e:
                logger.debug(f"Could not parse credentials file: {e}")

    @property
    def is_authenticated(self) -> bool:
        """Returns True if a live access token or refresh token is present and mock_mode is False."""
        if self.mock_mode:
            return False
        return bool(self.access_token or (self.refresh_token and self.client_id and self.client_secret))

    def refresh_access_token(self) -> bool:
        """Refreshes an expired OAuth2 access token using the refresh token."""
        if not (self.refresh_token and self.client_id and self.client_secret):
            return False

        payload = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": self.refresh_token,
            "grant_type": "refresh_token",
        }
        data = urllib.parse.urlencode(payload).encode("utf-8")
        req = urllib.request.Request(self.TOKEN_ENDPOINT, data=data, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                self.access_token = result.get("access_token")
                token_data = {
                    "access_token": self.access_token,
                    "refresh_token": self.refresh_token,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                }
                self.token_file.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
                logger.info("Successfully refreshed Google Workspace access token.")
                return True
        except Exception as e:
            logger.warning(f"Failed to refresh Google OAuth access token: {e}")
            return False

    def refresh_academic_access_token(self) -> bool:
        """Refreshes an expired OAuth2 access token for the secondary academic account."""
        if not (self.academic_refresh_token and self.client_id and self.client_secret):
            return False

        payload = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": self.academic_refresh_token,
            "grant_type": "refresh_token",
        }
        data = urllib.parse.urlencode(payload).encode("utf-8")
        req = urllib.request.Request(self.TOKEN_ENDPOINT, data=data, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                self.academic_access_token = result.get("access_token")
                if self.academic_token_file.exists():
                    try:
                        curr = json.loads(self.academic_token_file.read_text(encoding="utf-8"))
                        curr["access_token"] = self.academic_access_token
                        self.academic_token_file.write_text(json.dumps(curr, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                logger.info("Successfully refreshed Academic Google Workspace access token.")
                return True
        except Exception as e:
            logger.warning(f"Failed to refresh Academic Google OAuth access token: {e}")
            return False

    def _authorized_request(
        self,
        url: str,
        method: str = "GET",
        payload: Optional[Dict[str, Any]] = None,
        token: Optional[str] = None,
    ) -> Optional[Any]:
        """Performs an authorized HTTP request with token expiration recovery."""
        active_tok = token or self.access_token
        if not active_tok:
            if token is None and not self.refresh_access_token():
                return None
            active_tok = token or self.access_token

        headers = {
            "Authorization": f"Bearer {active_tok}",
            "Accept": "application/json",
            "User-Agent": "Argus-AI-Swarm/1.0",
        }
        data = json.dumps(payload).encode("utf-8") if payload else None
        if payload:
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                if not raw:
                    return {"status": "ok", "code": resp.status}
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401:  # Expired token
                logger.info("Access token expired (401). Attempting refresh...")
                refreshed = self.refresh_academic_access_token() if token else self.refresh_access_token()
                new_tok = self.academic_access_token if token else self.access_token
                if refreshed and new_tok:
                    headers["Authorization"] = f"Bearer {new_tok}"
                    req = urllib.request.Request(url, data=data, headers=headers, method=method)
                    try:
                        with urllib.request.urlopen(req, timeout=10) as resp:
                            raw = resp.read()
                            if not raw:
                                return {"status": "ok", "code": resp.status}
                            return json.loads(raw.decode("utf-8"))
                    except Exception as retry_err:
                        logger.warning(f"Google Workspace request failed after token refresh on {url}: {retry_err}")
                        return None
            logger.warning(f"Google Workspace request error on {url}: {e}")
            return None
        except Exception as err:
            logger.warning(f"Google Workspace connection error: {err}")
            return None

    # --------------------------------------------------------------------------
    # Google Calendar Operations
    # --------------------------------------------------------------------------

    def _fetch_calendar_list(self) -> Optional[List[Dict[str, Any]]]:
        """Calendar list, or None when the request failed (so callers can tell failure from 'none')."""
        if not self.is_authenticated:
            return None
        res = self._authorized_request(f"{self.CALENDAR_API_BASE}/users/me/calendarList")
        if res and "items" in res:
            return res["items"]
        return None

    def list_user_calendars(self) -> List[Dict[str, Any]]:
        """Retrieves list of all calendars accessible by the user."""
        return self._fetch_calendar_list() or []

    def get_calendar_by_name(self, name: str = "Argus") -> Optional[Dict[str, Any]]:
        """Finds a calendar matching the given name (case-insensitive)."""
        calendars = self.list_user_calendars()
        for cal in calendars:
            if cal.get("summary", "").strip().lower() == name.strip().lower():
                return cal
        return None

    def get_target_calendar_id(self, preferred_name: str = "Argus") -> str:
        """Returns the ID of the preferred calendar (e.g. 'Argus').

        Falls back to 'primary' only when the calendar list was fetched successfully and
        the preferred calendar truly does not exist. A transient list failure reuses the
        last resolved ID instead, so a blip never re-creates a whole batch on 'primary'.
        """
        cache = self.__dict__.setdefault("_target_cal_cache", {})
        key = preferred_name.strip().lower()
        calendars = self._fetch_calendar_list()
        if calendars is not None:
            for cal in calendars:
                if cal.get("summary", "").strip().lower() == key and cal.get("id"):
                    cache[key] = cal["id"]
                    return cal["id"]
            cache[key] = "primary"
            return "primary"
        if key in cache:
            return cache[key]
        # Last resort: the calendar this client has synced into before (from the persisted cache).
        known = [str(k).split(":", 1)[0] for k in self._synced_events
                 if "@group.calendar.google.com:" in str(k)]
        if known:
            cid = max(set(known), key=known.count)
            logger.warning(f"Calendar list unavailable; reusing last known '{preferred_name}' calendar {cid}.")
            return cid
        logger.warning(f"Calendar list unavailable and no known '{preferred_name}' calendar; using 'primary'.")
        return "primary"

    def check_argus_calendar_status(self) -> Dict[str, Any]:
        """Checks if a dedicated 'Argus' secondary calendar exists in the user's Google Calendar."""
        cal = self.get_calendar_by_name("Argus")
        if cal:
            return {
                "exists": True,
                "id": cal.get("id"),
                "summary": cal.get("summary"),
            }
        return {
            "exists": False,
            "message": "Argus calendar not found.",
        }

    def create_calendar_event(
        self,
        summary: str,
        start_time: str,
        end_time: str,
        description: str = "",
        location: str = "",
        courseworks_id: Optional[str] = None,
        reminders_minutes: Optional[List[int]] = None,
        calendar_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates an event on the user's Google Calendar (defaults to 'Argus' calendar if present, else 'primary').
        
        Features:
        - Configurable popup alerts (default: 24 hours and 3 hours before due time).
        - Idempotent: checks for existing events with identical title/time to avoid duplicates.
        - Returns status 'failed' (never a simulated event) when OAuth is missing or the API errors.
        """
        if reminders_minutes is None:
            reminders_minutes = [1440, 180]  # 24h and 3h before

        overrides = [{"method": "popup", "minutes": m} for m in reminders_minutes]
        start_dt_val = start_time if "T" in start_time else f"{start_time}T09:00:00Z"
        end_dt_val = end_time if "T" in end_time else f"{end_time}T10:00:00Z"

        payload = {
            "summary": summary,
            "description": description,
            "location": location,
            "start": {"dateTime": start_dt_val},
            "end": {"dateTime": end_dt_val},
            "reminders": {
                "useDefault": False,
                "overrides": overrides,
            },
        }
        if courseworks_id:
            payload["extendedProperties"] = {
                "private": {"courseworks_id": str(courseworks_id)}
            }

        target_cal_id = calendar_id or self.get_target_calendar_id("Argus")

        event_key = f"{target_cal_id}:{courseworks_id}" if courseworks_id else None

        if not self.is_authenticated:
            return {
                "status": "failed",
                "summary": summary,
                "start": start_time,
                "calendar_id": target_cal_id,
                "message": "Google Calendar is not authenticated (token missing or expired); nothing was created.",
            }

        if event_key and event_key in self._synced_events:
            cached = self._synced_events[event_key]
            cached_id = str(cached.get("id", ""))
            if cached_id and not cached_id.startswith("sim_cal_"):
                if _same_instant(cached.get("start"), start_time):
                    return {
                        "status": "exists",
                        "id": cached_id,
                        "summary": summary,
                        "start": start_time,
                        "calendar_id": target_cal_id,
                        "message": f"Event already recorded as synced to calendar '{target_cal_id}'.",
                    }
                # The source item moved (e.g. a CourseWorks due date changed): move the event.
                patch_url = f"{self.CALENDAR_API_BASE}/calendars/{urllib.parse.quote(target_cal_id)}/events/{urllib.parse.quote(cached_id)}"
                res = self._authorized_request(patch_url, method="PATCH", payload={
                    "summary": summary,
                    "start": payload["start"],
                    "end": payload["end"],
                })
                if res and "id" in res:
                    cached.update({"start": start_time, "end": end_time, "summary": summary,
                                   "synced_at": datetime.now(timezone.utc).isoformat()})
                    self._save_synced_events()
                    return {
                        "status": "updated",
                        "id": res["id"],
                        "summary": summary,
                        "html_link": res.get("htmlLink", ""),
                        "start": start_time,
                        "end": end_time,
                        "calendar_id": target_cal_id,
                    }
                # Event was deleted on the calendar side (or patch failed): fall through and recreate.
                logger.info(f"Cached event {cached_id} could not be updated; recreating '{summary}'.")

        # Duplicate check: same title AND same start time (a recurring title on another day is not a duplicate)
        try:
            check_url = f"{self.CALENDAR_API_BASE}/calendars/{urllib.parse.quote(target_cal_id)}/events?q={urllib.parse.quote(summary[:40])}&singleEvents=true"
            existing = self._authorized_request(check_url)
            for ev in (existing or {}).get("items", []):
                ev_start = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date")
                if ev.get("summary") == summary and _same_instant(ev_start, start_time):
                    if event_key:
                        self._synced_events[event_key] = {"id": ev.get("id"), "summary": summary, "start": start_time, "end": end_time, "calendar_id": target_cal_id}
                        self._save_synced_events()
                    return {
                        "status": "exists",
                        "id": ev.get("id"),
                        "summary": summary,
                        "html_link": ev.get("htmlLink", ""),
                        "start": start_time,
                        "calendar_id": target_cal_id,
                        "message": f"Event already exists on Google Calendar '{target_cal_id}'.",
                    }
        except Exception as e:
            logger.debug(f"Calendar duplicate check warning: {e}")

        url = f"{self.CALENDAR_API_BASE}/calendars/{urllib.parse.quote(target_cal_id)}/events"
        res = self._authorized_request(url, method="POST", payload=payload)
        if res and "id" in res:
            if event_key:
                self._synced_events[event_key] = {
                    "id": res["id"],
                    "summary": summary,
                    "start": start_time,
                    "end": end_time,
                    "calendar_id": target_cal_id,
                    "synced_at": datetime.now(timezone.utc).isoformat(),
                }
                self._save_synced_events()
            return {
                "status": "created",
                "id": res["id"],
                "summary": summary,
                "html_link": res.get("htmlLink", ""),
                "start": start_time,
                "end": end_time,
                "calendar_id": target_cal_id,
            }

        return {
            "status": "failed",
            "summary": summary,
            "start": start_time,
            "calendar_id": target_cal_id,
            "message": "Google Calendar rejected the create request (see #argus-logs / container logs).",
        }

    def delete_calendar_event(self, event_id: str, calendar_id: Optional[str] = None) -> bool:
        """Deletes an event from Google Calendar and purges it from local sync cache."""
        target_cal_id = calendar_id or self.get_target_calendar_id("Argus")
        success = False

        if self.is_authenticated:
            url = f"{self.CALENDAR_API_BASE}/calendars/{urllib.parse.quote(target_cal_id)}/events/{urllib.parse.quote(event_id)}"
            res = self._authorized_request(url, method="DELETE")
            if res and res.get("status") == "ok":
                success = True
                logger.info(f"Successfully deleted event '{event_id}' from Google Calendar '{target_cal_id}'.")

        # Purge from _synced_events cache if present
        keys_to_remove = [k for k, v in self._synced_events.items() if v.get("id") == event_id]
        if keys_to_remove:
            for k in keys_to_remove:
                del self._synced_events[k]
            self._save_synced_events()

        return success

    def sync_courseworks_items_to_calendar(
        self,
        items: List[Dict[str, Any]],
        calendar_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Converts upcoming CourseWorks items (deadlines, readings, quizzes) into Google Calendar events.
        
        Features:
        - Defaults to the dedicated 'Argus' secondary calendar if available.
        - Formats titles with clean emoji badges (📝 Assignment, 📖 Reading, 🧪 Quiz, 🎓 Class Session).
        - Automatically creates 1-hour focus/deadline blocks before assignment due dates.
        - Sets 24-hour and 3-hour reminder notifications.
        - Idempotent: checks for duplicates before inserting.
        """
        target_cal_id = calendar_id or self.get_target_calendar_id("Argus")
        created = []
        already_present = []
        failed = []

        for item in items:
            title = item.get("title") or "Coursework Event"
            course = item.get("course") or "Columbia Coursework"
            category = item.get("category", "ASSIGNMENT")
            due_at = item.get("due_at") or item.get("start_at")
            end_at = item.get("end_at") or due_at

            if not due_at:
                continue

            # Skip office hours — user does not want these as calendar blockers
            title_lower = title.lower()
            if is_office_hours(title_lower):
                logger.debug(f"Skipping office hours event from calendar sync: {title}")
                continue

            # Format title with category badge
            if category == "QUIZ":
                summary = f"🧪 [{course}] Quiz: {title}"
            elif category == "READING":
                summary = f"📖 [{course}] Reading: {title}"
            elif category == "CLASS_SESSION":
                summary = f"🎓 [{course}] {title}"
            else:
                summary = f"📝 [{course}] Due: {title}"

            try:
                due_dt = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
                if category in ["ASSIGNMENT", "QUIZ", "READING"]:
                    start_dt = due_dt - timedelta(hours=1)
                    start_iso = start_dt.isoformat()
                    end_iso = due_dt.isoformat()
                else:
                    start_iso = due_at
                    end_iso = end_at
            except Exception:
                start_iso = due_at
                end_iso = end_at

            desc_lines = [
                f"Course: {course}",
                f"Category: {category}",
                f"Points: {item.get('points_possible', 'N/A')}",
            ]
            if item.get("url"):
                desc_lines.append(f"CourseWorks Link: {item['url']}")
            if item.get("description"):
                clean_desc = re.sub(r"<[^>]+>", "", item["description"])
                desc_lines.append(f"\nDetails:\n{clean_desc[:300]}")

            description = "\n".join(desc_lines)
            res = self.create_calendar_event(
                summary=summary,
                start_time=start_iso,
                end_time=end_iso,
                description=description,
                courseworks_id=item.get("id"),
                calendar_id=target_cal_id,
            )

            if res.get("status") in ("created", "updated"):
                created.append(res)
            elif res.get("status") == "exists":
                already_present.append(res)
            else:
                failed.append({"summary": summary, "error": res.get("message", "unknown")})

        return {
            "status": "success",
            "calendar_id": target_cal_id,
            "total_items": len(items),
            "events_created": len(created),
            "events_already_existed": len(already_present),
            "events_failed": len(failed),
            "created": created,
            "existing": already_present,
        }

    def _get_user_agenda_calendars(self) -> List[Dict[str, str]]:
        """Returns all calendars belonging to the user (all owned calendars + selected personal event feeds
        like Partiful, Luma, and Cohort calendars), excluding public holiday feeds and other people's shared calendars."""
        calendars = self.list_user_calendars()
        selected: List[Dict[str, str]] = []
        seen_ids = set()

        for c in calendars:
            cid = str(c.get("id") or "")
            if not cid or cid in seen_ids:
                continue
            summary = str(c.get("summary") or cid)
            s_low = summary.lower()
            role = str(c.get("accessRole") or "").lower()
            is_primary = bool(c.get("primary"))
            is_selected = bool(c.get("selected", True))

            # Skip holiday feeds and birthdays auto-feeds
            if "holiday" in s_low or "#holiday@" in cid.lower():
                continue

            # Always include owned/primary calendars (Personal primary, Argus, Fall 2026 Classes, etc.)
            if is_primary or role == "owner":
                label = "Personal" if is_primary else summary
                selected.append({"id": cid, "name": label, "is_primary": is_primary})
                seen_ids.add(cid)
                continue

            # Include selected personal event/social/cohort feeds (Partiful, Luma, Columbia Shared, etc.),
            # while skipping other people's personal Gmail calendars (e.g. another person's @gmail.com)
            if is_selected:
                is_other_person_gmail = bool(re.match(r"^[^@]+@gmail\.com$", cid.lower()))
                if not is_other_person_gmail:
                    selected.append({"id": cid, "name": summary, "is_primary": False})
                    seen_ids.add(cid)

        if not selected:
            selected.append({"id": "primary", "name": "Personal", "is_primary": True})
        return selected

    @staticmethod
    def _deduplicate_calendar_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Deduplicates overlapping mirrors of the same event across calendars (e.g., Partiful vs Primary,
        or Argus detailed lecture vs generic Fall 2026 Classes block), keeping the richest entry."""
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(getattr(config, "USER_TIMEZONE", "America/New_York"))

        def _norm_start_minute(s: str) -> str:
            if not s:
                return ""
            if "T" not in s:
                return s[:10]
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
                return dt.strftime("%Y-%m-%dT%H:%M")
            except Exception:
                return s[:16]

        def _norm_tokens(title: str) -> set:
            t = re.sub(r"\|\s*(?:partiful|luma)\s*$", "", title or "", flags=re.IGNORECASE)
            t = re.sub(r"[^a-z0-9\s]", " ", t.lower())
            stop = {"section", "001", "002", "003", "004", "005", "fa2026", "fall", "2026", "half", "term", "full", "lecture", "session", "due", "quiz", "and", "the", "for", "of"}
            return {w for w in t.split() if len(w) >= 3 and w not in stop}

        def _richness(ev: Dict[str, Any]) -> int:
            score = 0
            cal_n = (ev.get("calendar_name") or "").lower()
            t = ev.get("title") or ""
            if "argus" in cal_n and ("lecture" in t.lower() or "prototype" in t.lower()):
                score += 20
            if cal_n == "personal":
                score += 15
            if ev.get("location"):
                score += 5
            if ev.get("meet_link"):
                score += 5
            if "section 0" not in t.lower() and "waitlisted" not in t.lower():
                score += 4
            return score

        deduped: List[Dict[str, Any]] = []
        for ev in events:
            st_key = _norm_start_minute(str(ev.get("start") or ""))
            ev_toks = _norm_tokens(ev.get("title") or "")
            merged = False
            for idx, existing in enumerate(deduped):
                if _norm_start_minute(str(existing.get("start") or "")) != st_key:
                    continue
                ex_toks = _norm_tokens(existing.get("title") or "")
                overlap = ev_toks & ex_toks
                if overlap and (len(overlap) >= 2 or len(overlap) / max(1, min(len(ev_toks), len(ex_toks))) >= 0.5):
                    # Keep the richer event
                    if _richness(ev) > _richness(existing):
                        deduped[idx] = ev
                    merged = True
                    break
            if not merged:
                deduped.append(ev)
        return deduped

    @staticmethod
    def _other_attendees(item: Dict[str, Any]) -> List[str]:
        """People on the invite other than the user (rooms and resources excluded)."""
        people = []
        for a in item.get("attendees") or []:
            if a.get("self") or a.get("resource") or str(a.get("email", "")).endswith("resource.calendar.google.com"):
                continue
            people.append(a.get("displayName") or a.get("email") or "")
        return [p for p in people if p]

    def get_calendar_events_for_date(self, target_date: Any = None, days: int = 1) -> List[Dict[str, Any]]:
        """Retrieves deduplicated calendar events across all of the user's calendars (Personal, Argus,
        Classes, Partiful, Luma, Cohort, and secondary Academic account if connected) in local timezone."""
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(getattr(config, "USER_TIMEZONE", "America/New_York"))
        now = datetime.now(tz)
        if target_date is None:
            d = now.date()
        elif isinstance(target_date, datetime):
            d = target_date.astimezone(tz).date() if target_date.tzinfo else target_date.date()
        elif isinstance(target_date, str):
            try:
                d = datetime.strptime(target_date[:10], "%Y-%m-%d").date()
            except Exception:
                d = now.date()
        else:
            d = target_date

        span_days = max(1, min(int(days or 1), 14))
        start_dt = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tz)
        end_d = d + timedelta(days=span_days - 1)
        end_dt = datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=tz)
        start_of_day = start_dt.isoformat()
        end_of_day = end_dt.isoformat()

        if self.is_authenticated:
            params = {
                "timeMin": start_of_day,
                "timeMax": end_of_day,
                "singleEvents": "true",
                "orderBy": "startTime",
            }
            cals_to_check = self._get_user_agenda_calendars()

            events = []
            for cal in cals_to_check:
                cid = cal["id"]
                cname = cal["name"]
                url = f"{self.CALENDAR_API_BASE}/calendars/{urllib.parse.quote(cid)}/events?{urllib.parse.urlencode(params)}"
                res = self._authorized_request(url)
                if res and "items" in res:
                    for item in res["items"]:
                        if item.get("status") == "cancelled":
                            continue
                        start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date")
                        end = item.get("end", {}).get("dateTime") or item.get("end", {}).get("date")
                        events.append({
                            "id": item.get("id"),
                            "calendar_id": cid,
                            "calendar_name": cname,
                            "title": item.get("summary", "Untitled Event"),
                            "start": start,
                            "end": end,
                            "location": item.get("location") or item.get("hangoutLink") or "",
                            "description": item.get("description", ""),
                            "meet_link": item.get("hangoutLink", ""),
                            "organizer": item.get("organizer", {}).get("displayName") or item.get("organizer", {}).get("email", ""),
                            "attendees": self._other_attendees(item),
                            "recurring": bool(item.get("recurringEventId") or item.get("recurrence")),
                        })

            # Also merge secondary Academic/LionMail calendar if authenticated
            if self.academic_access_token or self.academic_refresh_token:
                url = f"{self.CALENDAR_API_BASE}/calendars/primary/events?{urllib.parse.urlencode(params)}"
                res_a = self._authorized_request(url, token=self.academic_access_token)
                if res_a and "items" in res_a:
                    for item in res_a["items"]:
                        if item.get("status") == "cancelled":
                            continue
                        start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date")
                        end = item.get("end", {}).get("dateTime") or item.get("end", {}).get("date")
                        events.append({
                            "id": item.get("id"),
                            "calendar_id": "academic_primary",
                            "calendar_name": "Columbia",
                            "title": item.get("summary", "Untitled Event"),
                            "start": start,
                            "end": end,
                            "location": item.get("location") or item.get("hangoutLink") or "",
                            "description": item.get("description", ""),
                            "meet_link": item.get("hangoutLink", ""),
                            "organizer": item.get("organizer", {}).get("displayName") or item.get("organizer", {}).get("email", ""),
                            "attendees": self._other_attendees(item),
                            "recurring": bool(item.get("recurringEventId") or item.get("recurrence")),
                        })

            if events:
                events = self._deduplicate_calendar_events(events)
                events.sort(key=lambda x: str(x.get("start") or ""))
                return events
            return []

        logger.warning("Google Calendar API returned no events (auth may have expired). Returning empty agenda.")
        return []

    def get_todays_calendar_events(self) -> List[Dict[str, Any]]:
        """Retrieves today's calendar events across all user calendars in America/New_York."""
        return self.get_calendar_events_for_date(target_date=None, days=1)

    def get_upcoming_calendar_events(self, days_ahead: int = 7) -> List[Dict[str, Any]]:
        """Retrieves upcoming calendar events across all user calendars up to days_ahead."""
        if self.is_authenticated:
            return self.get_calendar_events_for_date(target_date=None, days=max(1, days_ahead + 1))

        logger.warning("Google Calendar API returned no upcoming events. Returning empty list.")
        return []

    def analyze_calendar_schedule(self, events: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Analyzes schedule for overlapping conflicts, back-to-back tight turnarounds, and focus time."""
        evs = events if events is not None else self.get_todays_calendar_events()
        conflicts = []
        tight_turnarounds = []

        for i in range(len(evs) - 1):
            curr_ev = evs[i]
            next_ev = evs[i + 1]

            curr_end = curr_ev.get("end") or ""
            next_start = next_ev.get("start") or ""

            try:
                # Compare timestamps
                c_end_dt = datetime.fromisoformat(curr_end.replace("Z", "+00:00"))
                n_start_dt = datetime.fromisoformat(next_start.replace("Z", "+00:00"))

                diff_minutes = (n_start_dt - c_end_dt).total_seconds() / 60.0

                if diff_minutes < 0:
                    conflicts.append({
                        "event_a": curr_ev["title"],
                        "event_b": next_ev["title"],
                        "overlap_minutes": abs(diff_minutes),
                    })
                elif diff_minutes <= 10:
                    tight_turnarounds.append({
                        "from_event": curr_ev["title"],
                        "to_event": next_ev["title"],
                        "buffer_minutes": round(diff_minutes, 1),
                    })
            except Exception:
                # Fallback string comparison for time_human
                if curr_ev.get("time_human", "").endswith("11:30 AM") and next_ev.get("time_human", "").startswith("11:30 AM"):
                    tight_turnarounds.append({
                        "from_event": curr_ev["title"],
                        "to_event": next_ev["title"],
                        "buffer_minutes": 0,
                    })

        return {
            "total_events": len(evs),
            "conflicts": conflicts,
            "tight_turnarounds": tight_turnarounds,
            "has_conflicts": len(conflicts) > 0,
            "has_tight_buffers": len(tight_turnarounds) > 0,
        }

    # --------------------------------------------------------------------------
    # Gmail Inbox & Priority Classifier
    # --------------------------------------------------------------------------

    def get_unread_emails(self, max_results: int = 10) -> List[Dict[str, Any]]:
        """Fetches recent unread emails from primary Gmail and secondary Academic account if configured."""
        emails = []
        if self.is_authenticated:
            query = "is:unread label:INBOX"
            url = f"{self.GMAIL_API_BASE}/messages?q={urllib.parse.quote(query)}&maxResults={max_results}"
            res = self._authorized_request(url)
            if res and "messages" in res:
                for msg_ref in res["messages"]:
                    mid = msg_ref["id"]
                    msg_data = self._authorized_request(f"{self.GMAIL_API_BASE}/messages/{mid}?format=metadata")
                    if msg_data:
                        headers = {h["name"].lower(): h["value"] for h in msg_data.get("payload", {}).get("headers", [])}
                        emails.append({
                            "id": mid,
                            "subject": headers.get("subject", "No Subject"),
                            "from": headers.get("from", "Unknown Sender"),
                            "date": headers.get("date", ""),
                            "snippet": msg_data.get("snippet", ""),
                            "account": "primary",
                        })

        # Check secondary academic account (Columbia LionMail)
        if self.has_academic_account and self.academic_access_token:
            acad_query = "is:unread label:INBOX"
            acad_url = f"{self.GMAIL_API_BASE}/messages?q={urllib.parse.quote(acad_query)}&maxResults={max_results}"
            acad_res = self._authorized_request(acad_url, token=self.academic_access_token)
            if acad_res and "messages" in acad_res:
                for msg_ref in acad_res["messages"]:
                    mid = msg_ref["id"]
                    msg_data = self._authorized_request(f"{self.GMAIL_API_BASE}/messages/{mid}?format=metadata", token=self.academic_access_token)
                    if msg_data:
                        headers = {h["name"].lower(): h["value"] for h in msg_data.get("payload", {}).get("headers", [])}
                        emails.append({
                            "id": f"acad_{mid}",
                            "raw_id": mid,
                            "subject": f"[Columbia] {headers.get('subject', 'No Subject')}",
                            "from": headers.get("from", "Unknown Sender"),
                            "date": headers.get("date", ""),
                            "snippet": msg_data.get("snippet", ""),
                            "account": "academic",
                        })

        if emails:
            return emails

        # No real emails fetched — return empty rather than polluting task pipeline with fake data
        logger.warning("Gmail API returned no emails (auth may have expired). Returning empty inbox instead of simulation data.")
        return []

    def mark_email_as_read(self, message_id: str) -> bool:
        """Marks a single email as read by removing the UNREAD label via the Gmail API."""
        token = None
        if str(message_id).startswith("acad_"):
            message_id = str(message_id)[len("acad_"):]
            token = self.academic_access_token
            if not token:
                logger.warning(f"Cannot mark Columbia email {message_id} read: no academic token.")
                return False
        if self.is_authenticated or token:
            url = f"{self.GMAIL_API_BASE}/messages/{message_id}/modify"
            payload = {"removeLabelIds": ["UNREAD"]}
            res = self._authorized_request(url, method="POST", payload=payload, token=token)
            if res and ("id" in res or res.get("status") == "ok"):
                logger.info(f"Marked email {message_id} as read via Gmail API.")
                return True
            logger.warning(f"Failed to mark email {message_id} as read.")
            return False

        logger.warning(f"Cannot mark email {message_id} read: Gmail is not authenticated.")
        return False

    def mark_emails_as_read(self, message_ids: List[str]) -> Dict[str, Any]:
        """Batch marks multiple emails as read (Columbia 'acad_' ids go through the academic account)."""
        if not message_ids:
            return {"status": "success", "marked_count": 0, "ids": []}

        primary_ids = [m for m in message_ids if not str(m).startswith("acad_")]
        acad_ids = [m for m in message_ids if str(m).startswith("acad_")]
        marked: List[str] = []
        failed: List[str] = []

        if primary_ids:
            res = None
            if self.is_authenticated:
                res = self._authorized_request(
                    f"{self.GMAIL_API_BASE}/messages/batchModify",
                    method="POST",
                    payload={"ids": primary_ids, "removeLabelIds": ["UNREAD"]},
                )
            (marked if res is not None else failed).extend(primary_ids)
        for mid in acad_ids:
            (marked if self.mark_email_as_read(mid) else failed).append(mid)

        if failed:
            logger.warning(f"Failed to mark {len(failed)} email(s) as read.")
        return {
            "status": "success" if not failed else ("partial" if marked else "failed"),
            "marked_count": len(marked),
            "failed_count": len(failed),
            "ids": marked,
            "failed_ids": failed,
        }

    def triage_inbox(self, max_results: int = 10, auto_mark_muted: bool = False) -> Dict[str, Any]:
        """Classifies incoming emails into Priority (Professors, Recruiters), Actionable, and Muted Newsletters.
        
        If auto_mark_muted is True, automatically marks muted newsletters as read.
        """
        emails = self.get_unread_emails(max_results)
        priority_emails = []
        actionable_emails = []
        muted_newsletters = []

        for mail in emails:
            sender = mail.get("from", "").lower()
            subject = mail.get("subject", "").lower()
            snippet = mail.get("snippet", "").lower()

            # 1. Calendar Notifications & Meeting RSVPs (Muted - not action items)
            is_calendar_rsvp = any(kw in subject for kw in [
                "accepted:", "declined:", "tentatively accepted:", "invitation:",
                "updated invitation:", "canceled event:", "cancelled event:", "invitation from",
                "rsvp:", "accepted invitation", "event reminder"
            ]) or any(kw in sender for kw in [
                "calendar-notification@google.com", "calendar-notification", "google calendar"
            ]) or any(kw in snippet for kw in [
                "has accepted this invitation", "has declined this invitation",
                "google meet meeting link", "this event has been cancelled", "google calendar"
            ])

            if is_calendar_rsvp:
                mail["category"] = "CALENDAR_RSVP_MUTED"
                mail["urgency_badge"] = "[CALENDAR RSVP]"
                muted_newsletters.append(mail)

            # 2. Newsletters / Announcements / Mailing Lists / Broad Event Invites
            elif any(kw in sender or kw in subject for kw in [
                "newsletter", "digest", "no-reply", "noreply", "notification",
                "the batch", "thebatch", "deeplearning.ai", "marketing", "substack",
                "tldr", "lists.", "list.", "community-", "insights", "announcement",
                "updates@", "news@", "alert", "reads", "magazine", "promotions",
                "wsj.com", "economist", "nytimes", "bloomberg", "medium.com", "quora", "myntra",
                "upcoming mba", "emba events", "getting ahead", "career group", "events at",
                "webinar", "symposium", "alumni", "fellowship", "annual career forum"
            ]):
                mail["category"] = "NEWSLETTER_MUTED"
                mail["urgency_badge"] = "[NEWSLETTER MUTED]"
                muted_newsletters.append(mail)

            # 3. Professor / Academic Priority (Requires true instructor role or coursework context, NOT just .edu)
            elif any(term in sender for term in ["prof.", "professor", "ta@", "teaching-assistant", "instructor@", "faculty@"]) or any(kw in subject for kw in ["cs 651", "cs 725", "comsw", "b9", "homework", "assignment", "syllabus", "grade", "grading", "midterm", "final exam", "extension request"]):
                mail["category"] = "ACADEMIC_HIGH_PRIORITY"
                mail["urgency_badge"] = "[PROFESSOR / SCHOOL]"
                mail["suggested_reply"] = ""  # Left intentionally blank for CommsAgent LLM drafting
                priority_emails.append(mail)

            # 4. Recruiter / Career Priority (explicit hiring/application signals only)
            elif any(kw in subject or kw in snippet for kw in [
                "interview", "your application", "application status", "recruiter", "recruiting team",
                "phone screen", "technical screen", "offer letter", "next steps in the process",
                "position at", "job opportunity", "hiring manager", "update on your application",
            ]) and not any(kw in subject for kw in ["batch", "is live", "enroll", "cohort", "course", "certificate", "webinar"]):
                mail["category"] = "CAREER_HIGH_PRIORITY"
                mail["urgency_badge"] = "[RECRUITER / CAREER]"
                mail["suggested_reply"] = ""  # Left intentionally blank for CommsAgent LLM drafting
                priority_emails.append(mail)

            else:
                mail["category"] = "GENERAL_ACTIONABLE"
                mail["urgency_badge"] = "[GENERAL]"
                actionable_emails.append(mail)

        if auto_mark_muted and muted_newsletters:
            muted_ids = [m["id"] for m in muted_newsletters if "id" in m]
            if muted_ids:
                self.mark_emails_as_read(muted_ids)
                logger.info(f"Auto-marked {len(muted_ids)} muted newsletters as read.")

        return {
            "total_unread": len(emails),
            "priority": priority_emails,
            "actionable": actionable_emails,
            "muted_newsletters": muted_newsletters,
            "muted_count": len(muted_newsletters),
            "priority_count": len(priority_emails),
        }

    def create_email_reply_draft(self, message_id: str, reply_text: str) -> Dict[str, Any]:
        """Creates a reply draft in Gmail or prepares it for user approval."""
        if self.is_authenticated:
            payload = {
                "message": {
                    "threadId": message_id,
                    "raw": base64.urlsafe_b64encode(
                        f"Content-Type: text/plain; charset=\"UTF-8\"\n\n{reply_text}".encode("utf-8")
                    ).decode("utf-8"),
                }
            }
            res = self._authorized_request(f"{self.GMAIL_API_BASE}/drafts", method="POST", payload=payload)
            if res and "id" in res:
                return {"status": "created", "draft_id": res["id"], "text": reply_text}

        return {
            "status": "prepared",
            "message_id": message_id,
            "draft_text": reply_text,
            "approval_required": True,
        }

    def send_email(
        self,
        to: str,
        subject: str,
        body: str,
        thread_id: Optional[str] = None,
        approved_by_user: bool = False,
    ) -> Dict[str, Any]:
        """Sends an email message via the Gmail API ONLY after explicit user approval (`approved_by_user=True`).

        Zero-Trust HITL Guard:
        If `approved_by_user` is False (default), the email is NEVER dispatched automatically — it is staged in
        `pending_actions` and returned with `status='pending_approval'` so Slack renders an [Approve & Send] card.
        """
        if not approved_by_user:
            from src.services.pending_actions import pending_actions
            act_key = pending_actions.put(
                "gmail_triage",
                {
                    "message_id": "",
                    "thread_id": thread_id or "",
                    "from": to,
                    "subject": subject,
                    "draft_text": body,
                },
            )
            logger.info(f"🛡️ [HITL Guard] Held outbound email to '{to}' ('{subject}') pending explicit Slack button approval ({act_key}).")
            return {
                "status": "pending_approval",
                "action_key": act_key,
                "to": to,
                "subject": subject,
                "body": body,
                "approval_required": True,
                "message": "Outbound email staged for your explicit approval in Slack.",
            }

        raw_msg = (
            f"To: {to}\r\n"
            f"Subject: {subject}\r\n"
            f"Content-Type: text/plain; charset=\"UTF-8\"\r\n\r\n"
            f"{body}"
        )
        payload: Dict[str, Any] = {
            "raw": base64.urlsafe_b64encode(raw_msg.encode("utf-8")).decode("utf-8")
        }
        if thread_id:
            payload["threadId"] = thread_id

        if self.is_authenticated:
            res = self._authorized_request(f"{self.GMAIL_API_BASE}/messages/send", method="POST", payload=payload)
            if res and "id" in res:
                return {"status": "sent", "id": res["id"], "to": to, "subject": subject}
            reason = "Gmail rejected the send request (see container logs)."
        else:
            reason = "Gmail is not authenticated (token missing or expired)."

        logger.error(f"Email to '{to}' ({subject!r}) NOT sent: {reason}")
        return {"status": "failed", "to": to, "subject": subject, "body": body, "error": reason}

    def archive_email(self, message_id: str) -> bool:
        """Marks an email as read and removes it from INBOX (archives it) in Gmail."""
        if not self.is_authenticated or not message_id:
            return False
        res = self._authorized_request(
            f"{self.GMAIL_API_BASE}/messages/{urllib.parse.quote(message_id)}/modify",
            method="POST",
            payload={"removeLabelIds": ["UNREAD", "INBOX"]},
        )
        return bool(res and "id" in res)

    def search_gmail_by_query(self, query: str, max_results: int = 6) -> List[Dict[str, Any]]:
        """Searches Gmail messages matching a Gmail search query (e.g. attendee email or recruiting keywords)."""
        if not self.is_authenticated or not query:
            return []
        url = f"{self.GMAIL_API_BASE}/messages?q={urllib.parse.quote(query)}&maxResults={max_results}"
        listing = self._authorized_request(url)
        msg_refs = (listing or {}).get("messages", [])
        results: List[Dict[str, Any]] = []
        for ref in msg_refs[:max_results]:
            mid = ref.get("id")
            if not mid:
                continue
            detail = self._authorized_request(
                f"{self.GMAIL_API_BASE}/messages/{urllib.parse.quote(mid)}?format=metadata"
                "&metadataHeaders=From&metadataHeaders=To&metadataHeaders=Subject&metadataHeaders=Date"
            )
            if not detail:
                continue
            hdrs = {h["name"].lower(): h["value"] for h in detail.get("payload", {}).get("headers", []) if "name" in h}
            results.append({
                "id": mid,
                "thread_id": detail.get("threadId", ""),
                "from": hdrs.get("from", ""),
                "to": hdrs.get("to", ""),
                "subject": hdrs.get("subject", "(No Subject)"),
                "date": hdrs.get("date", ""),
                "snippet": detail.get("snippet", ""),
            })
        return results

    def find_free_study_slots(
        self,
        days_ahead: int = 4,
        duration_minutes: int = 90,
        start_hour: int = 9,
        end_hour: int = 20,
    ) -> List[Dict[str, Any]]:
        """Scans Google Calendar across the next `days_ahead` days and returns free deep-work / study blocks."""
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
        now_local = datetime.now(tz)
        busy_intervals: List[tuple] = []

        if self.is_authenticated:
            t_min = now_local.isoformat()
            t_max = (now_local + timedelta(days=days_ahead + 1)).isoformat()
            for cal_id in {"primary", self.get_target_calendar_id("Argus")}:
                if not cal_id:
                    continue
                url = (
                    f"{self.CALENDAR_API_BASE}/calendars/{urllib.parse.quote(cal_id)}/events"
                    f"?timeMin={urllib.parse.quote(t_min)}&timeMax={urllib.parse.quote(t_max)}"
                    f"&singleEvents=true&orderBy=startTime"
                )
                res = self._authorized_request(url)
                for ev in (res or {}).get("items", []):
                    st_raw = (ev.get("start") or {}).get("dateTime")
                    en_raw = (ev.get("end") or {}).get("dateTime")
                    if st_raw and en_raw:
                        try:
                            s_dt = datetime.fromisoformat(st_raw.replace("Z", "+00:00")).astimezone(tz)
                            e_dt = datetime.fromisoformat(en_raw.replace("Z", "+00:00")).astimezone(tz)
                            busy_intervals.append((s_dt, e_dt))
                        except Exception:
                            pass

        slots: List[Dict[str, Any]] = []
        delta = timedelta(minutes=duration_minutes)
        for day_offset in range(days_ahead):
            day_date = (now_local + timedelta(days=day_offset)).date()
            cursor = datetime(day_date.year, day_date.month, day_date.day, start_hour, 0, tzinfo=tz)
            day_end = datetime(day_date.year, day_date.month, day_date.day, end_hour, 0, tzinfo=tz)
            if day_offset == 0 and cursor < now_local + timedelta(minutes=30):
                # Round up to next half hour
                next_min = 30 if now_local.minute < 30 else 0
                add_hr = 0 if now_local.minute < 30 else 1
                cursor = now_local.replace(minute=next_min, second=0, microsecond=0) + timedelta(hours=add_hr)

            while cursor + delta <= day_end:
                cand_end = cursor + delta
                overlaps = any(not (cand_end <= b_start or cursor >= b_end) for b_start, b_end in busy_intervals)
                if not overlaps:
                    slots.append({
                        "start_iso": cursor.isoformat(),
                        "end_iso": cand_end.isoformat(),
                        "label": f"{cursor.strftime('%a, %b %d · %I:%M %p').replace(' 0', ' ')} – {cand_end.strftime('%I:%M %p').replace(' 0', ' ')}",
                    })
                    # Advance past this slot + 30m buffer so we offer distinct blocks across days
                    cursor = cand_end + timedelta(minutes=60)
                    if len([s for s in slots if s["start_iso"].startswith(str(day_date))]) >= 2:
                        break
                else:
                    cursor += timedelta(minutes=30)
            if len(slots) >= 6:
                break

        return slots
