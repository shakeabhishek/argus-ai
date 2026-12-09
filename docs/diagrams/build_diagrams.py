"""Builds the README's architecture diagrams as standalone SVGs (no Mermaid).

    python3 docs/diagrams/build_diagrams.py

Writes docs/diagrams/*.svg. Text uses system font stacks so the files render the
same on GitHub (which serves SVGs as images, without web fonts).
"""
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent

# Palette
BG = "#0E1726"
BAND = "#131F33"
NODE = "#1C2B45"
NODE_STROKE = "#304A72"
INK = "#F4F1EA"
MUTED = "#AEBBCD"
AMBER = "#F0A93B"
TEAL = "#3CB4A6"
DIM = "#5C7A9E"
SANS = "Inter, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', SFMono-Regular, Menlo, Consolas, monospace"


class Svg:
    def __init__(self, w, h, label):
        self.w, self.h, self.label, self.parts = w, h, label, []

    def add(self, s):
        self.parts.append(s)

    def rect(self, x, y, w, h, fill=NODE, stroke=NODE_STROKE, r=14, sw=1.2, dash=None, shadow=True):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        f = ' filter="url(#sh)"' if shadow else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}{f}/>')

    def text(self, x, y, s, size=16, fill=INK, weight=400, font=SANS, anchor="start", spacing=0):
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        self.add(f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" font-weight="{weight}" '
                 f'fill="{fill}" text-anchor="{anchor}"{ls}>{escape(s)}</text>')

    def lines(self, x, y, rows, size=13, fill=MUTED, lh=None, anchor="start", font=SANS, weight=400):
        lh = lh or size * 1.45
        for i, row in enumerate(rows):
            self.text(x, y + i * lh, row, size=size, fill=fill, anchor=anchor, font=font, weight=weight)

    def arrow(self, d, color=AMBER, sw=2.2, start=False, dash=None):
        m = "a" if color == AMBER else ("t" if color == TEAL else "d")
        ms = f' marker-start="url(#{m}s)"' if start else ""
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linecap="round" '
                 f'stroke-linejoin="round" marker-end="url(#{m})"{ms}{da}/>')

    def line(self, d, color=DIM, sw=2.2, dash=None):
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"{da}/>')

    def node(self, x, y, w, h, title, sub=(), accent=None, title_size=17, center=False):
        self.rect(x, y, w, h, stroke=accent or NODE_STROKE, sw=2 if accent else 1.2)
        if accent:
            self.add(f'<rect x="{x}" y="{y + 14}" width="4" height="{h - 28}" rx="2" fill="{accent}"/>')
        tx, anchor = (x + w / 2, "middle") if center else (x + 20, "start")
        n = len(sub)
        block = title_size + (n * 13 * 1.45 + 6 if n else 0)
        ty = y + (h - block) / 2 + title_size * 0.85
        self.text(tx, ty, title, size=title_size, weight=650, anchor=anchor)
        self.lines(tx, ty + 6 + 13 * 1.3, list(sub), anchor=anchor)

    def header(self, eyebrow, title):
        self.text(48, 58, eyebrow.upper(), size=13, fill=AMBER, weight=700, font=MONO, spacing=2.5)
        self.text(48, 94, title, size=28, weight=700)

    def render(self):
        defs = f'''<defs>
<filter id="sh" x="-10%" y="-10%" width="120%" height="140%"><feDropShadow dx="0" dy="6" stdDeviation="8" flood-color="#000" flood-opacity="0.35"/></filter>
<radialGradient id="glow" cx="85%" cy="0%" r="70%"><stop offset="0" stop-color="#1D3350"/><stop offset="1" stop-color="{BG}"/></radialGradient>
<pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.1" fill="#1A2942"/></pattern>
<marker id="a" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{AMBER}"/></marker>
<marker id="as" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{AMBER}"/></marker>
<marker id="t" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{TEAL}"/></marker>
<marker id="ts" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{TEAL}"/></marker>
<marker id="d" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{DIM}"/></marker>
<marker id="ds" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{DIM}"/></marker>
</defs>'''
        bg = (f'<rect width="{self.w}" height="{self.h}" rx="22" fill="url(#glow)"/>'
              f'<rect width="{self.w}" height="{self.h}" rx="22" fill="url(#dots)"/>')
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{escape(self.label)}">'
                f'<title>{escape(self.label)}</title>{defs}{bg}{"".join(self.parts)}</svg>\n')


