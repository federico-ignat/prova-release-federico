#!/usr/bin/env python3
"""Genera il modulo PDF compilabile "Documento applicabilità controlli".

L'elenco dei controlli è letto da docs/controlli.json, così ogni modifica
passa da Pull Request e resta tracciata.
"""
import json
import math
import os
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

ROWS_PER_PAGE = 8


def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def load_controls(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    controls = []
    for item in data:
        controls.append((
            str(item["n"]),
            item["controllo"],
            item.get("implementazione", ""),
            item.get("descrizione", ""),
        ))
    if not controls:
        raise SystemExit("::error::Nessun controllo trovato nel file JSON.")
    return controls


def main():
    tag = env("TAG_NAME")
    project_name = env("PROJECT_NAME", "GitHub")
    responsible_name = env("RESPONSIBLE_NAME", "DA COMPILARE")
    release_date = env("RELEASE_DATE")[:10] or "N/D"
    controls = load_controls(env("CONTROLS_FILE", "docs/controlli.json"))

    safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "-", tag).strip("-.") or "release"
    filename = f"modulo-verifica-controlli_{safe_tag}.pdf"
    document_title = "DOCUMENTO CONTROLLI"

    page_width, page_height = landscape(A4)
    pdf = canvas.Canvas(filename, pagesize=landscape(A4))
    form = pdf.acroForm
    pdf.setTitle(document_title)
    pdf.setSubject(document_title)
    pdf.setAuthor(responsible_name)

    info_style = ParagraphStyle("Info", parent=getSampleStyleSheet()["Normal"],
                                fontName="Helvetica", fontSize=8, leading=10)

    margin = 30
    table_width = page_width - 2 * margin
    column_widths = [42, 205, 95, table_width - 42 - 205 - 95]
    header_height = 30
    row_height = 42
    headings = ["N°", "Controllo", "Implementazione", "Descrizione"]
    pages = [controls[i:i + ROWS_PER_PAGE]
             for i in range(0, len(controls), ROWS_PER_PAGE)]
    total_pages = len(pages)

    def info_line(text, y):
        para = Paragraph(text, info_style)
        para.wrap(table_width, 20)
        para.drawOn(pdf, margin, y)

    def draw_page(page_number, page_controls):
        pdf.setFillColor(colors.black)
        if page_number == 1:
            pdf.setFont("Helvetica-Bold", 15)
            pdf.drawCentredString(page_width / 2, page_height - 34,
                                  "DOCUMENTO APPLICABILITÀ CONTROLLI")
            info_line(f"<b>Progetto:</b> {escape(project_name)}", page_height - 62)
            info_line(f"<b>Responsabile Ufficio IT:</b> {escape(responsible_name)}",
                      page_height - 78)
            info_line(f"<b>Release:</b> {escape(tag)} &nbsp;&nbsp; "
                      f"<b>Data:</b> {escape(release_date)}", page_height - 94)
            table_top = page_height - 111
        else:
            table_top = page_height - 28

        table_bottom = table_top - header_height - len(page_controls) * row_height
        xs = [margin]
        for width in column_widths:
            xs.append(xs[-1] + width)

        pdf.setFillColor(colors.lightgrey)
        pdf.rect(margin, table_top - header_height, table_width, header_height,
                 fill=1, stroke=0)
        pdf.setStrokeColor(colors.black)
        pdf.setLineWidth(0.7)
        for x in xs:
            pdf.line(x, table_bottom, x, table_top)
        pdf.line(margin, table_top, page_width - margin, table_top)
        pdf.line(margin, table_top - header_height, page_width - margin,
                 table_top - header_height)
        pdf.line(margin, table_bottom, page_width - margin, table_bottom)

        pdf.setFillColor(colors.black)
        pdf.setFont("Helvetica-Bold", 8)
        for index, heading in enumerate(headings):
            pdf.drawCentredString((xs[index] + xs[index + 1]) / 2,
                                  table_top - header_height / 2 - 3, heading)

        for row_index, (number, title, status, description) in enumerate(page_controls):
            row_top = table_top - header_height - row_index * row_height
            row_bottom = row_top - row_height
            pdf.line(margin, row_bottom, page_width - margin, row_bottom)

            pdf.setFillColor(colors.black)
            pdf.setFont("Helvetica", 8)
            pdf.drawCentredString((xs[0] + xs[1]) / 2,
                                  row_bottom + row_height / 2 - 3, number)

            lines, current = [], ""
            available = column_widths[1] - 12
            for word in title.split():
                candidate = f"{current} {word}".strip()
                if pdf.stringWidth(candidate, "Helvetica", 8) <= available:
                    current = candidate
                else:
                    if current:
                        lines.append(current)
                    current = word
            if current:
                lines.append(current)

            line_height = 10
            text_y = row_bottom + (row_height + (len(lines) - 1) * line_height) / 2 - 3
            for line in lines:
                pdf.drawString(xs[1] + 6, text_y, line)
                text_y -= line_height

            field_y = row_bottom + 9
            field_height = row_height - 18
            common = dict(
                fontName="Helvetica", fontSize=8, textColor=colors.black,
                borderColor=colors.grey, fillColor=colors.white,
                borderWidth=0.6, forceBorder=True, y=field_y, height=field_height,
            )
            safe = number.replace(".", "_")
            form.textfield(
                name=f"implementazione_{safe}",
                tooltip=f"Implementazione del controllo {number}",
                value=status, x=xs[2] + 5, width=column_widths[2] - 10, **common,
            )
            form.textfield(
                name=f"descrizione_{safe}",
                tooltip=f"Descrizione del controllo {number}",
                value=description, x=xs[3] + 5, width=column_widths[3] - 10,
                fieldFlags="multiline", **common,
            )

        pdf.setFillColor(colors.black)
        pdf.setFont("Helvetica", 8)
        pdf.drawRightString(page_width - margin, 20,
                            f"Pagina {page_number} di {total_pages}")

    for page_number, page_controls in enumerate(pages, start=1):
        draw_page(page_number, page_controls)
        if page_number < total_pages:
            pdf.showPage()

    pdf.save()
    print(f"PDF creato: {filename} ({len(controls)} controlli, {total_pages} pagine)")


if __name__ == "__main__":
    main()
