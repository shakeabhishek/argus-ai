"""High-DPI minimalist visual widgets rendered via Pillow for Slack attachments."""

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from config import config

logger = logging.getLogger(__name__)


def render_agenda_timeline_png(
    events: List[Dict[str, Any]],
    out_path: Optional[Path] = None,
    title: Optional[str] = None,
) -> Optional[Path]:
    """Renders a crisp, minimalist visual Day Timeline card (Linear/Apple Calendar aesthetic) as a PNG."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        from src.gateway.ui_cards import SlackCardBuilder

        tz = ZoneInfo(getattr(config, "USER_TIMEZONE", "America/New_York"))
        now = datetime.now(tz)
        date_str = title or now.strftime("%A, %b %d")

        parsed = []
        for ev in events:
            s_raw = str(ev.get("start") or "")
            e_raw = str(ev.get("end") or "")
            try:
                st = datetime.fromisoformat(s_raw.replace("Z", "+00:00"))
                et = datetime.fromisoformat(e_raw.replace("Z", "+00:00"))
                st = st.replace(tzinfo=tz) if st.tzinfo is None else st.astimezone(tz)
                et = et.replace(tzinfo=tz) if et.tzinfo is None else et.astimezone(tz)
            except Exception:
                continue
            clean_t, ctx_short, is_dl = SlackCardBuilder.clean_event_title(ev.get("title") or ev.get("summary") or "Event")
            loc_lbl, _ = SlackCardBuilder.clean_location(ev)
            _, time_lbl = SlackCardBuilder.format_event_time(ev)
            parsed.append({
                "start": st,
                "end": et,
                "start_hr": st.hour + st.minute / 60.0,
                "end_hr": max(st.hour + st.minute / 60.0 + 0.5, et.hour + et.minute / 60.0),
                "title": clean_t,
                "context": ctx_short,
                "loc": loc_lbl,
                "time_lbl": time_lbl,
                "is_deadline": is_dl,
            })

        parsed.sort(key=lambda x: x["start"])
        if parsed:
            min_hr = max(7, int(min(p["start_hr"] for p in parsed)) - 1)
            max_hr = min(23, int(max(p["end_hr"] for p in parsed)) + 1)
        else:
            min_hr, max_hr = 9, 18
        if max_hr - min_hr < 6:
            max_hr = min(23, min_hr + 6)

        px_per_hr = 68
        pad_x = 40
        axis_x = 124
        header_h = 92
        footer_h = 32
        W = 1040
        H = header_h + (max_hr - min_hr) * px_per_hr + footer_h

        img = Image.new("RGB", (W, H), "#FFFFFF")
        draw = ImageDraw.Draw(img)

        try:
            f_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24)
            f_sub = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
            f_axis = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
            f_ev = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
            f_meta = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
        except Exception:
            f_title = f_sub = f_axis = f_ev = f_meta = ImageFont.load_default()

        # Header
        draw.text((pad_x, 24), f"Day Timeline  ·  {date_str}", fill="#0F172A", font=f_title)
        meetings_cnt = sum(1 for p in parsed if not p["is_deadline"])
        due_cnt = sum(1 for p in parsed if p["is_deadline"])
        draw.text(
            (pad_x, 58),
            f"{meetings_cnt} session{'s' if meetings_cnt != 1 else ''}  ·  {due_cnt} due reminder{'s' if due_cnt != 1 else ''}  ·  America/New_York",
            fill="#64748B",
            font=f_sub,
        )
        draw.line([(pad_x, header_h - 8), (W - pad_x, header_h - 8)], fill="#E2E8F0", width=1)

        # Hourly grid lines
        for hr in range(min_hr, max_hr + 1):
            y = header_h + (hr - min_hr) * px_per_hr
            ampm = "AM" if hr < 12 else "PM"
            hr12 = 12 if hr % 12 == 0 else hr % 12
            draw.text((pad_x, y - 8), f"{hr12:2d}:00 {ampm}", fill="#94A3B8", font=f_axis)
            draw.line([(axis_x, y), (W - pad_x, y)], fill="#F1F5F9", width=1)

        # Draw events (handle simple side-by-side lane when overlapping)
        lanes_end: List[float] = []
        placed = []
        for p in parsed:
            lane = 0
            while lane < len(lanes_end) and lanes_end[lane] > p["start_hr"] + 0.05:
                lane += 1
            if lane == len(lanes_end):
                lanes_end.append(p["end_hr"])
            else:
                lanes_end[lane] = p["end_hr"]
            placed.append((p, lane))

        total_lanes = max(1, len(lanes_end))
        avail_w = (W - pad_x) - (axis_x + 12)
        col_gap = 10
        col_w = (avail_w - col_gap * (total_lanes - 1)) // total_lanes

        for p, lane in placed:
            y0 = int(header_h + (p["start_hr"] - min_hr) * px_per_hr) + 2
            y1 = int(header_h + (p["end_hr"] - min_hr) * px_per_hr) - 2
            if y1 - y0 < 40:
                y1 = y0 + 40
            x0 = axis_x + 12 + lane * (col_w + col_gap)
            x1 = x0 + col_w

            if p["is_deadline"]:
                bg, border, accent, txt = "#FFFBEB", "#FDE68A", "#F59E0B", "#92400E"
            elif p["end"] < now:
                bg, border, accent, txt = "#F8FAFC", "#E2E8F0", "#94A3B8", "#475569"
            elif p["start"] <= now <= p["end"]:
                bg, border, accent, txt = "#EEF2FF", "#C7D2FE", "#4F46E5", "#1E1B4B"
            else:
                bg, border, accent, txt = "#F0F9FF", "#BAE6FD", "#0284C7", "#0C4A6E"

            draw.rounded_rectangle([(x0, y0), (x1, y1)], radius=10, fill=bg, outline=border, width=1)
            draw.rounded_rectangle([(x0, y0), (x0 + 6, y1)], radius=3, fill=accent)

            max_chars = max(18, (col_w - 28) // 9)
            ev_title = p["title"][:max_chars] + ("…" if len(p["title"]) > max_chars else "")
            meta_parts = [p["time_lbl"], p["context"]]
            if p["loc"] and p["loc"] != "—":
                meta_parts.append(p["loc"])
            meta_str = "  ·  ".join(meta_parts)[: max_chars + 12]

            draw.text((x0 + 16, y0 + 8), ev_title, fill=txt, font=f_ev)
            if y1 - y0 >= 42:
                draw.text((x0 + 16, y0 + 28), meta_str, fill="#64748B", font=f_meta)

        # Live NOW needle
        now_hr = now.hour + now.minute / 60.0
        if min_hr <= now_hr <= max_hr:
            ny = int(header_h + (now_hr - min_hr) * px_per_hr)
            draw.ellipse([(axis_x - 5, ny - 5), (axis_x + 5, ny + 5)], fill="#EF4444")
            draw.line([(axis_x + 5, ny), (W - pad_x, ny)], fill="#EF4444", width=2)

        export_dir = config.DATA_DIR / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        target = out_path or (export_dir / f"agenda_timeline_{now.strftime('%Y%m%d_%H%M%S')}.png")
        img.save(target, format="PNG")
        return target
    except Exception as e:
        logger.warning(f"Failed to render agenda timeline PNG: {e}")
        return None
