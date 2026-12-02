"""Downloadable PDF report for one saved disease check (same content as the web report page).

Built only from the stored record, its photo and the knowledge base: result, how it was decided, the disease,
symptoms, causes, a 5-step action plan (confirm, manage, prevent, sustainable practices, monitor), when to seek
advice and the limitations.
"""

# ruff: noqa: E501  (report layout reads better unwrapped)
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.knowledge import diseases as knowledge
from app.models import DiseaseDetection

GREEN = colors.HexColor("#1F5E3A")
LIGHT = colors.HexColor("#EAF3EC")
GREY = colors.HexColor("#555555")
LINE = colors.HexColor("#C9D8CD")
BODY = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=3)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8.5, leading=11.5, textColor=GREY)
CELL = ParagraphStyle("c", parent=BODY, fontSize=9, leading=12, spaceAfter=0)
CELLB = ParagraphStyle("cb", parent=CELL, fontName="Helvetica-Bold")
H1 = ParagraphStyle("h1", parent=BODY, fontName="Helvetica-Bold", fontSize=20, leading=25, textColor=GREEN)
H2 = ParagraphStyle(
    "h2",
    parent=BODY,
    fontName="Helvetica-Bold",
    fontSize=12.5,
    leading=16,
    textColor=GREEN,
    spaceBefore=10,
    spaceAfter=4,
)
STEP = ParagraphStyle("st", parent=BODY, fontName="Helvetica-Bold", spaceBefore=6, spaceAfter=2)
EYEBROW = ParagraphStyle("e", parent=SMALL, fontName="Helvetica-Bold", textColor=GREEN)

OUTCOME = {
    "possible_disease": "Possible disease",
    "possible_healthy": "Possibly healthy",
    "uncertain": "Uncertain result",
}
# Characters the built-in PDF fonts cannot draw: >=, <=, arrows, multiplication and minus signs.
_REPLACE = {
    chr(0x2265): ">=",
    chr(0x2264): "<=",
    chr(0x2192): "->",
    chr(0x2190): "<-",
    chr(0xD7): "x",
    chr(0x2212): "-",
}


def _t(text: Any) -> str:
    """Escape for reportlab markup and keep to characters the built-in fonts can draw."""
    s = "".join(_REPLACE.get(ch, ch) for ch in str(text))
    s = s.encode("cp1252", errors="replace").decode("cp1252")
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.1f} %"


def _bullets(items: list[str] | tuple[str, ...]) -> ListFlowable:
    return ListFlowable(
        [ListItem(Paragraph(_t(i), BODY), leftIndent=10) for i in items],
        bulletType="bullet", start="•", leftIndent=12, bulletFontSize=8, bulletColor=GREEN,
    )  # fmt: skip


def _table(rows: list[list[str]], widths: list[float], header: bool) -> Table:
    data = [
        [
            Paragraph(_t(c), CELLB if (header and i == 0) or (not header and j == 0) else CELL)
            for j, c in enumerate(r)
        ]
        for i, r in enumerate(rows)
    ]
    t = Table(data, colWidths=widths)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), LIGHT))
    t.setStyle(TableStyle(style))
    return t


def _photo(path: Path | None) -> Image | None:
    if path is None or not path.is_file():
        return None
    try:
        with PILImage.open(path) as src:
            im = src.convert("RGB")
        im.thumbnail((700, 700))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        w, h = im.size
    except OSError:
        return None
    buf.seek(0)
    scale = min(62 * mm / w, 62 * mm / h)
    return Image(buf, width=w * scale, height=h * scale)


