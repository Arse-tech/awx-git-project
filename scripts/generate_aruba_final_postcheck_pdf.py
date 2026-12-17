#!/usr/bin/env python3
"""Aruba AOS-S postcheck final PDF V10.3. Usage: --input JSON --output PDF.
Requires reportlab. No device commands are executed.
"""
import argparse
import json
import os
import tempfile
import re
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, Flowable
from reportlab.pdfbase.pdfmetrics import stringWidth

REQUIRED = ['show version','show system','show flash','show interfaces brief','show vlan','show running-config']
OPTIONAL = ['show interfaces status','show system power-supply','show system fans','show cpu','show vsf topology','show time','show spanning-tree','show uptime','show loop-protect','show boot-history']
NAVY = colors.HexColor('#19344c')
PALE = colors.HexColor('#edf2f6')

class CLILine(Flowable):
    def __init__(self, line, font_size=7.5, leading=10.5):
        super().__init__()
        self.line = line
        self.font_size = font_size
        self.leading = leading
        self.height = leading
    def wrap(self, availWidth, availHeight):
        self.width = availWidth
        return (availWidth, self.height)
    def draw(self):
        self.canv.setFont('Courier', self.font_size)
        self.canv.setFillColor(colors.HexColor('#253442'))
        self.canv.drawString(0, 1, self.line)

def remove_echo(raw, command):
    """Remove only the echoed command prefix on a line, preserving the rest of that line."""
    text = str(raw or '').replace('\r\n','\n').replace('\r','\n').replace('\x08','')
    lines = text.split('\n')
    # AOS-S may echo the command before the actual first output line.
    # Strip once only, at the beginning of the output (ignoring empty lines).
    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        match = re.match(r'^\s*(?:[^\s#>]+[>#]\s*)?' + re.escape(command) + r'(?=\s|$)', line, re.I)
        if match:
            lines[idx] = line[match.end():].lstrip()
        break
    return '\n'.join(lines)

def wrapped_lines(text, max_width, font_size):
    """Soft-wrap long CLI lines without deleting characters or splitting columns unnecessarily."""
    max_chars = max(20, int(max_width / stringWidth('M','Courier',font_size)))
    for line in text.split('\n'):
        line = line.expandtabs(4)
        if not line:
            yield ' '
        else:
            while len(line) > max_chars:
                yield line[:max_chars]
                line = '    ' + line[max_chars:]
            yield line

def page_footer(canvas, doc):
    canvas.saveState()
    w, _ = landscape(A4)
    canvas.setStrokeColor(colors.HexColor('#cbd5df'))
    canvas.line(16*mm, 12*mm, w-16*mm, 12*mm)
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(NAVY)
    canvas.drawString(16*mm, 8*mm, 'ORANGE LAB RUN - IEC | AWX | Postcheck final Aruba V10.3 | Confidentiel')
    canvas.drawRightString(w-16*mm, 8*mm, f'Page {doc.page}')
    canvas.restoreState()

def validate(d):
    if d.get("stage")!="jt10_final_postcheck" or d.get("firmware_status")!="passed" or d.get("status") not in ("passed","collection_incomplete"):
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