def band(s, y, h, label, x=40, w=None):
    w = w or s.w - 80
    s.rect(x, y, w, h, fill=BAND, stroke="#1F3050", r=18, sw=1, shadow=False)
    s.text(x + 26, y + h / 2 + 5, label.upper(), size=13, fill=AMBER, weight=700, font=MONO, spacing=2.5)


# --------------------------------------------------------------------------- 1. architecture
def architecture():
    s = Svg(1600, 980, "Argus architecture: triggers, entry points, the Chief of Staff router, six specialist agents, and shared services")
    s.header("System architecture", "Five layers, one router, six specialists")
    X0, X1 = 228, 1552
    W = X1 - X0
    col3 = [(X0 + i * (W + 26) / 3, (W - 52) / 3) for i in range(3)]
    col6 = [(X0 + i * (W + 20) / 6, (W - 100) / 6) for i in range(6)]
    BH, NH, GAP = 124, 92, 40
    ys = [130 + i * (BH + GAP) for i in range(5)]

    for y, lab in zip(ys, ["Triggers", "Entry", "Router", "Agents", "Services"]):
        band(s, y, BH, lab)

    # arrows between layers (drawn before nodes so heads tuck under node edges)
    for (x, w) in col3:
        cx = x + w / 2
        s.arrow(f"M{cx} {ys[0] + 16 + NH} L{cx} {ys[1] + 16 - 4}")
        s.arrow(f"M{cx} {ys[1] + 16 + NH} L{cx} {ys[2] + 16 - 4}")
    for (x, w) in col6:
        cx = x + w / 2
        s.arrow(f"M{cx} {ys[2] + 16 + NH} L{cx} {ys[3] + 16 - 4}")
    # agents <-> services: shared bus (any agent can use any service)
    bus_y = ys[3] + 16 + NH + (BH - NH - 16) / 2 + GAP / 2 + 2
    s.line(f"M{col6[0][0] + col6[0][1] / 2} {bus_y} L{col6[5][0] + col6[5][1] / 2} {bus_y}", color=TEAL, sw=2.2)
    for (x, w) in col6:
        cx = x + w / 2
        s.line(f"M{cx} {ys[3] + 16 + NH} L{cx} {bus_y}", color=TEAL, sw=2.2)
        s.arrow(f"M{cx} {bus_y} L{cx} {ys[4] + 16 - 4}", color=TEAL)
        s.add(f'<circle cx="{cx}" cy="{bus_y}" r="4" fill="{TEAL}"/>')

    trig = [("You, in Slack", ["channels · DMs · threads · files · voice notes"]),
            ("You, in Mission Control", ["local dashboard at localhost:8000"]),
            ("The clock", ["8 scheduled jobs, from every 15 min to daily"])]
    entry = [("Slack gateway", ["Socket Mode · claim-once dedupe", "thread poller · Block Kit buttons"]),
             ("Web server", ["dashboard API · job triggers", "quizzes and exports"]),
             ("APScheduler", ["run-once guards · retry after failure", "briefings · syncs · dossiers · health"])]
    for (x, w), (t, sub) in zip(col3, trig):
        s.node(x, ys[0] + 16, w, NH, t, sub)
    for (x, w), (t, sub) in zip(col3, entry):
        s.node(x, ys[1] + 16, w, NH, t, sub)

    # Router: one wide node with three stage chips
    s.rect(X0, ys[2] + 16, W, NH, stroke=AMBER, sw=2)
    s.text(X0 + 24, ys[2] + 16 + 38, "Chief of Staff", size=20, weight=700)
    s.lines(X0 + 24, ys[2] + 16 + 64, ["picks the specialist for every message and job"], size=13)
    chips = [("1", "channel + intent triage"), ("2", "LLM tool planner"), ("3", "dispatch · approval graph")]
    cx = X0 + 520
    for n, lab in chips:
        cw = 26 + len(lab) * 7.6 + 30
        s.rect(cx, ys[2] + 16 + 28, cw, 36, fill="#24375A", stroke="#3A5784", r=18, sw=1, shadow=False)
        s.add(f'<circle cx="{cx + 20}" cy="{ys[2] + 16 + 46}" r="11" fill="{AMBER}"/>')
        s.text(cx + 20, ys[2] + 16 + 50.5, n, size=12, fill=BG, weight=800, anchor="middle")
        s.text(cx + 40, ys[2] + 16 + 51, lab, size=14, fill=INK)
        if n != "3":
            s.arrow(f"M{cx + cw + 6} {ys[2] + 16 + 46} L{cx + cw + 30} {ys[2] + 16 + 46}", sw=1.8)
        cx += cw + 38

    agents = [("Academic", ["course RAG with citations", "cheat sheets · quizzes"]),
              ("Comms & Calendar", ["briefings · inbox triage", "study blocks · dossiers"]),
              ("Career outreach", ["job-post fit scoring", "drafts · Excel tracker"]),
              ("AI Radar", ["arXiv · GitHub · HN", "paper-grounded answers"]),
              ("Project mentor", ["AI-systems project", "guidance"]),
              ("LinkedIn content", ["post drafts from", "Radar findings"])]
    services = [("LLMs", ["OpenAI gpt-4o-mini first,", "Gemini on any error"]),
                ("Qdrant", ["bge-small embeddings", "384-d, computed locally"]),
                ("Google", ["Gmail · Calendar", "OAuth, Argus calendar"]),
                ("CourseWorks", ["Canvas API: files,", "assignments, events"]),
                ("Browser", ["Playwright sidecar", "Gradescope · Ed · noVNC"]),
                ("Local state", ["Postgres to-dos · JSON", "Excel outreach tracker"])]
    for (x, w), (t, sub) in zip(col6, agents):
        s.node(x, ys[3] + 16, w, NH, t, sub, title_size=16)
    for (x, w), (t, sub) in zip(col6, services):
        s.node(x, ys[4] + 16, w, NH, t, sub, title_size=16, accent=TEAL if t in ("LLMs", "Qdrant") else None)

    # legend
    ly = s.h - 30
    s.line(f"M48 {ly - 5} L84 {ly - 5}", color=AMBER, sw=2.4)
    s.text(94, ly, "request and control flow", size=13, fill=MUTED)
    s.line(f"M300 {ly - 5} L336 {ly - 5}", color=TEAL, sw=2.4)
    s.text(346, ly, "shared services: every agent can call any of them", size=13, fill=MUTED)
    return s


