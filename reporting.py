"""Small, self-contained A4 report-sheet renderer."""

from __future__ import annotations

from html import escape


def _e(value) -> str:
    return escape("" if value is None else str(value))


def render_report(data: dict) -> str:
    school = data["school"]
    student = data["student"]
    details = data["details"]
    logo = data.get("logo_uri")
    signature = data.get("signature_uri")
    initials = "".join(word[0] for word in str(school.get("school_name", "")).split() if word)[:4].upper() or "S"
    logo_html = f'<img class="logo" src="{logo}" alt="School logo">' if logo else f'<div class="logo-placeholder">{_e(initials)}</div>'
    signature_html = f'<img class="signature" src="{signature}" alt="Principal signature">' if signature else '<div class="signline"></div>'

    if data["report_type"] == "Mid-term Report":
        score_headers = ("Test 1<br><small>/50</small>", "Test 2<br><small>/50</small>")
        raw_mark_label = "Test 1 and Test 2"
    else:
        score_headers = ("CAT<br><small>/30</small>", "Exams<br><small>/70</small>")
        raw_mark_label = "CAT and Exam"

    score_rows = []
    for row in data["score_rows"]:
        score_rows.append(
            "<tr>"
            f"<td class='subject'>{_e(row['subject'])}</td>"
            f"<td>{_e(row['first'])}</td><td>{_e(row['second'])}</td>"
            f"<td class='total'>{_e(row['total'])}</td>"
            f"<td>{_e(row['class_average'])}</td><td>{_e(row['highest'])}</td>"
            f"<td>{_e(row['lowest'])}</td><td>{_e(row['position'])}</td>"
            f"<td class='grade'>{_e(row['grade'])}</td><td>{_e(row['remark'])}</td>"
            "</tr>"
        )
    if not score_rows:
        score_rows.append("<tr><td colspan='10' class='empty'>No subjects have been recorded for this student.</td></tr>")

    domains = []
    for domain, traits in data["ratings"].items():
        items = "".join(
            f"<li><span>{_e(label)}</span><b>{'★' * int(value or 0)}{'☆' * (5-int(value or 0)) if value else '—'}</b></li>"
            for label, value in traits
        )
        domains.append(f"<section class='domain'><h3>{_e(domain)} Domain</h3><ul>{items}</ul></section>")

    grade_keys = "".join(
        f"<span><b>{_e(g['letter'])}</b> {_e(g['minimum'])}–{_e(g['maximum'])} {_e(g['remark'])}</span>"
        for g in data["grade_keys"]
    )
    report_level = "Junior Secondary School" if student["level"] == "Junior" else "Senior Secondary School"
    attendance = ""
    if details.get("days_present") is not None or details.get("days_open") is not None:
        attendance = f"{_e(details.get('days_present'))} / {_e(details.get('days_open'))} days"
    missing = int(data.get("missing_subjects", 0))
    completion = ("No scores entered" if not data["score_rows"] else
                  "Complete" if missing == 0 else f"{missing} recorded subject(s) need a mark")
    class_arm = " ".join(x for x in (student.get("class_name", ""), student.get("arm", "")) if x)
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
@page {{ size: A4 portrait; margin: 7mm; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; color: #1d2c49; font-family: Arial, Helvetica, sans-serif; font-size: 9pt; }}
.sheet {{ width: 100%; min-height: 282mm; position: relative; padding: 0 0 4mm; }}
.printbar {{ text-align: right; padding: 0 0 5px; }}
.printbar button {{ border: 0; border-radius: 18px; background: #c92f7a; color: white; padding: 7px 14px; font-size: 10pt; cursor: pointer; }}
.school-head {{ display: grid; grid-template-columns: 26mm 1fr 26mm; align-items: center; text-align: center; min-height: 25mm; }}
.logo {{ max-width: 23mm; max-height: 23mm; object-fit: contain; margin: auto; }}
.logo-placeholder {{ width: 21mm; height: 21mm; border: 1px solid #175b9b; border-radius: 50%; display:grid; place-items:center; margin:auto; color:#175b9b; font-weight:bold; }}
.school-head h1 {{ margin: 0 0 2px; color:#101d35; font-size: 17pt; }}
.school-head p {{ margin: 1px 0; font-size: 9pt; }}
.school-head h2 {{ margin: 3px 0 0; font-size: 11pt; color:#293e66; }}
.report-title {{ text-align:center; margin: 1.3mm 0 2mm; color:#bd2670; font-size: 13pt; font-weight:700; }}
.meta {{ border: 1px solid #175b9b; border-radius: 2mm; padding: 1.4mm 2mm; display:grid; grid-template-columns: 1fr 1fr 1fr; gap:1.5mm; margin-bottom: 2mm; }}
.meta div {{ display:grid; grid-template-columns: auto 1fr; gap: 1.5mm; align-items:baseline; padding: .3mm 0; }}
.meta strong {{ color:#075697; }} .meta span {{ text-align:right; font-weight:600; }}
.summary {{ display:grid; grid-template-columns: repeat(4,1fr); gap:2mm; margin-bottom:1.5mm; }}
.metric {{ border:1px solid #175b9b; border-radius:2mm; text-align:center; padding:1mm; }}
.metric small {{ display:block; color:#075697; font-weight:bold; text-transform:uppercase; letter-spacing:.4px; }}
.metric b {{ display:block; font-size:11pt; color:#bd2670; margin-top:.5mm; }}
.metric em {{ color:#293e66; font-style:normal; font-size:8pt; }}
.result-label {{ color:#a6296a; font-size:8pt !important; }}
.score-table {{ width:100%; border-collapse:collapse; table-layout:fixed; }}
.score-table th,.score-table td {{ border:1px solid #1763a4; padding:.35mm .55mm; text-align:center; overflow-wrap:anywhere; line-height:1.1; }}
.score-table th {{ padding:.6mm .55mm; }}
.score-table th {{ color:#075697; font-weight:700; background:#f2f7fc; font-size:7.5pt; }}
.score-table td {{ font-size:8.2pt; }} .score-table .subject {{ text-align:left; font-weight:600; }}
.score-table .total {{ background:#f8f6fa; font-weight:700; }} .score-table .grade {{ font-weight:700; }}
.score-table small {{ font-size:7pt; }} .score-table .empty {{ padding:4mm; }}
.score-note {{ margin:1mm 0 0; color:#51607a; font-size:7.5pt; font-style:italic; }}
.cognitive-title {{ margin:2mm 0 1mm; color:#075697; text-align:center; font-size:10pt; font-weight:700; }}
.lower {{ display:grid; grid-template-columns: 1.1fr .9fr; gap:2mm; margin-top:1.5mm; }}
.box {{ border:1px solid #b9cde2; border-radius:2mm; padding:1.2mm 2mm; }}
.box h3 {{ margin:0 0 1.2mm; font-size:9pt; text-align:center; color:#bd2670; border-bottom:1px solid #175b9b; padding-bottom:1mm; }}
.keys {{ display:flex; flex-wrap:wrap; gap:.7mm 2mm; font-size:7.5pt; line-height:1.15; }}
.domain {{ border:1px solid #b9cde2; border-radius:2mm; margin-bottom:1mm; padding:1mm 1.8mm; }}
.domain h3 {{ margin:0 0 1mm; text-align:center; color:#bd2670; font-size:9pt; }}
.domain ul {{ list-style:none; margin:0; padding:0; display:grid; grid-template-columns:1fr 1fr; gap:.5mm 2mm; }}
.domain li {{ display:flex; justify-content:space-between; gap:1mm; font-size:7.5pt; line-height:1.15; }} .domain li b {{ color:#00877e; white-space:nowrap; font-size:7.5pt; }}
.comment {{ border:1px solid #b9cde2; border-radius:2mm; margin-top:1.5mm; padding:1.5mm 2mm; min-height:11mm; }}
.comment h3 {{ color:#075697; margin:0 0 1mm; font-size:9pt; }} .comment p {{ margin:0; white-space:pre-wrap; line-height:1.25; }}
.signatures {{ display:grid; grid-template-columns:1fr 1fr; gap:14mm; margin-top:2.5mm; align-items:end; break-inside:avoid; }}
.signatures > div {{ border-top:1px solid #175b9b; padding-top:1mm; font-weight:600; }}
.date-lines {{ display:grid; gap:.7mm; }}
.signature {{ display:block; height:8mm; max-width:45mm; object-fit:contain; object-position:left bottom; margin-bottom:1mm; }}
.signline {{ height:8mm; }} .foot {{ text-align:center; border-top:1px solid #d4dbe4; padding-top:1mm; margin-top:1.5mm; font-size:7.5pt; color:#51607a; }}
@media screen {{ body {{ background:#e9edf3; padding:10px; }} .sheet {{ max-width:210mm; margin:auto; padding:7mm; background:white; box-shadow:0 2px 12px #0002; }} }}
@media print {{ .printbar {{ display:none; }} body {{ -webkit-print-color-adjust:exact; print-color-adjust:exact; }} .sheet {{ min-height:0; }} }}
</style></head><body><main class="sheet">
<div class="printbar"><button onclick="window.print()">Print / Save as PDF</button></div>
<header class="school-head">{logo_html}<div><h1>{_e(school.get('school_name'))}</h1><p>{_e(school.get('school_address'))}</p><p>{_e(school.get('school_phone'))} · {_e(school.get('school_email'))}</p><h2>{report_level}</h2></div><div></div></header>
<div class="report-title">{_e(details.get('session'))} · {_e(details.get('term'))} · {_e(data['report_type'])}</div>
<section class="meta">
<div><strong>Admission No.</strong><span>{_e(student.get('admission_no'))}</span></div><div><strong>Class / Arm</strong><span>{_e(class_arm)}</span></div><div><strong>Session</strong><span>{_e(details.get('session'))}</span></div>
<div><strong>Full Name</strong><span>{_e(student.get('name'))}</span></div><div><strong>Class Teacher</strong><span>{_e(student.get('class_teacher'))}</span></div><div><strong>Term</strong><span>{_e(details.get('term'))}</span></div>
<div><strong>Sex</strong><span>{_e(student.get('sex'))}</span></div><div><strong>Level</strong><span>{_e(student.get('level'))}</span></div><div><strong>Attendance</strong><span>{attendance or '—'}</span></div>
</section>
<section class="summary">
<div class="metric"><small>Total Score</small><b>{_e(data.get('total_score'))} <em>/ {_e(data.get('maximum_score'))}</em></b></div>
<div class="metric"><small>Student Average</small><b>{_e(data.get('student_average'))}<em>%</em></b></div>
<div class="metric"><small>Class Average</small><b>{_e(data.get('class_average'))}<em>%</em></b></div>
<div class="metric"><small class="result-label">Score Entry</small><b style="font-size:8pt">{_e(completion)}</b></div>
</section>
<div class="cognitive-title">Cognitive Domain · Subject Results</div>
<table class="score-table"><colgroup><col style="width:24%"><col style="width:6%"><col style="width:6%"><col style="width:8%"><col style="width:8%"><col style="width:7%"><col style="width:7%"><col style="width:7%"><col style="width:6%"><col style="width:21%"></colgroup><thead><tr><th>Subject</th><th>{score_headers[0]}</th><th>{score_headers[1]}</th><th>Total<br><small>Adj. /100</small></th><th>Class Avg.</th><th>Highest</th><th>Lowest</th><th>Position</th><th>Grade</th><th>Remark</th></tr></thead><tbody>{''.join(score_rows)}</tbody></table>
<p class="score-note">{_e(raw_mark_label)} marks are raw. Final subject totals include the benchmark adjustment and are rounded to whole marks.</p>
<section class="lower"><div class="box"><h3>Cognitive Grade Keys</h3><div class="keys">{grade_keys}</div>
<div class="comment"><h3>Principal Comment</h3><p>{_e(details.get('principal_comment')) or '—'}</p></div></div>
<div>{''.join(domains) if domains else '<section class="domain"><h3>Affective and Psychomotor Ratings</h3><p>Ratings have not been recorded.</p></section>'}</div></section>
<div class="signatures"><div>{signature_html}{_e(school.get('principal_name'))}<br><small>{_e(school.get('principal_title') or 'Principal')}</small></div><div class="date-lines"><span>Closing Date: {_e(details.get('closing_date') or '—')}</span><span>Resumption Date: {_e(details.get('resumption_date') or '—')}</span><span>Status: {_e(details.get('promotion_status') or 'Pending')}</span></div></div>
<footer class="foot">{_e(school.get('school_name'))} · {_e(school.get('school_phone'))} · {_e(school.get('school_email'))}</footer>
</main></body></html>"""


def render_report_batch(reports: list[dict]) -> str:
    """Render a class set of A4 reports with a single print-to-PDF control."""
    if not reports:
        return "<!doctype html><html><body>No student reports to print.</body></html>"

    rendered = [render_report(reports[0])]
    styles = rendered[0].split("<style>", 1)[1].split("</style>", 1)[0]
    pages = []
    printbar = '<div class="printbar"><button onclick="window.print()">Print / Save as PDF</button></div>'
    for index, report in enumerate(reports):
        page = rendered[0] if index == 0 else render_report(report)
        contents = page.split('<main class="sheet">', 1)[1].split("</main>", 1)[0]
        contents = contents.replace(printbar, "", 1)
        pages.append(f'<main class="sheet">{contents}</main>')

    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>{styles}
@media print {{ main.sheet {{ break-after: page; page-break-after: always; }} main.sheet:last-child {{ break-after: auto; page-break-after: auto; }} }}
</style></head><body>
<div class="printbar"><button onclick="window.print()">Print / Save {len(reports)} reports as PDF</button></div>
{''.join(pages)}
</body></html>"""
