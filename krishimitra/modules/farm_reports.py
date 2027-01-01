from __future__ import annotations

from datetime import date
from typing import Any


def _escape_pdf_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_simple_pdf(title: str, lines: list[str]) -> bytes:
    """Create a dependency-free, text-only PDF for Farm Plan reports."""
    safe_lines = [_escape_pdf_text(str(line).encode("ascii", "replace").decode("ascii")) for line in lines]
    text_stream = "BT\n/F1 11 Tf\n72 760 Td\n"
    for index, line in enumerate([title, *safe_lines]):
        if index:
            text_stream += "0 -18 Td\n"
        text_stream += f"({line[:95]}) Tj\n"
    text_stream += "ET"

    objects: list[str] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(text_stream.encode('ascii'))} >>\nstream\n{text_stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = "%PDF-1.4\n"
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf.encode("latin-1")))
        pdf += f"{number} 0 obj\n{body}\nendobj\n"
    xref_offset = len(pdf.encode("latin-1"))
    pdf += "xref\n"
    pdf += f"0 {len(objects) + 1}\n"
    pdf += "0000000000 65535 f \n"
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n"
    pdf += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF"
    )
    return pdf.encode("latin-1")


def farm_plan_report_lines(profile: dict[str, Any], notes: list[str] | None = None) -> list[str]:
    lines = [
        f"District: {profile.get('district', 'Not set')}",
        f"Block/Tehsil: {profile.get('block') or 'Not supplied'}",
        f"Village: {profile.get('village') or 'Not supplied'}",
        f"Area: {profile.get('area_acres') or profile.get('area_value') or 'Not set'} acres",
        f"Season: {profile.get('season') or 'Not set'}",
        f"Soil group: {profile.get('soil_group') or 'Not set'}",
        f"Soil texture: {profile.get('soil_texture') or 'Not set'}",
        f"Soil data source: {profile.get('data_source') or 'Unknown'}",
        f"Soil test status: {'Test record available' if profile.get('soil_test_date') else 'No test date recorded'}",
        "Status: Demonstration/report output; not an agronomic prescription.",
        f"Report date: {date.today().isoformat()}",
    ]
    if notes:
        lines.extend(notes)
    return lines