# --------------------------------------------------------------------------- 2. answer path
def answer_path():
    s = Svg(1600, 720, "How Argus answers a course question: eight steps from the Slack message to a reply that lists its sources")
    s.header("Request path", "From a Slack question to a cited answer")
    steps = [
        ("Message arrives", ["Claimed once, so a retry or", "a second event can't answer twice."]),
        ("Routed", ["Chief of Staff picks the agent", "from channel and intent."]),
        ("Retrieved", ["Qdrant vector search over your", "course files, filtered by course."]),
        ("Reranked", ["The best 6 chunks survive, each", "with course, file and page."]),
        ("Numbered", ["Chunks plus related Slack messages", "become SOURCES [1] … [n]."]),
        ("Generated", ["OpenAI answers and cites [n];", "on any error, Gemini takes over."]),
        ("Footer built", ["Code, not the model, lists the", "sources the answer actually cited."]),
        ("Replied", ["In your thread, with Slack links", "and Helpful / Needs work buttons."]),
    ]
    x0, w, gap, h = 48, 340, 48, 150
    rows = [150, 400]
    pos = []
    for i, (t, sub) in enumerate(steps):
        r, c = divmod(i, 4)
        x, y = x0 + c * (w + gap), rows[r]
        pos.append((x, y))
    # connectors first
    for i in range(7):
        (xa, ya), (xb, yb) = pos[i], pos[i + 1]
        if ya == yb:
            s.arrow(f"M{xa + w + 4} {ya + h / 2} L{xb - 6} {yb + h / 2}")
    xa, ya = pos[3]
    xb, yb = pos[4]
    mid = (ya + h + yb) / 2
    s.arrow(f"M{xa + w / 2} {ya + h + 4} L{xa + w / 2} {mid} L{xb + w / 2} {mid} L{xb + w / 2} {yb - 6}")
    for i, ((t, sub), (x, y)) in enumerate(zip(steps, pos)):
        accent = AMBER if i in (4, 6) else None
        s.rect(x, y, w, h, stroke=accent or NODE_STROKE, sw=2 if accent else 1.2)
        s.add(f'<circle cx="{x + 34}" cy="{y + 36}" r="16" fill="{AMBER if accent else "#24375A"}" stroke="{AMBER}" stroke-width="1.5"/>')
        s.text(x + 34, y + 41, f"{i + 1}", size=14, weight=800, fill=BG if accent else AMBER, anchor="middle")
        s.text(x + 62, y + 42, t, size=18, weight=700)
        s.lines(x + 22, y + 86, sub, size=14)
    # sample footer
    fx, fy = 48, 600
    s.rect(fx, fy, 1504, 82, fill="#101C2E", stroke="#25395A", r=14, sw=1, shadow=False)
    s.text(fx + 24, fy + 32, "WHAT THE REPLY ENDS WITH", size=12, fill=AMBER, weight=700, font=MONO, spacing=2)
    s.text(fx + 24, fy + 60, "Sources", size=15, weight=700)
    for i, src in enumerate(["[1] COMSW 4701 · lecture-07.pdf · Slide 18", "[2] COMSW 4701 · lecture-08.pdf · Slide 6",
                             "[3] #academic-copilot · You · Dec 3 ↗"]):
        s.text(fx + 104 + i * 440, fy + 60, src, size=14, fill=MUTED, font=MONO)
    s.text(fx + 1480, fy + 32, "example", size=12, fill=DIM, anchor="end", font=MONO)
    return s