def build_pdf(rec: DiseaseDetection, image: Path | None) -> bytes:
    e: dict[str, Any] = rec.explanation or {}
    outcome = e.get("outcome") or ("possible_healthy" if rec.is_healthy else "possible_disease")
    kn = None if rec.is_healthy else knowledge.info(knowledge.key_for_label(rec.disease_label))
    part = "fruit" if e.get("part") == "fruit" else "leaf"
    model = e.get("model") or {}
    when = rec.detected_at.strftime("%d %b %Y, %H:%M UTC")
    story: list[Any] = [
        Paragraph("AGRI-SENSE  |  PLANT DISEASE SCREENING REPORT", EYEBROW),
        Paragraph(_t(rec.disease_label), H1),
        Paragraph(_t(f"{OUTCOME.get(outcome, outcome)}  |  report #{rec.id}  |  {when}"), SMALL),
        Spacer(1, 6),
    ]
    n = 0

    def section(title: str) -> Paragraph:
        nonlocal n
        n += 1
        return Paragraph(f"{n}. {_t(title)}", H2)

    # 1. summary
    margin = e.get("margin")
    rows = [
        ["Prediction", rec.disease_label],
        ["Result", OUTCOME.get(outcome, outcome)],
        [
            "Model confidence",
            _pct(float(rec.confidence))
            + (f" (lead over 2nd choice: {margin * 100:.1f} points)" if margin is not None else ""),
        ],
        ["Crop", f"{e.get('crop') or '-'}" + (f" (from {e['crop_source']})" if e.get("crop_source") else "")],
        ["Photo of", part.capitalize()],
    ]
    if not rec.is_healthy:
        sev = "not estimated for fruit photos" if part == "fruit" else rec.severity + (
            f" (about {rec.affected_area_pct} % of the leaf discoloured, colour estimate)" if rec.affected_area_pct is not None else ""
        )  # fmt: skip
        rows.append(["Severity", sev])
    rows.append(["Conclusion", e.get("reason") or "-"])
    photo = _photo(image)
    info_table = _table(rows, [32 * mm, 72 * mm if photo else 138 * mm], header=False)
    summary: Any = Table([[photo, info_table]], colWidths=[66 * mm, 108 * mm]) if photo else info_table
    if photo:
        summary.setStyle(
            TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
        )
    story += [section("Result summary"), summary]

    # 2. how it was decided
    story.append(section("How the prediction was made"))
    story.append(Paragraph(_t(
        f"The photo was analysed by {model.get('name', 'the disease model')}"
        f"{' (' + model['version'] + ')' if model.get('version') else ''}, an image classifier run on the AGRI-SENSE "
        "server with ONNX Runtime. The model gives a probability for each disease it knows; the app accepts an "
        "answer only if every check below passes."), BODY))  # fmt: skip
    checks = e.get("checks") or []
    if checks:
        story.append(_table([["Check", "Result", "Detail"]] + [
            [c.get("rule", "").replace("_", " "), "passed" if c.get("passed") else "failed", c.get("detail", "")] for c in checks
        ], [42 * mm, 18 * mm, 114 * mm], header=True))  # fmt: skip
    if rec.top_k:
        story.append(Spacer(1, 4))
        story.append(Paragraph("Most likely classes according to the model:", SMALL))
        story.append(_bullets([f"{c.get('label')}: {_pct(c.get('confidence'))}" for c in rec.top_k]))

    # 3+. knowledge and the action plan
    if kn:
        story += [section(f"About {kn['name']}"), Paragraph(_t(kn["what"]), BODY),
                  Paragraph(_t(f"Cause: {kn['pathogen']} ({kn['pathogen_type']}). Crops affected: {', '.join(kn['crops'])}."), SMALL)]  # fmt: skip
        story += [section("Symptoms to look for"), _bullets(kn["symptoms"])]
        story += [section("Why it occurs and how it spreads"),
                  Paragraph(f"<b>Why it occurs:</b> {_t(kn['causes'])}", BODY),
                  Paragraph(f"<b>Favourable conditions:</b> {_t(kn['conditions'])}", BODY),
                  Paragraph(f"<b>How it spreads:</b> {_t(kn['spread'])}", BODY)]  # fmt: skip
        story.append(section("How to overcome it: action plan"))
        what = "fruit" if part == "fruit" else "leaves"
        steps: list[tuple[str, Any]] = [
            ("Step 1. Confirm", Paragraph(_t(f"Check more {what} for the symptoms above and confirm with an agronomist or extension officer before any treatment."), BODY)),
            ("Step 2. Manage now", _bullets(kn["management"])),
            ("Step 3. Prevent it coming back", _bullets(kn["prevention"])),
            ("Step 4. Sustainable practices", _bullets(kn["sustainable"])),
            ("Step 5. Keep monitoring", _bullets(kn["monitor"])),
        ]  # fmt: skip
        for title, body in steps:
            story.append(KeepTogether([Paragraph(_t(title), STEP), body]))
        story += [section("When to seek expert advice"), Paragraph(_t(kn["seek_advice"]), BODY)]
    elif outcome == "possible_healthy":
        guide = knowledge.HEALTHY_GUIDANCE
        story += [
            section("What to do next"),
            _bullets(list(guide.get("monitor", [])) + list(guide.get("prevention", []))),
        ]
    elif outcome == "uncertain":
        story += [section("What to do next"), Paragraph(_t(
            f"The model was not confident enough to name a disease. Take a new photo of one {part} in good light "
            "against a plain background, or ask an agronomist."), BODY)]  # fmt: skip

    story += [
        section("Limitations"),
        _bullets(e.get("limitations") or ["Screening aid only, not a diagnosis."]),
    ]
    if kn:
        story.append(Paragraph(_t(f"Disease information: {kn.get('source', '')}"), SMALL))
    story += [
        Spacer(1, 10),
        Paragraph(
            _t(f"Generated by AGRI-SENSE from saved check #{rec.id}. A screening aid, not a diagnosis."),
            SMALL,
        ),
    ]

    def footer(c: Any, doc: Any) -> None:
        c.saveState()
        c.setFont("Helvetica", 8)
        c.setFillColor(GREY)
        c.drawString(18 * mm, 10 * mm, f"AGRI-SENSE disease report #{rec.id}")
        c.drawRightString(192 * mm, 10 * mm, f"Page {doc.page}")
        c.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=f"AGRI-SENSE disease report #{rec.id}", author="AGRI-SENSE").build(story, onFirstPage=footer, onLaterPages=footer)  # fmt: skip
    return buf.getvalue()
