"""Which course a piece of text is about, derived from the course folders themselves.

Every course is a top-level folder of the documents directory
("Business_Analytics_III__Modern_AI__Deep_Learning__and_Generative_AI__Daniel_Guetta__FA2026").
The folder is the course's identity: chunks carry it as `course_folder`, filters match it exactly.

Nothing here names a course. Each folder yields its own ways of being referred to:
  - initials of its title, with Roman numerals as digits ("Business Analytics III" -> ba3, "The Leader's Voice" -> tlv)
  - course codes ("COMSW4701" -> comsw4701, 4701)
  - every word in the name, instructors included (guetta, brockner), matched whole or as a prefix (gen -> generative)
Each match is weighted by how rare it is across courses (inverse document frequency), so a word many
courses share ("ai", "business") counts for little and a distinctive one ("4701", "tlv") decides.
"""
import math
import re
from typing import Dict, Iterable, List, Optional, Tuple

_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}
_TERM = re.compile(r"^(?:fa|sp|su)\d{4}$|^(?:fall|spring|summer)$|^20\d\d$")
_NAME_STOP = {"of", "for", "and", "the", "to", "in", "on", "a", "an", "s", "formerly"}
# Words in a request that say nothing about which course is meant.
_QUERY_STOP = {
    "what", "whats", "when", "where", "who", "why", "how", "which", "is", "are", "was", "were", "be", "the", "a", "an",
    "of", "to", "in", "on", "for", "with", "about", "from", "by", "at", "my", "our", "your", "this", "that", "these",
    "it", "its", "i", "me", "we", "you", "can", "could", "please", "do", "does", "did", "and", "or", "s", "re",
    "class", "course", "lecture", "lectures", "slides", "slide", "exam", "exams", "final", "midterm", "quiz",
    "homework", "hw", "assignment", "assignments", "due", "deadline", "next", "week", "session", "reading",
    "readings", "notes", "explain", "summarize", "tell", "give", "solve", "help", "show", "case", "file", "doc",
    "today", "tomorrow", "up", "coming", "upcoming", "say", "said", "professor", "prof", "about", "new", "latest",
}


def _words(s: str) -> List[str]:
    return [w for w in re.split(r"[^a-z0-9]+", (s or "").lower()) if w]


class _Course:
    def __init__(self, folder: str, name: str):
        self.folder = folder
        self.name = name
        parts = folder.replace("___", "_and_").split("__")
        code_m = re.match(r"^([A-Z]{4,6})(\d{4})", folder)
        title = folder.split("_-_", 1)[1] if code_m and "_-_" in folder else parts[0]
        title_words = [w for w in _words(title) if w not in _NAME_STOP and not w.isdigit()]
        self.title_words = title_words
        # Phrases someone might say: the title, each "__" part (subtitle, instructor), without term/stop words.
        self.phrases = [title_words] + [
            [w for w in _words(p) if w not in _NAME_STOP and not _TERM.match(w)] for p in parts[1:]
        ]
        self.phrases = [p for p in self.phrases if p]
        self.tokens = {w for w in _words(folder) if not _TERM.match(w) and w not in _NAME_STOP}
        self.codes = set()
        if code_m:
            self.codes |= {code_m.group(1).lower() + code_m.group(2), code_m.group(2)}
        self.initials = set()
        if title_words:
            letters = "".join(_ROMAN.get(w, w[0]) for w in title_words)
            self.initials.add(letters)
            # Without a leading program prefix written in capitals ("EMBA Financial Planning & Analysis" -> fpa)
            raw_first = re.split(r"[^A-Za-z0-9]+", title)[0] if title else ""
            if len(title_words) > 2 and raw_first.isupper() and len(raw_first) >= 3:
                self.initials.add(letters[1:])
            if len(title_words) > 1 and title_words[-1] in _ROMAN:
                self.initials.add("".join(w[0] for w in title_words[:-1]) + title_words[-1])  # baiii
            # With a leading article ("The Leader's Voice" -> tlv)
            first = _words(title)[0] if _words(title) else ""
            if first in {"the"}:
                self.initials.add("t" + letters)
        self.initials = {i for i in self.initials if len(i) >= 2}


