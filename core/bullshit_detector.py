#!/usr/bin/env python3
"""
IdroVeritas - Bullshit Detector
Scarica report di sostenibilità (PDF/HTML), estrae i dati idrici dichiarati
e usa Claude per fare NLP forense: trova i numeri, le percentuali,
le promesse vaghe e le contraddizioni.
"""

import os
import re
import json
import requests
import anthropic
from pathlib import Path

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

# ---------------------------------------------------------------------------
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
REPORTS_DIR = Path(__file__).parent.parent / "data" / "reports"
MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 1000

# ---------------------------------------------------------------------------
# Estrazione testo
# ---------------------------------------------------------------------------

def extract_text_from_pdf(pdf_path: Path) -> str:
    if pdfplumber is None:
        raise ImportError("Installa pdfplumber: pip install pdfplumber")
    text = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                text.append(t)
    return "\n".join(text)


def extract_text_from_url(url: str) -> str:
    resp = requests.get(url, timeout=30, headers={"User-Agent": "IdroVeritas/1.0"})
    resp.raise_for_status()

    content_type = resp.headers.get("Content-Type", "")

    if "pdf" in content_type or url.endswith(".pdf"):
        pdf_path = REPORTS_DIR / "temp_report.pdf"
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(resp.content)
        return extract_text_from_pdf(pdf_path)

    if BeautifulSoup is None:
        raise ImportError("Installa beautifulsoup4: pip install beautifulsoup4")

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


def truncate_text(text: str, max_chars: int = 8000) -> str:
    """Tronca il testo mantenendo le sezioni più rilevanti per l'acqua."""
    water_keywords = ["idric", "acqua", "water", "prelievo", "consumo", "portata",
                      "invaso", "bacino", "falda", "irrigazion", "fognatur"]

    lines = text.split("\n")
    scored = []
    for i, line in enumerate(lines):
        score = sum(1 for kw in water_keywords if kw.lower() in line.lower())
        scored.append((score, i, line))

    # Priorità alle righe con parole chiave idriche
    scored.sort(key=lambda x: -x[0])
    selected = set()
    result_lines = []

    for score, idx, line in scored:
        if len("\n".join(result_lines)) > max_chars:
            break
        # Includi anche le 2 righe di contesto
        for j in range(max(0, idx-2), min(len(lines), idx+3)):
            if j not in selected:
                selected.add(j)
                result_lines.append(lines[j])

    return "\n".join(result_lines)


# ---------------------------------------------------------------------------
# Analisi Claude
# ---------------------------------------------------------------------------

def analyze_with_claude(company_name: str, report_text: str) -> dict:
    """
    Usa Claude per fare NLP forense sul report.
    Estrae dati idrici dichiarati, linguaggio vago, contraddizioni.
    """
    if not ANTHROPIC_API_KEY:
        raise ValueError("ANTHROPIC_API_KEY non impostata.")

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    prompt = f"""Sei un analista forense specializzato in greenwashing idrico.
Analizza questo estratto del report di sostenibilità di {company_name}.

OBIETTIVO: Estrai SOLO dati quantitativi idrici e segnala linguaggio vago o manipolativo.

Rispondi ESCLUSIVAMENTE in JSON con questa struttura:
{{
  "company": "{company_name}",
  "claimed_reduction_pct": <numero o null>,
  "claimed_consumption_m3": <numero o null>,
  "baseline_year": <anno o null>,
  "target_year": <anno o null>,
  "vague_claims": ["lista di frasi vaghe trovate"],
  "specific_claims": ["lista di affermazioni con numeri precisi"],
  "red_flags": ["contraddizioni o segnali di manipolazione"],
  "confidence": <0-100, quanto sei sicuro dei dati estratti>,
  "raw_excerpt": "<frase chiave più importante trovata>"
}}

Se un campo non è trovato nel testo, metti null.
Non aggiungere testo fuori dal JSON.

TESTO DEL REPORT:
---
{report_text}
---"""

    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}]
    )

    raw = response.content[0].text.strip()

    # Pulizia robusta del JSON
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"```$", "", raw).strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {
            "company": company_name,
            "claimed_reduction_pct": None,
            "error": "Claude non ha restituito JSON valido",
            "raw_response": raw,
            "confidence": 0,
        }


# ---------------------------------------------------------------------------
# Pipeline completa
# ---------------------------------------------------------------------------

def analyze_target(target: dict) -> dict:
    """
    Dato un target dalla watchlist con un report_url,
    scarica il report, estrae il testo e analizza con Claude.
    """
    company   = target["name"]
    report_url = target.get("report_url")

    if not report_url:
        return {"company": company, "error": "Nessun report_url nella watchlist"}

    print(f"📄 Download report: {company}")
    try:
        text = extract_text_from_url(report_url)
    except Exception as e:
        return {"company": company, "error": f"Download fallito: {e}"}

    print(f"🔍 Analisi NLP forense ({len(text)} caratteri)...")
    text_truncated = truncate_text(text)

    result = analyze_with_claude(company, text_truncated)

    # Salva il risultato
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORTS_DIR / f"{company.replace(' ', '_').lower()}_report.json"
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  → Salvato in {out_path}")

    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Uso: python bullshit_detector.py 'Nome Azienda' 'https://url-report.pdf'")
        sys.exit(1)

    target = {"name": sys.argv[1], "report_url": sys.argv[2]}
    result = analyze_target(target)

    print("\n── Risultato ──────────────────────────────────")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("────────────────────────────────────────────────")
