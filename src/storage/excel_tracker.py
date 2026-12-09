import os
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill


# One lock for every tracker instance in the process: Slack handlers, the scheduler and
# the dashboard all read-modify-write the same workbook.
_TRACKER_LOCK = threading.RLock()


def _as_iso_date(value) -> str:
    """Normalise a follow-up cell (str, date or datetime after a manual Excel edit) to YYYY-MM-DD."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.isoformat()
    return str(value or "")[:10]


class ExcelCareerTracker:
    """Manages tracking for career applications, Apollo leads, and LinkedIn outreach."""

    COLUMNS = [
        "ID",
        "Target Name",
        "Company",
        "Role",
        "Email",
        "LinkedIn URL",
        "Status",
        "Draft Message",
        "Date Added",
        "Date Sent",
        "Follow-up Due",
        "Response Received",
        "Notes",
    ]

    STATUS_DRAFT = "DRAFT"
    STATUS_APPROVED = "APPROVED"
    STATUS_SENT = "SENT"
    STATUS_FOLLOWUP_DUE = "FOLLOWUP_DUE"
    STATUS_REPLIED = "REPLIED"
    STATUS_REJECTED = "REJECTED"
    STATUS_ARCHIVED = "ARCHIVED"

    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.file_path.exists():
            self._initialize_workbook()

    META_SHEET = "Meta"

    def _save(self, wb) -> None:
        tmp = self.file_path.with_name(f".{self.file_path.name}.tmp")
        wb.save(tmp)
        os.replace(tmp, self.file_path)

    def _allocate_id(self, wb) -> int:
        """Next ID = 1 + max(ids in sheet, highest id ever issued). IDs are referenced by Slack
        buttons, so they must never be reused after rows are deleted."""
        ws = wb["Outreach Tracker"]
        max_seen = 0
        for row in range(2, ws.max_row + 1):
            v = ws.cell(row=row, column=1).value
            if isinstance(v, int):
                max_seen = max(max_seen, v)
        if self.META_SHEET not in wb.sheetnames:
            meta = wb.create_sheet(self.META_SHEET)
            meta.sheet_state = "hidden"
            meta["A1"] = "last_issued_id"
            meta["B1"] = 0
        meta = wb[self.META_SHEET]
        next_id = max(max_seen, int(meta["B1"].value or 0)) + 1
        meta["B1"] = next_id
        return next_id

    def _initialize_workbook(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Outreach Tracker"

        # Setup headers
        ws.append(self.COLUMNS)

        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1A73E8", end_color="1A73E8", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for col_num in range(1, len(self.COLUMNS) + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment

        # Set column widths
        col_widths = {
            "A": 8,   # ID
            "B": 20,  # Target Name
            "C": 20,  # Company
            "D": 22,  # Role
            "E": 25,  # Email
            "F": 30,  # LinkedIn URL
            "G": 16,  # Status
            "H": 40,  # Draft Message
            "E": 24,  # Email
            "I": 14,  # Date Added
            "J": 14,  # Date Sent
            "K": 14,  # Follow-up Due
            "L": 18,  # Response Received
            "M": 30,  # Notes
        }
        for col_letter, width in col_widths.items():
            ws.column_dimensions[col_letter].width = width

        self._save(wb)

    def add_outreach(
        self,
        name: str,
        company: str,
        role: str,
        email: str = "",
        linkedin_url: str = "",
        draft_message: str = "",
        notes: str = "",
    ) -> int:
        with _TRACKER_LOCK:
            return self._add_outreach_locked(name, company, role, email, linkedin_url, draft_message, notes)

    def _add_outreach_locked(self, name, company, role, email, linkedin_url, draft_message, notes) -> int:
        wb = openpyxl.load_workbook(self.file_path)
        ws = wb["Outreach Tracker"]

        next_id = self._allocate_id(wb)
        now_str = datetime.now().strftime("%Y-%m-%d")

        row = [
            next_id,
            name,
            company,
            role,
            email,
            linkedin_url,
            self.STATUS_DRAFT,
            draft_message,
            now_str,
            "",  # Date Sent
            "",  # Follow-up Due
            "No",
            notes,
        ]
        ws.append(row)
        self._save(wb)
        return next_id

    def update_status(
        self,
        outreach_id: int,
        status: str,
        date_sent: Optional[str] = None,
        notes: Optional[str] = None,
        only_from: Optional[Iterable[str]] = None,
    ) -> bool:
        """Set a row's status. With `only_from`, the change applies only if the current status
        is one of those (so a second click, or Skip after Approve, is a no-op returning False)."""
        with _TRACKER_LOCK:
            return self._update_status_locked(outreach_id, status, date_sent, notes, only_from)

    def _update_status_locked(self, outreach_id, status, date_sent, notes, only_from) -> bool:
        wb = openpyxl.load_workbook(self.file_path)
        ws = wb["Outreach Tracker"]

        target_row = None
        for row in range(2, ws.max_row + 1):
            if ws.cell(row=row, column=1).value == outreach_id:
                target_row = row
                break

        if not target_row:
            return False
        if only_from is not None and ws.cell(row=target_row, column=7).value not in set(only_from):
            return False

        ws.cell(row=target_row, column=7, value=status)

        if status == self.STATUS_SENT:
            sent_time = date_sent or datetime.now().strftime("%Y-%m-%d")
            followup_time = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
            ws.cell(row=target_row, column=10, value=sent_time)
            ws.cell(row=target_row, column=11, value=followup_time)

        if notes:
            current_notes = ws.cell(row=target_row, column=13).value or ""
            updated_notes = f"{current_notes}; {notes}".strip("; ")
            ws.cell(row=target_row, column=13, value=updated_notes)

        self._save(wb)
        return True

    def get_outreach_by_id(self, outreach_id: int) -> Optional[Dict]:
        wb = openpyxl.load_workbook(self.file_path)
        ws = wb["Outreach Tracker"]

        for row in range(2, ws.max_row + 1):
            if ws.cell(row=row, column=1).value == outreach_id:
                values = [ws.cell(row=row, column=col).value for col in range(1, len(self.COLUMNS) + 1)]
                return dict(zip(self.COLUMNS, values))
        return None

    def get_pending_followups(self) -> List[Dict]:
        wb = openpyxl.load_workbook(self.file_path)
        ws = wb["Outreach Tracker"]
        today = datetime.now().strftime("%Y-%m-%d")

        followups = []
        for row in range(2, ws.max_row + 1):
            status = ws.cell(row=row, column=7).value
            followup_due = ws.cell(row=row, column=11).value
            replied = ws.cell(row=row, column=12).value

            if status == self.STATUS_SENT and replied != "Yes" and followup_due and _as_iso_date(followup_due) <= today:
                values = [ws.cell(row=row, column=col).value for col in range(1, len(self.COLUMNS) + 1)]
                followups.append(dict(zip(self.COLUMNS, values)))
        return followups

    def get_summary_stats(self) -> Dict[str, int]:
        wb = openpyxl.load_workbook(self.file_path)
        ws = wb["Outreach Tracker"]

        stats = {
            "total": 0,
            "draft": 0,
            "sent": 0,
            "replied": 0,
            "followup_due": 0,
        }

        today = datetime.now().strftime("%Y-%m-%d")
        for row in range(2, ws.max_row + 1):
            stats["total"] += 1
            status = ws.cell(row=row, column=7).value
            followup_due = ws.cell(row=row, column=11).value
            replied = ws.cell(row=row, column=12).value

            if status == self.STATUS_DRAFT:
                stats["draft"] += 1
            elif status == self.STATUS_SENT:
                stats["sent"] += 1
                if followup_due and _as_iso_date(followup_due) <= today and replied != "Yes":
                    stats["followup_due"] += 1
            if replied == "Yes":
                stats["replied"] += 1

        return stats
