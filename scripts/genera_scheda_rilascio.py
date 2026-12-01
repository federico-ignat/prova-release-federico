#!/usr/bin/env python3
"""Genera la Scheda di Rilascio PDF leggendo da GitHub i dati tracciabili
richiesti dalla procedura (Revisione 4): autore, revisori, approvazioni,
merge e deployment. Le informazioni non determinabili automaticamente
restano "DA COMPILARE".
"""
import json
import os
import re
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

TODO = "DA COMPILARE"
OK = "CONFORME"
KO = "NON CONFORME"
CHECK = "DA VERIFICARE"
FIELD = "__CAMPO_VUOTO__"  # cella vuota da compilare a mano


class FormField(Flowable):
    """Campo di testo compilabile (evidenziato in giallo) dentro una tabella."""

    count = 0

    def __init__(self, width, height=26):
        super().__init__()
        self.width = width
        self.height = height
        FormField.count += 1
        self.name = f"campo_{FormField.count}"

    def wrap(self, avail_width, avail_height):
        return self.width, self.height

    def draw(self):
        x, y = self.canv.absolutePosition(0, 0)
        self.canv.acroForm.textfield(
            name=self.name,
            tooltip="Campo da compilare a mano",
            value="",
            x=x, y=y,
            width=self.width, height=self.height,
            fontName="Helvetica", fontSize=8,
            textColor=colors.black,
            borderColor=colors.grey,
            fillColor=colors.HexColor("#FFF6C8"),
            borderWidth=0.6,
            forceBorder=True,
            fieldFlags="multiline",
        )


# ---------------------------------------------------------------- utilità
def env(name, default=""):
    return (os.environ.get(name) or default).strip()


