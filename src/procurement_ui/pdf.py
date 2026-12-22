"""Generate a saved-assessment report. No model or language calls."""
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from pathlib import Path
import reportlab

def assessment_pdf(row,order,supplier):
    # ReportLab ships the redistributable Bitstream Vera typeface.
    fontdir=Path(reportlab.__file__).parent/"fonts"
    for name,file in [("PRPRegular","Vera.ttf"),("PRPBold","VeraBd.ttf")]:
        if name not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(name,str(fontdir/file)))
    stream=BytesIO()
    doc=SimpleDocTemplate(stream,pagesize=A4,rightMargin=44,leftMargin=44,topMargin=72,bottomMargin=55,title="PRP | Conditional receipt assessment",author="PRP Intelligence")
    navy=colors.HexColor("#142C37");teal=colors.HexColor("#087D70");muted=colors.HexColor("#526575")
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name="BodyPRP",fontName="PRPRegular",fontSize=9.5,leading=14,textColor=navy,spaceAfter=7,wordWrap="CJK"))
    styles.add(ParagraphStyle(name="HeadingPRP",fontName="PRPBold",fontSize=13,leading=17,textColor=teal,spaceBefore=12,spaceAfter=7,keepWithNext=True))
    styles.add(ParagraphStyle(name="TitlePRP",fontName="PRPBold",fontSize=25,leading=30,textColor=navy,spaceAfter=12))
    story=[]
    def para(value,style="BodyPRP"): return Paragraph(escape(str(value)).replace("\n","<br/>"),styles[style])
    def add(value,style="BodyPRP"): story.append(para(value,style))
    def section(name): add(name,"HeadingPRP")
    def val(v): return "Unavailable" if v is None else str(v)
    r=row.result
    add("Conditional receipt assessment","TitlePRP")
    add("Research pilot • Not an approved procurement risk decision or SLA forecast")
    add(f"Order: {order.reference} | Supplier: {supplier.name}")
    add(f"Decision date: {order.decision_date} | Assessment: {row.id}")
    add(f"Created: {row.created_at.isoformat()} | Model: {row.model_version_id}")
    section("Model result")
    probability=r.get("conditional_after30_probability");duration=r.get("conditional_receipt_duration")
    add("Status: "+r["status"].replace("_"," "))
    add("Conditional probability of first recorded receipt after 30 days: "+(f"{probability:.2%}" if probability is not None else "Not estimated"))
    add("Conditional receipt duration: "+(f"{duration['days']:.1f} days — {duration['method']}" if duration else "Not estimated"))
    add(r["conditional_definition"])
    section("Evidence support")
    for issue in r["support"].get("issues",[]): add(issue)
    add(r["support"].get("interpretation",""))
    add(f"Exact training context rows: {r['support'].get('training_context_rows','Unavailable')}")
    explain=r.get("probability_explanation")
    if explain:
        section("Probability decomposition")
        add(f"Training reference: {explain['reference_probability']:.2%}")
        for key,v in explain["contributions"].items(): add(f"{key.replace('_',' ').title()}: {100*v:+.2f} percentage points")
        add("Associations relative to fixed training reference, not causal effects.")
    section("Recommended human review actions")
    for x in r["recommendations"]:
        add(f"{x['rule_id']} — {x['action']}");add(x["rationale"])
    section("Reviewed input snapshot")
    add(f"History cutoff: {row.input_snapshot.get('history_cutoff_date','Unavailable')} | User source attestation: {row.input_snapshot.get('source_attested','Unavailable')}")
    for key,v in r["input"].items(): add(f"{key.replace('_',' ').title()}: {val(v)}")
    section("Unvalidated dimensions")
    for key,v in r["unavailable"].items(): add(f"{key.replace('_',' ').title()}: {v}")
    section("Limitations")
    for x in r["limitations"]: add(x)
    def frame(canvas,doc):
        w,h=A4;canvas.setFillColor(navy);canvas.rect(0,h-48,w,48,fill=1,stroke=0)
        canvas.setFont("PRPBold",12);canvas.setFillColor(colors.white);canvas.drawString(44,h-29,"PRP INTELLIGENCE")
        canvas.setFont("PRPRegular",8);canvas.drawRightString(w-44,h-29,"CONFIDENTIAL • RESEARCH PILOT")
        canvas.setStrokeColor(colors.HexColor("#D6E2E5"));canvas.line(44,39,w-44,39)
        canvas.setFillColor(muted);canvas.setFont("PRPRegular",8);canvas.drawString(44,26,"Saved assessment | Conditional ERP receipt only")
        canvas.drawRightString(w-44,26,f"Page {doc.page}")
    doc.build(story,onFirstPage=frame,onLaterPages=frame)
    return stream.getvalue()