class CourseRegistry:
    def __init__(self, folders: Iterable[str], clean_name=lambda f: f):
        self.courses = [_Course(f, clean_name(f)) for f in sorted(set(folders)) if f]
        self._by_name = {self._norm(c.name): c for c in self.courses}
        self._by_folder = {c.folder: c for c in self.courses}

    @staticmethod
    def _norm(s: str) -> str:
        return " ".join(re.split(r"[^a-z0-9]+", str(s or "").lower())).strip()

    # --- identity -------------------------------------------------------------------------
    def folder(self, course: Optional[str]) -> Optional[str]:
        """Folder for a folder name or a course's display name; None when unknown."""
        if not course:
            return None
        if course in self._by_folder:
            return course
        c = self._by_name.get(self._norm(course))
        return c.folder if c else None

    def name(self, folder: Optional[str]) -> Optional[str]:
        c = self._by_folder.get(folder or "")
        return c.name if c else None

    # --- matching -------------------------------------------------------------------------
    def _query_terms(self, text: str) -> List[str]:
        low = (text or "").lower()
        terms = [m.replace("&", "") for m in re.findall(r"[a-z0-9]+(?:&[a-z0-9]+)+", low)]  # fp&a -> fpa
        raw = _words(low.replace("&", " and "))
        terms += [w for w in raw if w not in _QUERY_STOP and len(w) >= 2]
        roman = {v: k for k, v in _ROMAN.items()}
        for a, b in zip(raw, raw[1:]):
            if a.isalpha() and b.isdigit() and len(b) == 1:
                if len(a) <= 4:
                    terms.append(a + b)  # "ba 3" -> ba3
                if a not in _QUERY_STOP and b in roman:
                    terms.append(roman[b])  # "analytics 2" -> ii (but not "lecture 3")
        return terms

    @staticmethod
    def _word_fits(q: str, t: str) -> bool:
        if q.isdigit():
            return _ROMAN.get(t) == q or q == t  # "2" fits "ii", not "iii"
        return len(q) >= 2 and t.startswith(q)

    def _phrase_runs(self, text: str, c: _Course) -> int:
        """Longest run of consecutive request words that start consecutive words of one of the course's
        phrases: "gen ai" -> Generative AI, "business analytics 2" -> Business Analytics II, "daniel guetta"."""
        raw = [w for w in _words(text) if w not in {"the", "of", "for", "and", "s"}]
        best = 0
        for tw in c.phrases:
            for i in range(len(raw)):
                for j in range(len(tw)):
                    k = 0
                    while i + k < len(raw) and j + k < len(tw) and self._word_fits(raw[i + k], tw[j + k]):
                        k += 1
                    best = max(best, k)
        return best if best >= 2 else 0

    def _hits(self, term: str, c: _Course) -> float:
        if term in c.codes or term in c.initials:
            return 3.0
        if term in c.tokens:
            return 1.0
        if len(term) >= 3 and not term.isdigit() and any(t.startswith(term) for t in c.tokens):
            return 0.7
        return 0.0

    def scores(self, text: str) -> List[Tuple[float, _Course]]:
        terms = self._query_terms(text)
        if not terms or not self.courses:
            return []
        n = len(self.courses)
        out = []
        df = {t: sum(1 for c in self.courses if self._hits(t, c) > 0) for t in set(terms)}
        runs = {c.folder: self._phrase_runs(text, c) for c in self.courses}
        df_run = max(1, sum(1 for r in runs.values() if r))
        for c in self.courses:
            s = 3.0 * runs[c.folder] * math.log(1 + n / df_run) if runs[c.folder] else 0.0
            for t in set(terms):
                h = self._hits(t, c)
                if h:
                    s += h * math.log(1 + n / df[t])
            if s > 0:
                out.append((s, c))
        out.sort(key=lambda x: x[0], reverse=True)
        return out

    def candidates(self, text: str, min_score: float = 2.0, margin: float = 1.25) -> List[str]:
        """Folders the text could be naming: the best match plus any within `margin` of it (ties stay ties)."""
        ranked = self.scores(text)
        if not ranked or ranked[0][0] < min_score:
            return []
        top = ranked[0][0]
        return [c.folder for s, c in ranked if s * margin > top]

    def match(self, text: str, min_score: float = 2.0, margin: float = 1.25) -> Optional[str]:
        """Folder of the course the text names, or None when nothing or several courses fit."""
        cands = self.candidates(text, min_score, margin)
        return cands[0] if len(cands) == 1 else None

    def is_strong(self, text: str, folder: Optional[str], common_elsewhere=lambda term: False) -> bool:
        """Whether the text names this course unmistakably: a phrase of its name ("gen ai"), a code or initials
        of 3+ characters (4701, ba3, tlv), or a name word that isn't also common outside the course
        (brockner yes; "training" no). A lone 2-letter match ("AI") or a prefix ("art") is weak."""
        c = self._by_folder.get(folder or "")
        if not c:
            return False
        if self._phrase_runs(text, c):
            return True
        for t in self._query_terms(text):
            if len(t) < 3:
                continue
            h = self._hits(t, c)
            if h >= 3.0 or (h >= 1.0 and not common_elsewhere(t)):
                return True
        return False

    def course_terms(self, text: str, folder: Optional[str]) -> set:
        """Words of `text` that only name the course (so a topic query can drop them)."""
        c = self._by_folder.get(folder or "")
        if not c:
            return set()
        return {t for t in self._query_terms(text) if self._hits(t, c) > 0}
