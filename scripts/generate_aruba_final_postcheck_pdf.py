#!/usr/bin/env python3
"""Read JT10 final JSON and write a one-page PDF. No network or switch actions."""
import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY=colors.HexColor("#17324D")
ORANGE=colors.HexColor("#E87524")
GREEN=colors.HexColor("#196243")
PALE=colors.HexColor("#EDF6F0")
GREY=colors.HexColor("#536474")
LINE=colors.HexColor("#DEE5EB")
BG=colors.HexColor("#F3F6F9")

def validate(d):
    if d.get("stage")!="jt10_final_postcheck" or d.get("status")!="passed":
        raise ValueError("Le rapport JT10 ne contient pas une validation finale réussie.")
    for key in ("hostname","workflow_id","verification_job_id","primary","secondary","running",
                "active_image","default_image","primary_size","secondary_size"):
        if key not in d or d[key] in ("",None):
            raise ValueError(f"Champ JT10 manquant : {key}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",str(d["hostname"])):
        raise ValueError("Nom d'équipement non conforme")
    if not re.fullmatch(r"\d+",str(d["workflow_id"])) or not re.fullmatch(r"\d+",str(d["verification_job_id"])):
        raise ValueError("Identifiant AWX non conforme")
    if d.get("selected_hosts") != [d["hostname"]]:
        raise ValueError("Périmètre du rapport non conforme")
    if not (d["primary"]==d["secondary"]==d["running"] and d["active_image"]==d["default_image"]=="Primary"):
        raise ValueError("État final non conforme")
    if int(d["primary_size"])<=0 or int(d["primary_size"])!=int(d["secondary_size"]):
        raise ValueError("Taille des images incohérente")
    if d.get("transition_to_primary_observed") is not True or d.get("device_modified_by_jt10") is not False:
        raise ValueError("Contrat de validation JT10 non conforme")