# --------------------------------------------------------------------------- 3. ingestion
def ingestion():
    s = Svg(1600, 590, "Document ingestion: every course file type is extracted, chunked, embedded locally and indexed in Qdrant")
    s.header("Ingestion", "Every course document type, one index")
    formats = [("PDF", "pages + slide images"), ("Word", ".docx · .doc"), ("PowerPoint", "slides + speaker notes"),
               ("Excel / CSV", "sheets · datasets summarised"), ("Images", "OCR · HEIC ok"), ("Notebooks", "cells + outputs"),
               ("Markdown / text", ".md · .txt · .py"), ("ZIP archives", "members extracted"), ("HTML / RTF", "text only")]
    gx, gy, cw, ch = 48, 150, 196, 76
    for i, (t, sub) in enumerate(formats):
        r, c = divmod(i, 3)
        x, y = gx + c * (cw + 14), gy + r * (ch + 14)
        s.rect(x, y, cw, ch, r=12)
        s.text(x + 16, y + 31, t, size=16, weight=700)
        s.text(x + 16, y + 55, sub, size=12.5, fill=MUTED)
    grid_bottom = gy + 3 * ch + 2 * 14
    s.rect(gx, grid_bottom + 16, 3 * cw + 28, 54, fill="none", stroke=DIM, r=12, sw=1.2, dash="6 6", shadow=False)
    s.text(gx + 16, grid_bottom + 49, "Skipped, and reported: audio, video, CAD files", size=14, fill=MUTED)

    # funnel into the pipeline
    fx = gx + 3 * cw + 28
    stages = [("Extract", ["one extractor per format,", "keeps the locator: Slide 4,", "Sheet Budget, § heading"]),
              ("Chunk", ["1,200 characters,", "200 overlap", "course · file · page payload"]),
              ("Embed", ["BAAI bge-small-en-v1.5", "384-d, runs on the laptop", "no API quota spent"]),
              ("Index", ["Qdrant argus_corpus_v2", "keyword-indexed payload", "only changed files re-run"])]
    sx, sy, sw_, sh, sg = 740, 170, 186, 196, 26
    for i in range(3):
        x = sx + i * (sw_ + sg)
        s.arrow(f"M{x + sw_ + 4} {sy + sh / 2} L{x + sw_ + sg - 6} {sy + sh / 2}")
    for i in range(3):
        y = gy + i * (ch + 14) + ch / 2
        s.arrow(f"M{fx + 6} {y} C{fx + 50} {y} {sx - 60} {sy + sh / 2} {sx - 6} {sy + sh / 2}", color=DIM, sw=1.8)
    for i, (t, sub) in enumerate(stages):
        x = sx + i * (sw_ + sg)
        last = i == 3
        s.rect(x, sy, sw_, sh, stroke=TEAL if last else NODE_STROKE, sw=2 if last else 1.2)
        s.text(x + 18, sy + 34, f"0{i + 1}", size=13, fill=AMBER, weight=700, font=MONO)
        s.text(x + 18, sy + 64, t, size=20, weight=700)
        s.lines(x + 18, sy + 100, sub, size=12.5)

    # bottom notes
    notes = [("Incremental", "A file is re-read only when its hash changes; a half-indexed file is retried next scan."),
             ("Honest failures", "Missing tools (antiword, tesseract) log once and skip; nothing is ever faked."),
             ("Bounded", "Datasets become a header + preview; a single file is capped at 400k characters.")]
    for i, (t, d) in enumerate(notes):
        x = 740 + i * 278
        s.text(x, 430, t, size=15, weight=700, fill=TEAL)
        words, rows, cur = d.split(), [], ""
        for wd in words:
            if len(cur) + len(wd) + 1 > 34:
                rows.append(cur); cur = wd
            else:
                cur = (cur + " " + wd).strip()
        rows.append(cur)
        s.lines(x, 456, rows, size=13)
    return s