def run(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.stdout.strip() if res.returncode == 0 else ""


def gh(path):
    """Chiama la GitHub API con gh. Ritorna una lista/dict oppure None."""
    res = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        print(f"::warning::Chiamata API non riuscita: {path}")
        return None
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        return None
    # --slurp restituisce una lista di pagine: le appiattisco
    if isinstance(data, list) and data and all(isinstance(p, list) for p in data):
        return [item for page in data for item in page]
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        return data[0]
    return data


def day(value):
    return value[:10] if value else TODO


def split_users(value):
    return [u.strip().lower() for u in re.split(r"[,\s]+", value) if u.strip()]


# ------------------------------------------------------- raccolta dati GitHub
def find_commits(tag):
    sha = run(["git", "rev-list", "-n", "1", f"refs/tags/{tag}"])
    prev = run(["git", "describe", "--tags", "--abbrev=0", f"{tag}^"])
    rng = f"{prev}..{tag}" if prev else tag
    commits = run(["git", "rev-list", rng]).splitlines()[:200]
    return sha, prev, commits or ([sha] if sha else [])


def collect_pull_requests(repo, commits):
    numbers = set()
    for commit in commits:
        pulls = gh(f"repos/{repo}/commits/{commit}/pulls") or []
        for pr in pulls:
            if isinstance(pr, dict) and pr.get("number"):
                numbers.add(pr["number"])

    result = []
    for number in sorted(numbers):
        pr = gh(f"repos/{repo}/pulls/{number}")
        if not isinstance(pr, dict) or not pr.get("merged_at"):
            continue
        reviews = gh(f"repos/{repo}/pulls/{number}/reviews") or []
        latest = {}
        for rev in reviews:
            user = (rev.get("user") or {}).get("login")
            if user:
                latest[user] = rev  # l'ultimo stato per revisore
        result.append({
            "number": number,
            "title": pr.get("title", ""),
            "author": (pr.get("user") or {}).get("login", "N/D"),
            "merged_by": (pr.get("merged_by") or {}).get("login", "N/D"),
            "created_at": pr.get("created_at"),
            "merged_at": pr.get("merged_at"),
            "branch": (pr.get("head") or {}).get("ref", "N/D"),
            "reviewers": {u: r.get("state", "") for u, r in latest.items()},
            "approval_dates": {
                u: r.get("submitted_at") for u, r in latest.items()
                if r.get("state") == "APPROVED"
            },
        })
    return result


def collect_deployments(repo, sha):
    if not sha:
        return []
    deployments = gh(f"repos/{repo}/deployments?sha={sha}") or []
    result = []
    for dep in deployments:
        if not isinstance(dep, dict):
            continue
        statuses = gh(f"repos/{repo}/deployments/{dep['id']}/statuses") or []
        state = statuses[0].get("state") if statuses else "N/D"
        result.append({
            "environment": dep.get("environment", "N/D"),
            "creator": (dep.get("creator") or {}).get("login", "N/D"),
            "created_at": dep.get("created_at"),
            "state": state,
        })
    return result


# ------------------------------------------------------------ verifiche
def evaluate(prs, deployments, owners, ict_managers):
    """Verifica i requisiti della procedura. Ritorna [(controllo, esito, nota)]."""
    rows = []
    lower = lambda s: s.lower()

    rows.append((
        "Modifiche rilasciate tramite Pull Request",
        OK if prs else CHECK,
        f"{len(prs)} PR integrate" if prs else "Nessuna PR trovata per il tag",
    ))

    selfapp = [p["number"] for p in prs
               if p["reviewers"].get(p["author"]) == "APPROVED"]
    rows.append((
        "Nessuna auto-approvazione",
        OK if prs and not selfapp else (KO if selfapp else CHECK),
        f"Auto-approvate: {selfapp}" if selfapp else "",
    ))

    noapp = [p["number"] for p in prs
             if not any(s == "APPROVED" and u != p["author"]
                        for u, s in p["reviewers"].items())]
    rows.append((
        "Almeno un'approvazione di un revisore diverso dall'autore",
        OK if prs and not noapp else (KO if noapp else CHECK),
        f"PR senza approvazione: {noapp}" if noapp else "",
    ))

    if owners:
        bad = [p["number"] for p in prs if lower(p["merged_by"]) not in owners]
        rows.append((
            "Merge eseguito da Deployment Owner / Backup",
            OK if prs and not bad else (KO if bad else CHECK),
            f"PR con merge non autorizzato: {bad}" if bad else "",
        ))

        bad_cross = []
        for p in prs:
            if lower(p["author"]) in owners:
                others = owners - {lower(p["author"])}
                approved = {lower(u) for u, s in p["reviewers"].items()
                            if s == "APPROVED"}
                if not (others & approved):
                    bad_cross.append(p["number"])
        rows.append((
            "Approvazione incrociata se l'autore è un Deployment Owner",
            OK if not bad_cross else KO,
            f"PR senza approvazione incrociata: {bad_cross}" if bad_cross else "",
        ))
    else:
        rows.append(("Merge eseguito da Deployment Owner / Backup", CHECK,
                     "Variabile DEPLOYMENT_OWNER non configurata"))
        rows.append(("Approvazione incrociata se l'autore è un Deployment Owner",
                     CHECK, "Variabile DEPLOYMENT_OWNER non configurata"))

    if deployments and owners:
        bad_dep = [d["creator"] for d in deployments
                   if lower(d["creator"]) not in owners]
        rows.append((
            "Deployment in produzione eseguito da Deployment Owner / Backup",
            OK if not bad_dep else KO,
            f"Eseguito da: {bad_dep}" if bad_dep else "",
        ))
    else:
        rows.append(("Deployment in produzione eseguito da Deployment Owner / Backup",
                     CHECK, "Nessun deployment GitHub registrato per il tag"))

    approved_ict = sorted({
        u for p in prs for u, s in p["reviewers"].items()
        if s == "APPROVED" and lower(u) in ict_managers
    })
    rows.append((
        "Autorizzazione formale dell'ICT Manager prima del deployment",
        OK if approved_ict else TODO,
        f"Approvata da {', '.join(approved_ict)}" if approved_ict
        else "Non rilevabile da GitHub: inserire a mano",
    ))
    return rows


# --------------------------------------------------------------- PDF
def build_pdf(ctx):
    styles = getSampleStyleSheet()
    cell = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=8, leading=10,
                          wordWrap="CJK")
    head = ParagraphStyle("Head", parent=cell, fontName="Helvetica-Bold")
    title = ParagraphStyle("Title", parent=styles["Heading1"], fontSize=16,
                           alignment=TA_CENTER, textColor=colors.black)
    section = ParagraphStyle("Section", parent=styles["Heading2"], fontSize=10,
                             alignment=TA_LEFT, textColor=colors.black, spaceAfter=6)

    def p(value, style=cell):
        text = escape(str(value)).replace("\n", "<br/>")
        return Paragraph(text or " ", style)

    def table(data, widths):
        rows = [[FormField(widths[j] - 10) if i > 0 and v in (TODO, FIELD)
                 else p(v, head if i == 0 else cell)
                 for j, v in enumerate(row)]
                for i, row in enumerate(data)]
        t = Table(rows, colWidths=widths, repeatRows=1, hAlign="CENTER")
        t.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        return t

    def footer(canvas, _doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(36, 15, "Avanzamento - Rilascio PDF Software")
        canvas.drawRightString(559, 15, f"N° {canvas.getPageNumber()}")

    def make_canvas(filename, **kwargs):
        from reportlab.pdfgen import canvas as cv
        c = cv.Canvas(filename, **kwargs)
        c.setTitle("ROADMAP RILASCIO PDF")
        c.setAuthor(ctx["author_pdf"])
        c.setSubject("ROADMAP RILASCIO PDF")
        return c

    prs, deps = ctx["prs"], ctx["deployments"]
    story = []

    header = Table(
        [[p("EL.COM"),
          Paragraph("<b>ROADMAP RILASCIO PDF</b>", title),
          p(f"{ctx['tag']}\n{day(ctx['date'])}")]],
        colWidths=[80, 350, 70], rowHeights=[60], hAlign="CENTER")
    header.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 1, colors.black),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story += [header, Spacer(1, 15), Paragraph("INFORMAZIONI PROGETTO", section)]

    authors = sorted({pr["author"] for pr in prs}) or [TODO]
    first_open = min((pr["created_at"] for pr in prs if pr["created_at"]), default=None)
    info = Table([
        [p("Titolo Progetto:", head), p(ctx["release_name"])],
        [p("Repository:", head), p(ctx["repo"])],
        [p("Procedura:", head), p("Revisione 4 del 26/11/2026")],
        [p("Sviluppatore/i (autori PR):", head),
         FormField(310) if authors == [TODO] else p(", ".join(authors))],
        [p("Data inizio sviluppo:", head),
         FormField(310) if not first_open else p(day(first_open))],
        [p("Data di fine:", head), p(day(ctx["date"]))],
        [p("Commit del tag:", head), p(ctx["sha"][:12] or "N/D")],
    ], colWidths=[180, 320], hAlign="CENTER")
    info.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story += [info, Spacer(1, 8),
              p("I campi evidenziati in giallo sono da compilare a mano."),
              Spacer(1, 15)]

    def add(heading, data, widths=(120, 120, 260)):
        # KeepTogether: titolo e tabella restano sulla stessa pagina
        story.append(KeepTogether([Paragraph(heading, section),
                                   table(data, list(widths)),
                                   Spacer(1, 15)]))

    add("1. Analisi delle specifiche",
        [["Data Apertura", "Data Completamento", "Note"], [TODO, TODO, TODO]])

    dev_rows = [
        [day(pr["created_at"]), day(pr["merged_at"]),
         f"#{pr['number']} {pr['branch']} (autore: {pr['author']})"]
        for pr in prs
    ] or [[TODO, TODO, TODO]]
    add("2. Sviluppo",
        [["Data di apertura", "Data di completamento", "Branch / PR"]] + dev_rows)

    add("3. Test autonomi dello sviluppatore",
        [["Data di apertura", "Data di completamento", "Risultato"], [TODO, TODO, TODO]])

    add("4. Validazione dei test (ICT Manager e Process Owner)",
        [["Data di validazione", "Approvato da", "Esito Test"], [TODO, TODO, TODO]])

    approvals = [(u, day(d), pr["number"]) for pr in prs
                 for u, d in pr["approval_dates"].items()]
    ict = [a for a in approvals if a[0].lower() in ctx["ict_managers"]]
    add("5. Validazione per il rilascio (autorizzazione ICT Manager)",
        [["Data di validazione", "Approvato da", "Note"]] + (
            [[a[1], a[0], f"Approvazione su PR #{a[2]}"] for a in ict]
            if ict else [[TODO, TODO, "Autorizzazione formale non rilevabile da GitHub"]]))

    prod = [["Data di rilascio", "Responsabile Merge", "Deployment"]]
    for pr in prs:
        dep = "; ".join(
            f"{d['environment']} – {d['creator']} – {d['state']}" for d in deps
        ) or "Nessun deployment registrato"
        prod.append([day(pr["merged_at"]),
                     f"{pr['merged_by']} (PR #{pr['number']})", dep])
    if len(prod) == 1:
        prod.append([TODO, TODO, TODO])
    add("6. Rilascio in produzione", prod)

    add("7. Manutenzioni e aggiornamenti",
        [["Feedback ricevuti", "Azioni correttive", "Note"], [TODO, TODO, TODO]])
    add("8. Azioni correttive",
        [["Descrizione azione", "Azioni correttive", "Note"], [FIELD, FIELD, FIELD]])

    trace = [["PR", "Autore", "Revisori (stato)", "Merge"]]
    for pr in prs:
        revs = ", ".join(f"{u} ({s})" for u, s in pr["reviewers"].items()) or "Nessuno"
        trace.append([f"#{pr['number']} {pr['title']}", pr["author"], revs,
                      f"{pr['merged_by']}\n{day(pr['merged_at'])}"])
    if len(trace) == 1:
        trace.append(["Nessuna PR trovata", "", "", ""])
    add("9. Tracciabilità GitHub", trace, (150, 70, 200, 80))

    checks = [["Controllo", "Esito", "Note"]] + [list(r) for r in ctx["checks"]]
    add("10. Verifica di conformità alla procedura", checks, (230, 80, 190))

    doc = SimpleDocTemplate(ctx["pdf_filename"], pagesize=A4,
                            rightMargin=36, leftMargin=36, topMargin=36,
                            bottomMargin=36, title="ROADMAP RILASCIO PDF",
                            author=ctx["author_pdf"])
    doc.build(story, onFirstPage=footer, onLaterPages=footer,
              canvasmaker=make_canvas)