def generate(src,dst,source_note=None):
    raw=Path(src).read_text(encoding="utf-8")
    d=json.loads(raw); validate(d)
    source_note=source_note or "Source : rapport JSON final archivé par JT10 sur le stockage NFS."
    mode="Reprise autonome en lecture seule" if d.get("recovered_in_standalone_job") is True else "Exécution au sein du workflow"
    styles={
      "eyebrow":ParagraphStyle("eyebrow",fontName="Helvetica-Bold",fontSize=9,leading=12,textColor=GREY,spaceAfter=5),
      "title":ParagraphStyle("title",fontName="Helvetica-Bold",fontSize=22,leading=26,textColor=NAVY,spaceAfter=5),
      "subtitle":ParagraphStyle("subtitle",fontName="Helvetica",fontSize=11,leading=15,textColor=GREY,spaceAfter=13),
      "section":ParagraphStyle("section",fontName="Helvetica-Bold",fontSize=12,leading=16,textColor=NAVY,spaceBefore=13,spaceAfter=7),
      "body":ParagraphStyle("body",fontName="Helvetica",fontSize=10,leading=14,textColor=NAVY,spaceAfter=5),
      "small":ParagraphStyle("small",fontName="Helvetica",fontSize=8.5,leading=12,textColor=GREY,spaceAfter=4),
      "cell":ParagraphStyle("cell",fontName="Helvetica",fontSize=9.5,leading=13,textColor=NAVY),
      "head":ParagraphStyle("head",fontName="Helvetica-Bold",fontSize=9,leading=12,textColor=colors.white),
      "status":ParagraphStyle("status",fontName="Helvetica-Bold",fontSize=12,leading=16,textColor=GREEN),
    }
    def p(value,style="body"): return Paragraph(escape(str(value)),styles[style])
    story=[p("ORANGE LAB RUN / IEC  |  AUTOMATISATION AWX","eyebrow"),
           p("Postcheck firmware final","title"),p(d["hostname"],"subtitle")]
    banner=Table([[p("ÉTAT FINAL VALIDÉ","status"),p(d["running"],"status")]],colWidths=[115*mm,59*mm])
    banner.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),PALE),("BOX",(0,0),(-1,-1),.6,colors.HexColor("#BBD8C7")),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("LEFTPADDING",(0,0),(-1,-1),10),("TOPPADDING",(0,0),(-1,-1),10),("BOTTOMPADDING",(0,0),(-1,-1),10)]))
    story.append(banner)
    def table(rows,widths,header=False):
        cells=[[p(c,"head" if header and i==0 else "cell") for c in r] for i,r in enumerate(rows)]
        t=Table(cells,colWidths=[w*mm for w in widths],hAlign="LEFT",repeatRows=1 if header else 0)
        rules=[("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),8),
               ("RIGHTPADDING",(0,0),(-1,-1),8),("TOPPADDING",(0,0),(-1,-1),6),
               ("BOTTOMPADDING",(0,0),(-1,-1),6),("LINEBELOW",(0,0),(-1,-1),.4,LINE)]
        if header:rules += [("BACKGROUND",(0,0),(-1,0),NAVY),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,BG])]
        else:rules += [("BACKGROUND",(0,0),(0,-1),BG)]
        t.setStyle(TableStyle(rules)); story.append(t)
    story.append(p("Traçabilité de l'exécution","section"))
    table([["Workflow de référence",d["workflow_id"]],["Job de vérification",d["verification_job_id"]],["Mode",mode]],[54,120])
    story.append(p("Contrôles techniques","section"))
    size=lambda n:f"{int(n):,}".replace(","," ")+" octets"
    table([["Paramètre","Valeur observée","Résultat"],
           ["Firmware Primary",d["primary"],"Conforme"],
           ["Firmware Secondary",d["secondary"],"Conforme"],
           ["Taille Primary",size(d["primary_size"]),"Conforme"],
           ["Taille Secondary",size(d["secondary_size"]),"Conforme"],
           ["Version active",d["running"],"Conforme"],
           ["Image active",d["active_image"],"Conforme"],
           ["Image de boot par défaut",d["default_image"],"Conforme"],
           ["Accès SSH / show version / show flash","Opérationnel","Validé"]],[67,74,33],True)
    story.append(p("Conclusion et limites","section"))
    story.append(p("Les deux images contiennent la version cible et le switch fonctionne sur Primary. Le postcheck a été réalisé en lecture seule ; aucune écriture flash ni commande de redémarrage n'a été exécutée par JT10."))
    story.append(p("L'état final est confirmé par SSH. Le nombre de redémarrages et l'empreinte binaire des images en flash n'ont pas été vérifiés indépendamment. Ce rapport ne constitue pas un contrôle exhaustif de santé du réseau.","small"))
    if d.get("recovered_in_standalone_job") is True:
        story.append(p("Le postcheck final a été terminé en reprise autonome. Le statut global du workflow d'origine n'est pas assimilé à un succès intégral.","small"))
    story.append(Spacer(1,5))
    story.append(p(source_note,"small"))
    dst=Path(dst)
    # Same-directory temporary file, private permissions and atomic publication.
    fd,tmp=tempfile.mkstemp(prefix=".jt10-",suffix=".pdf",dir=dst.parent)
    os.close(fd)
    try:
        doc=SimpleDocTemplate(tmp,pagesize=A4,leftMargin=18*mm,rightMargin=18*mm,topMargin=17*mm,bottomMargin=20*mm,
              title=f"Postcheck final Aruba - {d['hostname']}",author="AWX - IEC")
        def decorate(canvas,doc):
            canvas.saveState()
            canvas.setFillColor(ORANGE); canvas.rect(18*mm,285*mm,24*mm,2*mm,fill=1,stroke=0)
            canvas.setStrokeColor(LINE);canvas.line(18*mm,15*mm,192*mm,15*mm)
            canvas.setFont("Helvetica",8);canvas.setFillColor(GREY)
            canvas.drawString(18*mm,10*mm,"IEC  |  Rapport de validation firmware")
            canvas.drawRightString(192*mm,10*mm,f"Page {doc.page}")
            canvas.restoreState()
        doc.build(story,onFirstPage=decorate,onLaterPages=decorate)
        os.chmod(tmp,0o600);os.replace(tmp,dst)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",required=True)
    parser.add_argument("--output",required=True)
    parser.add_argument("--source-note",default=None)
    a=parser.parse_args()
    generate(a.input,a.output,a.source_note)
