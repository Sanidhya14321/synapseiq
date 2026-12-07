"""Build docs/demo/SynapseIQ.pptx from the screenshots in docs/demo/media (needs python-pptx)."""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

MEDIA = Path("docs/demo/media")
BG, FG, ACCENT, MUTED = RGBColor(0x10, 0x14, 0x18), RGBColor(0xEE, 0xF1, 0xF4), RGBColor(0xFF, 0xD8, 0x4A), RGBColor(0x9A, 0xA5, 0xB0)
SLIDES = [
    ("SynapseIQ", "Governed analytics and protected metric releases on PostgreSQL, built on the 2nd Brain Labs Synapse-generated MCP server",
     None, ["Hackathon build · runs locally on synthetic or real retail data · 7 December 2026"]),
    ("The problem", "One wrong metric definition silently misleads everyone who asks", None,
     ["Analysts ask in plain English; an AI agent picks a view and answers.",
      "If someone redefines net sales as gross order amount, every answer is wrong, and nobody notices.",
      "Normal review checks the SQL text, not the numbers it produces for each role."]),
    ("Governed answers", "Every answer is a tool call, with SQL, sources, lineage and audit", "answer.png",
     ["Catalog and tools are filtered per caller (role, row scope, PII).",
      "Discovery and queries go through the Synapse-generated MCP server."]),
    ("Private rehearsal blocks bad releases", "The gross-as-net candidate fails 8 of 11 oracle cases and never goes live", "rehearsal-blocked.png",
     ["Disposable side backend, independent integer-cent oracle.",
      "R03: North 40.00 too high, South 10.15 too high. Approval is refused (409)."]),
    ("The correct candidate passes 11/11", "For the full analyst and the South row-scoped role", "rehearsal-passed.png",
     ["The stager cannot approve their own release (separation of duties).",
      "Rehearsal results are bound to the base revision."]),
    ("A separate reviewer approves", "Publication is compare-and-set; rollback restores the prior revision", "approved.png",
     ["A stale rehearsal is refused (409 rehearsal_stale) once another release lands.",
      "The backend itself refuses direct activation without a release (403)."]),
    ("Answers served by the release", "Analyst sees all regions; the South user sees only South, matching the oracle to the cent", "ask-analyst.png",
     ["Each answer names its release and rehearsal, plus a transport_trace of the generated-server calls."]),
    ("Evidence", "Re-run of every gate on 7 December 2026", None,
     ["Unit tests: 99 pass, including PostgreSQL warehouse parity",
      "Fixture acceptance: e2e 15/15, held-out eval 96/96, policy red team 20/20 blocked, approvals 8/8, browser E2E across 5 roles plus mobile",
      "make judge-proof: 13/13 steps; receipt verified offline (python -m eval.check_receipt)",
      "CI green on main; Synapse connector parity is checked in CI",
      "Real data (UCI Online Retail II on PostgreSQL 17): 10/10 checks match independent ground truth"]),
    ("Try it", "No account or key needed", None,
     ["make setup && make dev   → http://127.0.0.1:8002 (password local-demo)",
      "make judge-proof STATE=.synapseiq/<new-dir> PORT_BASE=8150",
      "make fixture-acceptance STATE=.synapseiq/<new-dir> PORT_BASE=8120",
      "Silent demo video: docs/demo/media/synapseiq-demo.mp4"]),
]


def text(slide, left, top, width, height, lines, size, color, bold=False):
    frame = slide.shapes.add_textbox(left, top, width, height).text_frame
    frame.word_wrap = True
    for i, line in enumerate(lines):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text, p.font.size, p.font.color.rgb, p.font.bold = line, Pt(size), color, bold
        p.space_after = Pt(8)


deck = Presentation()
deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
for title, subtitle, image, bullets in SLIDES:
    s = deck.slides.add_slide(deck.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = BG
    text(s, Inches(0.6), Inches(0.4), Inches(12), Inches(0.9), [title], 36, FG, True)
    text(s, Inches(0.6), Inches(1.2), Inches(12), Inches(0.8), [subtitle], 18, ACCENT)
    if image:
        s.shapes.add_picture(str(MEDIA / image), Inches(0.6), Inches(2.1), height=Inches(5.0))
        text(s, Inches(8.9), Inches(2.2), Inches(4.0), Inches(5), ["• " + b for b in bullets], 15, MUTED)
    else:
        text(s, Inches(0.6), Inches(2.3), Inches(12), Inches(5), ["• " + b for b in bullets], 20, MUTED)
deck.save("docs/demo/SynapseIQ.pptx")
print("wrote docs/demo/SynapseIQ.pptx")