# --------------------------------------------------------------------------- 4. approvals
def approvals():
    s = Svg(1600, 600, "Approve-once: an outbound action is claimed before it runs, reverts to pending on failure, and a second click is told it was already handled")
    s.header("Human in the loop", "Nothing leaves without your click, and only once")
    w, h = 400, 128
    P, S, D = (48, 170), (600, 170), (1152, 170)
    F, X = (600, 410), (1152, 410)
    s.arrow(f"M{P[0] + w + 4} {P[1] + h / 2} L{S[0] - 6} {S[1] + h / 2}")
    s.arrow(f"M{S[0] + w + 4} {S[1] + h / 2} L{D[0] - 6} {D[1] + h / 2}", color=TEAL)
    s.arrow(f"M{S[0] + w / 2} {S[1] + h + 4} L{F[0] + w / 2} {F[1] - 6}", color=AMBER, dash="7 6")
    s.arrow(f"M{F[0] - 4} {F[1] + h / 2} L{P[0] + w / 2} {F[1] + h / 2} L{P[0] + w / 2} {P[1] + h + 6}", dash="7 6")
    s.text((P[0] + w + S[0]) / 2, P[1] + h / 2 - 14, "you click Approve", size=14, fill=MUTED, anchor="middle")
    s.text((S[0] + w + D[0]) / 2, S[1] + h / 2 - 14, "Gmail accepts", size=14, fill=MUTED, anchor="middle")
    s.text(S[0] + w / 2 + 14, S[1] + h + 62, "send fails", size=14, fill=MUTED)
    s.text(P[0] + w / 2 + 16, F[1] + h / 2 + 28, "back to pending: you can retry", size=14, fill=MUTED)
    boxes = [(P, "PENDING", "Draft staged", ["Card in Slack with Approve & Send"], None),
             (S, "SENDING", "Claimed", ["Atomic claim; other clicks now", "see “Already handled”"], AMBER),
             (D, "SENT", "Delivered", ["Card updates; tracker / calendar", "record the result"], TEAL),
             (F, "PENDING AGAIN", "Not sent", ["Says so plainly, with the error"], None),
             (X, "ANY STATE", "Double click", ["One click wins; the rest are told", "it's already handled"], None)]
    for (x, y), state, t, sub, acc in boxes:
        dashed = state == "ANY STATE"
        s.rect(x, y, w, h, stroke=acc or (DIM if dashed else NODE_STROKE), sw=2 if acc else 1.4, dash="7 6" if dashed else None)
        s.text(x + 22, y + 32, state, size=12, fill=acc or AMBER, weight=700, font=MONO, spacing=2)
        s.text(x + 22, y + 62, t, size=20, weight=700)
        s.lines(x + 22, y + 90, sub, size=14)
    s.text(48, s.h - 32, "Same claim-first rule for email drafts, study-block booking, snooze, archive, to-do and outreach buttons.", size=14, fill=MUTED)
    return s


