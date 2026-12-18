"""Build the ContextCon submission deck (16:9 PDF) with embedded fonts.

    python3 build_slides.py   ->  submission/presentation.pdf

Every number on these slides comes from the running demo (see
`work/contextcon-2026/gieok/docs/LIVE-RUN.md`); nothing is illustrative.
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import landscape
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parents[1] / "submission" / "presentation.pdf"
W, H = landscape((13.333 * inch, 7.5 * inch))

PAPER = HexColor("#F6F4EF")
INK = HexColor("#181C1A")
MUTED = HexColor("#5C6663")
GREEN = HexColor("#0E5B4A")
LINE = HexColor("#D5D2C8")
SOFT = HexColor("#E8E5DB")

FONT_DIRS = [
    Path("/usr/local/lib/python3.12/site-packages/matplotlib/mpl-data/fonts/ttf"),
    Path("/usr/share/fonts/truetype/dejavu"),
]


def register_fonts() -> tuple[str, str, str]:
    """Embed the TTFs so any PDF reader shows the text (the daker lesson)."""
    for directory in FONT_DIRS:
        regular = directory / "DejaVuSans.ttf"
        bold = directory / "DejaVuSans-Bold.ttf"
        mono = directory / "DejaVuSansMono.ttf"
        if regular.exists() and bold.exists():
            pdfmetrics.registerFont(TTFont("Body", str(regular)))
            pdfmetrics.registerFont(TTFont("Body-Bold", str(bold)))
            if mono.exists():
                pdfmetrics.registerFont(TTFont("Mono", str(mono)))
            else:
                pdfmetrics.registerFont(TTFont("Mono", str(regular)))
            return "Body", "Body-Bold", "Mono"
    raise SystemExit("no embeddable TTF found")


BODY, BOLD, MONO = register_fonts()


def wrap(c: canvas.Canvas, text: str, font: str, size: float, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        probe = f"{line} {word}".strip()
        if c.stringWidth(probe, font, size) <= width:
            line = probe
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def page(c: canvas.Canvas, kicker: str, title: str, n: int, total: int) -> float:
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setFillColor(GREEN)
    c.rect(0, H - 6, W, 6, stroke=0, fill=1)
    c.setFillColor(GREEN)
    c.setFont(BOLD, 11)
    c.drawString(56, H - 46, kicker.upper())
    c.setFillColor(INK)
    size, lines = 30.0, [title]
    while size > 20:
        lines = wrap(c, title, BOLD, size, W - 112)
        if len(lines) <= 2:
            break
        size -= 2
    c.setFont(BOLD, size)
    y = H - 88
    for line in lines:
        c.drawString(56, y, line)
        y -= size * 1.12
    c.setStrokeColor(LINE)
    c.setLineWidth(0.8)
    rule_y = y + size * 0.30
    c.line(56, rule_y, W - 56, rule_y)
    c.setFillColor(MUTED)
    c.setFont(BODY, 9)
    c.drawString(56, 26, "Gieok · ContextCon 2026 · Challenge 05 — The Planner That Remembers")
    c.drawRightString(W - 56, 26, f"{n} / {total}   ·   synthetic data, not financial advice")
    return rule_y - 44


def bullets(
    c: canvas.Canvas,
    items: list[tuple[str, str]],
    x: float,
    y: float,
    width: float,
    gap: float = 14,
    head_size: float = 12.5,
    body_size: float = 11.5,
    lead: float = 15,
) -> float:
    for head, body in items:
        c.setFillColor(GREEN)
        c.rect(x, y - 3, 3, head_size - 1, stroke=0, fill=1)
        c.setFillColor(INK)
        c.setFont(BOLD, head_size)
        c.drawString(x + 12, y, head)
        c.setFillColor(MUTED)
        c.setFont(BODY, body_size)
        ty = y - 18
        for line in wrap(c, body, BODY, body_size, width - 16):
            c.drawString(x + 12, ty, line)
            ty -= lead
        y = ty - gap
    return y


def kv_table(c: canvas.Canvas, rows: list[tuple[str, str]], x: float, y: float, w: float, rh: float = 26) -> float:
    for i, (k, v) in enumerate(rows):
        if i % 2 == 0:
            c.setFillColor(SOFT)
            c.rect(x, y - rh + 6, w, rh, stroke=0, fill=1)
        c.setFillColor(MUTED)
        c.setFont(BODY, 11)
        c.drawString(x + 10, y - 8, k)
        c.setFillColor(INK)
        c.setFont(BOLD, 11.5)
        c.drawRightString(x + w - 12, y - 8, v)
        y -= rh
    return y


def build() -> None:
    c = canvas.Canvas(str(OUT), pagesize=(W, H))
    total = 9

    # 1 — title
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setFillColor(GREEN)
    c.rect(0, H - 10, W, 10, stroke=0, fill=1)
    c.setFillColor(GREEN)
    c.setFont(BOLD, 12)
    c.drawString(64, H - 120, "CONTEXTCON 2026 · CHALLENGE 05 · THE PLANNER THAT REMEMBERS")
    c.setFillColor(INK)
    c.setFont(BOLD, 58)
    c.drawString(64, H - 190, "Gieok")
    c.setFont(BODY, 22)
    c.setFillColor(MUTED)
    c.drawString(64, H - 228, "A financial planner whose memory is the product")
    c.setStrokeColor(LINE)
    c.line(64, H - 252, W - 64, H - 252)
    c.setFillColor(INK)
    c.setFont(BODY, 13)
    lines = [
        "One household lives in one Meko datapack. Goals, constraints, decisions and the lessons they produce are written once,",
        "updated in place, and reused across sessions — with the evidence behind every number one click away.",
        "",
        "Juho Lee · Busan, South Korea · github.com/Hoya1203/gieok · MIT · live: gieok.onrender.com",
    ]
    y = H - 290
    for line in lines:
        c.drawString(64, y, line)
        y -= 20
    c.showPage()

    # 2 — problem
    y0 = page(c, "The problem", "Financial advice is a relationship. Today's AI advisors have none.", 2, total)
    bullets(
        c,
        [
            ("The re-explanation tax", "Every session starts from zero: income, goals, the fact that wedding money must never lose principal — typed again, and contradicted anyway."),
            ("Tools live alone", "Budget, debt, savings and tax all move on one picture, but each tool keeps its own copy and its own history."),
            ("Advice nobody can audit", "A number with no source is a guess. If the planner cannot show the memory or rule card behind a recommendation, it cannot be trusted with money."),
            ("What a memory-first planner has to do", "Remember a person · plan across domains · adapt over time · explain the advice — the four requirements Challenge 05 sets."),
        ],
        64,
        y0,
        W - 128,
    )
    c.showPage()

    # 3 — the three sessions
    y0 = page(c, "What Gieok does", "Three sessions, one datapack, nothing re-entered", 3, total)
    rows = [
        ("Session 1 · Intake", "8 facts written once · plan v1 · critic 4/4"),
        ("Session 2 · Life event", "income superseded in place · 3 added · plan v2 + diff"),
        ("Session 3 · What-if", "rate shock priced from buffer · 1 learning promoted to shared memory"),
        ("Recall, anytime", "“what do you remember about the wedding money?” → Meko hits with scores"),
        ("Every turn", "trace id → what / why / evidence / assumption, with clickable citations"),
    ]
    ydone = kv_table(c, rows, 64, y0, W - 128, rh=34)
    c.setFillColor(MUTED)
    c.setFont(BODY, 12)
    c.drawString(64, ydone - 6, "Memory semantics: each fact has a stable key (income.net, goal.wedding, constraint.wedding_no_loss). Writing the key again")
    c.drawString(64, ydone - 24, "marks the old row superseded and links it to its replacement — recall returns one current fact, the chain stays on screen.")
    c.showPage()

    # 4 — session 1 numbers
    y0 = page(c, "Session 1 · Intake", "Card minimum first, then the emergency gap", 4, total)
    kv_table(
        c,
        [
            ("Take-home pay", "₩3,200,000 / mo"),
            ("Fixed costs", "₩1,100,000 / mo"),
            ("Card minimum", "₩300,000 / mo"),
            ("Emergency fund", "₩3,000,000 of ₩9,000,000 (2.0 mo)"),
            ("Jeonse loan", "₩80,000,000 at 3.50% floating"),
            ("Wedding goal", "₩20,000,000 by 2029-12"),
        ],
        64,
        y0,
        W - 128,
        rh=28,
    )
    c.setFillColor(INK)
    c.setFont(BOLD, 14)
    c.drawString(64, H - 350, "Plan v1: ₩300,000 card + ₩1,800,000 emergency = ₩2,100,000 — the whole free cash")
    c.drawString(64, H - 370, "Not a won to the wedding fund this month, and the planner says why.")
    c.setFillColor(MUTED)
    c.setFont(BODY, 12)
    c.setFont(BODY, 11.5)
    c.drawString(64, H - 396, "Emergency fund full Apr 2027 · wedding fund lands Apr 2028 · 20 months inside the deadline · critic: 4 rules checked, 0 violations")
    c.drawString(64, H - 414, "The order is the household's own November decision, cited from memory rather than re-argued.")
    c.showPage()

    # 5 — session 2
    y0 = page(c, "Session 2 · Life event", "Superseded, not duplicated — and a critic that says no", 5, total)
    bullets(
        c,
        [
            ("One sentence in", "“New job, take-home 4.2M, plus a 6M bonus in January.” Income and emergency facts are superseded in place; three facts are added."),
            ("Plan v2 and a v1→v2 diff", "Bonus closes the emergency fund early, so the wedding fund takes ₩2,000,000 a month and lands Sep 2027. Plan total ₩3,100,000 = free cash, exactly."),
            ("The critic earns its keep", "The tax agent proposes parking wedding money in a balanced ISA for the exemption. The critic rejects it: an ISA is a wrapper, not a guarantee, and the household stored “no principal loss on wedding money”."),
            ("Why that matters", "The most valuable memory is a constraint the model is not allowed to violate. The ISA only receives surplus."),
        ],
        64,
        y0,
        W - 128,
    )
    c.showPage()

    # 6 — session 3
    y0 = page(c, "Session 3 · What-if", "A rate step priced from the buffer, and a lesson that travels", 6, total)
    ydone = kv_table(
        c,
        [
            ("Rate +1.00pp", "₩43,133 / mo · ₩517,596 / yr"),
            ("Funded from", "₩300,000 liquid buffer — protected money never moves"),
            ("Rate +2.00pp", "₩88,506 / mo · buffer 29.5% used"),
            ("Learning", "“this household funds rate steps from its buffer” → memory_promote"),
            ("Reuse", "a fresh tax-agent session cites it at turn 1, without asking again"),
        ],
        64,
        y0,
        W - 128,
        rh=32,
    )
    c.setFillColor(MUTED)
    c.setFont(BODY, 12)
    c.drawString(64, ydone - 6, "This is the sharing claim, measured: the promotion is a real Meko memory_promote call, and the datapack's promoted-memory list contains it.")
    c.showPage()

    # 7 — Meko surfaces
    y0 = page(c, "Built on Meko", "Every claim on screen maps to a surface the platform actually has", 7, total)
    ydone = kv_table(
        c,
        [
            ("Datapack", "one household = one isolated workspace (UUID addressed)"),
            ("Memory", "memory_add · memory_search · memory_promote · supersede by key"),
            ("Conversations", "one per agent — the trace parent for every call"),
            ("Knowledge", "4 household rule cards indexed in the knowledge base"),
            ("Artifacts", "household profile stored for the portal view"),
            ("Tokens", "track_token_usage measures the saving against re-explaining"),
        ],
        64,
        y0,
        W - 128,
        rh=32,
    )
    c.setFillColor(MUTED)
    c.setFont(BODY, 11.5)
    c.drawString(64, ydone - 6, "Integration notes paid for in real API calls: every MCP tool needs conversation_id (even where the schema says optional); memory_add")
    c.drawString(64, ydone - 24, "returns results[0].id, which is what memory_promote accepts; knowledge upload is a presigned S3 POST with a pinned byte length and checksum.")
    c.showPage()

    # 8 — engineering + honesty
    y0 = page(c, "Engineering", "Deterministic numbers, a fallback that tells the truth", 8, total)
    bullets(
        c,
        [
            ("Every number is computable by hand", "Allocation, amortisation, rate shock and goal projection live in pure Python (`engine/`), pinned by 29 tests — no language model produces a number."),
            ("Explainability as a schema", "Each turn stores {recommendation, because[], trace_id, tokens, guards} and renders What / Why / Evidence / Assumption with clickable citations."),
            ("Degradation, not theatre", "No key, or a rejected key: the same API shape runs on a deterministic local store, the badge says `local memory fallback`, and no item claims Meko did the work."),
            ("What is deliberately absent", "No LLM narrative layer yet, no market return assumptions on protected money, all data synthetic."),
        ],
        64,
        y0,
        W - 128,
    )
    c.showPage()

    # 9 — close
    y0 = page(c, "Try it", "Three commands, with or without a key", 9, total)
    c.setFillColor(INK)
    c.setFont(MONO, 12.5)
    code = [
        "git clone https://github.com/Hoya1203/gieok",
        "pip install -r requirements.txt",
        "uvicorn server.app:app          # open http://localhost:8000",
    ]
    y = H - 170
    c.setFillColor(SOFT)
    c.rect(64, y - 66, W - 128, 84, stroke=0, fill=1)
    c.setFillColor(INK)
    for line in code:
        c.drawString(80, y, line)
        y -= 22
    bullets(
        c,
        [
            ("Live demo", "https://gieok.onrender.com — free plan, wakes on first request (about 30s)."),
            ("With Meko", "add MEKO_API_KEY and run scripts/seed_datapack.py; the badge turns to `Meko memory · live`."),
            ("Evidence", "docs/LIVE-RUN.md records the live run: 14 memories written, 12 active, 2 superseded, 1 promoted."),
        ],
        64,
        H - 300,
        W - 128,
    )
    c.showPage()
    c.save()
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    build()