def generate(source, destination):
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    validate(data)
    if data.get("required_commands") != REQUIRED or data.get("optional_commands") != OPTIONAL:
        raise ValueError("Le périmètre de collecte ne correspond pas au précheck JT01.")
    commands = REQUIRED + OPTIONAL
    captures = data.get("cli", {})
    if set(captures) != set(commands):
        raise ValueError("La liste des captures est incomplète ou incohérente.")
    invalid = []
    error_pattern = re.compile(r"Invalid input|Invalid command|Unknown command|Incomplete command|Ambiguous command|Permission denied|Access denied|Not authorized|Unrecognized command", re.I)
    for cmd in commands:
        entry = captures[cmd]
        if not isinstance(entry.get("stdout"), str) or type(entry.get("valid")) is not bool:
            raise ValueError(f"Capture invalide : {cmd}")
        if entry["valid"] and (not entry["stdout"].strip() or (cmd not in ("show version", "show flash") and error_pattern.search(entry["stdout"]))):
            raise ValueError(f"Capture déclarée valide à tort : {cmd}")
        if not entry["valid"]:
            invalid.append(cmd)
    req_bad = [cmd for cmd in REQUIRED if cmd in invalid]
    opt_bad = [cmd for cmd in OPTIONAL if cmd in invalid]
    if set(data.get("required_invalid", [])) != set(req_bad) or set(data.get("optional_invalid", [])) != set(opt_bad):
        raise ValueError("Statuts CLI incohérents.")
    if data["status"] != ("collection_incomplete" if req_bad else "passed"):
        raise ValueError("Statut JT10 incohérent avec les résultats essentiels.")
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="MainTitleX", fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=NAVY, spaceAfter=6))
    styles.add(ParagraphStyle(name="SectionX", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=NAVY, spaceBefore=13, spaceAfter=7))
    styles.add(ParagraphStyle(name="SmallX", fontName="Helvetica", fontSize=9, leading=13, textColor=NAVY, spaceAfter=5))
    styles.add(ParagraphStyle(name="CliTitleX", fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=NAVY, spaceBefore=10, spaceAfter=5))
    styles.add(ParagraphStyle(name="HeadX", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=colors.white))
    styles.add(ParagraphStyle(name="StatusX", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=colors.HexColor("#196243")))
    def p(value, style="SmallX"):
        return Paragraph(escape(str(value)), styles[style])
    usable = landscape(A4)[0] - 32*mm - 12 # Frame's inner paddings.
    def table(rows, proportions, header=False):
        t = Table([[p(value,"HeadX" if header and i == 0 else "SmallX") for value in row] for i,row in enumerate(rows)],
                  colWidths=[usable*x for x in proportions], hAlign="LEFT", repeatRows=1 if header else 0)
        rules = [("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),8),
                 ("RIGHTPADDING",(0,0),(-1,-1),8),("TOPPADDING",(0,0),(-1,-1),4),
                 ("BOTTOMPADDING",(0,0),(-1,-1),4),("LINEBELOW",(0,0),(-1,-1),.35,colors.HexColor("#dce4ec"))]
        if header:
            rules += [("BACKGROUND",(0,0),(-1,0),NAVY),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,PALE])]
        else:
            rules += [("ROWBACKGROUNDS",(0,0),(-1,-1),[PALE,colors.white])]
        t.setStyle(TableStyle(rules))
        return t
    size = lambda n: f"{int(n):,}".replace(","," ")+" octets"
    mode = "Reprise autonome" if data.get("recovered_in_standalone_job") else "Workflow normal"
    story = [
        p("ORANGE LAB RUN / IEC | AUTOMATISATION AWX"),
        p("Postcheck firmware final", "MainTitleX"),
        p(f"{data['hostname']}  |  {data.get('ip','')}  |  Rapport technique V10.3"),
        p("FIRMWARE FINAL VALIDÉ - "+data["running"], "StatusX"),
        p("Synthèse et traçabilité", "SectionX"),
        table([["Workflow de référence",data["workflow_id"],"Job AWX",data["verification_job_id"]],
               ["Exécution",mode,"Collecte essentielle",f"{len(REQUIRED)-len(req_bad)}/{len(REQUIRED)} commandes validées"],
               ["Firmware Primary",data["primary"],"Firmware Secondary",data["secondary"]],
               ["Taille Primary",size(data["primary_size"]),"Taille Secondary",size(data["secondary_size"])],
               ["Version active",data["running"],"Image active / par défaut","Primary / Primary"]],[.21,.29,.21,.29]),
        p("Bilan de collecte", "SectionX"),
        p(f"Essentielles : {len(REQUIRED)-len(req_bad)}/{len(REQUIRED)} ; complémentaires : {len(OPTIONAL)-len(opt_bad)}/{len(OPTIONAL)}. "
          + ("ATTENTION : collecte essentielle incomplète." if req_bad else "Collecte essentielle terminée.")
          + (" Les commandes complémentaires non validées sont signalées dans la matrice." if opt_bad else "")),
        p("Contrôles en lecture seule : aucune écriture flash ni commande de redémarrage par JT10. Le boot Primary et les deux versions sont observés par SSH ; le nombre de redémarrages et l'empreinte binaire des images ne sont pas prouvés indépendamment."),
        p("Les sorties CLI permettent une comparaison avec le précheck correspondant. La collecte ne valide pas à elle seule la conformité des interfaces, VLAN, VSF, STP, CPU ou de la configuration."),
        p("Confidentiel : les annexes contiennent la configuration et des informations réseau. Accès réservé aux personnes habilitées."),
    ]
    if data.get("recovered_in_standalone_job"):
        story.append(p("Cette reprise documente l'état actuel du switch. Elle ne constitue pas un succès intégral du workflow historique."))
    story += [PageBreak(), p("Matrice de collecte", "MainTitleX")]
    rows = [["Commande","Catégorie","Résultat"]]
    for cmd in commands:
        rows.append([cmd,"Essentielle" if cmd in REQUIRED else "Complémentaire",
                     "NON VALIDÉE" if cmd in invalid else "COLLECTÉE"])
    story += [table(rows,[.55,.23,.22],True),
              p("COLLECTÉE : sortie non vide, sans erreur CLI détectée. NON VALIDÉE : commande en échec, refusée ou sortie vide/invalide."),
              PageBreak(), p("Transcription CLI détaillée","MainTitleX"),
              p("Sorties collectées en direct sur le switch lors de ce job. Les échos de commande et caractères de contrôle sont normalisés pour la lisibilité ; les sorties originales restent dans le JSON NFS.")]
    for cmd in commands:
        raw = captures[cmd]["stdout"]
        clean = remove_echo(raw, cmd)
        clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", clean)
        clean = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", clean).strip("\n")
        if not clean.strip():
            clean = "[SORTIE VIDE OU NON COLLECTÉE]"
        title = p(f"{cmd} | {'NON VALIDÉE' if cmd in invalid else 'COLLECTÉE'}", "CliTitleX")
        lines = [CLILine(line) for line in wrapped_lines(clean,usable,7.5)]
        story.append(KeepTogether([title] + lines[:2]))
        story.extend(lines[2:])
        story.append(Spacer(1,6))
    out = Path(destination)
    fd,tmp = tempfile.mkstemp(prefix=".jt10-",suffix=".pdf",dir=out.parent)
    os.close(fd)
    try:
        doc = SimpleDocTemplate(tmp, pagesize=landscape(A4),leftMargin=16*mm,rightMargin=16*mm,
                                topMargin=15*mm,bottomMargin=18*mm,
                                title=f"Postcheck final Aruba - {data['hostname']}", author="AWX - IEC")
        doc.build(story,onFirstPage=page_footer,onLaterPages=page_footer)
        os.chmod(tmp,0o600)
        os.replace(tmp,out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",required=True)
    parser.add_argument("--output",required=True)
    args = parser.parse_args()
    generate(args.input,args.output)