# --------------------------------------------------------------------------- 5. failover
def failover():
    s = Svg(1600, 600, "Model order: OpenAI first under a spending cap, then the Gemini primary, then three Gemini fallbacks raced in parallel")
    s.header("Resilience", "Which model answers")
    O = (48, 270, 280, 120)
    G = (420, 270, 280, 120)
    fb = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash"]
    fx, fw, fh = 790, 360, 78
    fys = [200, 291, 382]
    Wn = (1240, 270, 312, 120)
    oy = O[1] + O[3] / 2
    # normal case: OpenAI answers directly
    s.arrow(f"M{O[0] + O[2] / 2} {O[1] - 4} C{O[0] + O[2] / 2} 140 {Wn[0] + Wn[2] / 2} 140 {Wn[0] + Wn[2] / 2} {Wn[1] - 8}", color=TEAL)
    s.text((O[0] + Wn[0] + Wn[2]) / 2, 152, "normal case: OpenAI answers", size=14, fill=MUTED, anchor="middle")
    s.arrow(f"M{O[0] + O[2] + 4} {oy} L{G[0] - 6} {oy}", dash="7 6")
    s.text((O[0] + O[2] + G[0]) / 2, oy + 30, "error, or", size=13, fill=MUTED, anchor="middle")
    s.text((O[0] + O[2] + G[0]) / 2, oy + 48, "budget used", size=13, fill=MUTED, anchor="middle")
    for y in fys:
        cy = y + fh / 2
        s.arrow(f"M{G[0] + G[2] + 4} {oy} C{G[0] + G[2] + 50} {oy} {fx - 50} {cy} {fx - 6} {cy}", dash="7 6")
        s.arrow(f"M{fx + fw + 4} {cy} C{fx + fw + 50} {cy} {Wn[0] - 50} {oy} {Wn[0] - 6} {oy}", color=TEAL)
    s.node(*O, "OpenAI gpt-4o-mini", ["primary · capped $0.30/day,", "$9 total"], accent=TEAL)
    s.node(*G, "gemini-3.8-flash", ["first fallback"], accent=AMBER)
    s.text(G[0], G[1] + G[3] + 30, "on 429, 503 or timeout", size=13, fill=MUTED)
    for y, m in zip(fys, fb):
        s.rect(fx, y, fw, fh, r=12)
        s.text(fx + 20, y + fh / 2 + 6, m, size=16, font=MONO, weight=600)
    s.text(fx, fys[-1] + fh + 30, "raced in parallel, same prompt and images", size=13, fill=MUTED)
    s.node(*Wn, "First good answer wins", ["with its sources attached"], accent=TEAL)
    notes = [("Benched for as long as the API says", "A 429 with Retry-After or “retry in 3h36m” benches that model for exactly that (max 6 h)."),
             ("Honest when everything is down", "Argus says it couldn't answer and why; course questions still get the raw excerpts.")]
    for i, (t, d) in enumerate(notes):
        x = 48 + i * 760
        s.text(x, 540, t, size=15, weight=700, fill=TEAL)
        s.text(x, 566, d, size=13.5, fill=MUTED)
    return s


if __name__ == "__main__":
    for name, fn in [("architecture", architecture), ("answer-path", answer_path), ("ingestion", ingestion),
                     ("approvals", approvals), ("failover", failover)]:
        path = OUT / f"{name}.svg"
        path.write_text(fn().render(), encoding="utf-8")
        print("wrote", path.relative_to(OUT.parent.parent), f"{path.stat().st_size // 1024} KB")