# ------------------------------------------------------------------ main
def main():
    repo = env("REPOSITORY")
    tag = env("TAG_NAME")
    owners = set(split_users(env("DEPLOYMENT_OWNER") + " " + env("BACKUP_DEPLOYMENT_OWNER")))
    ict_managers = set(split_users(env("ICT_MANAGER")))

    sha, prev, commits = find_commits(tag)
    prs = collect_pull_requests(repo, commits)
    deployments = collect_deployments(repo, sha)

    safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "-", tag).strip("-.") or "release"
    ctx = {
        "repo": repo,
        "tag": tag,
        "sha": sha,
        "release_name": env("RELEASE_NAME", tag),
        "date": env("RELEASE_DATE") or run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"]),
        "author_pdf": env("PDF_AUTHOR", "Ufficio IT"),
        "prs": prs,
        "deployments": deployments,
        "ict_managers": ict_managers,
        "checks": evaluate(prs, deployments, owners, ict_managers),
        "pdf_filename": f"Scheda_Rilascio_{safe_tag}.pdf",
    }
    build_pdf(ctx)
    print(f"PDF generato: {ctx['pdf_filename']} (tag precedente: {prev or 'nessuno'})")

    failed = [c for c in ctx["checks"] if c[1] == KO]
    if failed:
        print("::warning::Controlli non conformi: " + "; ".join(c[0] for c in failed))


if __name__ == "__main__":
    main()
