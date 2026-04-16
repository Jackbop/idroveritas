#!/usr/bin/env python3
"""
IdroVeritas - Scoring Engine
Confronta i dati satellitari reali con quelli dichiarati dalle aziende.
Produce il Water Bullshit Score (0-100) e genera bozze di tweet.
"""

import json
import math
from pathlib import Path
from datetime import datetime

OUTPUTS_DIR = Path(__file__).parent.parent / "outputs"
TWEETS_DIR  = OUTPUTS_DIR / "tweets"
REPORTS_DIR = OUTPUTS_DIR / "reports"


# ---------------------------------------------------------------------------
# Logica di scoring
# ---------------------------------------------------------------------------

def calculate_bs_score(
    satellite_delta_pct: float,        # variazione % misurata dai satelliti (negativo = calo)
    declared_reduction_pct: float | None,  # riduzione % dichiarata dall'azienda
    confidence: int = 80,              # confidenza dell'estrazione NLP (0-100)
    red_flags_count: int = 0,          # numero di red flag trovati da Claude
) -> dict:
    """
    Calcola il Water Bullshit Score.

    Logica:
    - Se l'azienda dichiara -15% ma i satelliti mostrano -2%: alta ipocrisia.
    - Se l'azienda non dichiara nulla: score medio di default.
    - Red flags e bassa confidenza aumentano l'incertezza.

    Score 0   = perfettamente onesta
    Score 100 = massima ipocrisia
    """

    if declared_reduction_pct is None:
        # Nessun dato dichiarato: score neutro + penalità opacità
        base_score = 40
        explanation = "Nessun dato idrico dichiarato nel report (opacità)."
    else:
        # Discrepanza tra dichiarato e reale
        # declared_reduction_pct: positivo = miglioramento dichiarato
        # satellite_delta_pct: negativo = calo reale (peggioramento)

        declared_improvement = declared_reduction_pct          # es. 15 = "ridotto del 15%"
        real_change           = satellite_delta_pct            # es. -2 = calo del 2% reale

        # Se dichiarano miglioramento ma la realtà è peggioramento:
        discrepancy = declared_improvement - (-real_change)     # più alto = più bugiardi

        if discrepancy <= 0:
            base_score = max(0, 10 - abs(discrepancy) * 0.5)
            explanation = "I dati satellitari sono coerenti con il dichiarato."
        elif discrepancy < 5:
            base_score = 20
            explanation = f"Lieve discrepanza: dichiarano {declared_improvement:.1f}%, reale {-real_change:.1f}%."
        elif discrepancy < 15:
            base_score = 50
            explanation = f"Discrepanza significativa: dichiarano {declared_improvement:.1f}%, reale {-real_change:.1f}%."
        elif discrepancy < 30:
            base_score = 75
            explanation = f"Forte discrepanza: dichiarano {declared_improvement:.1f}%, reale {-real_change:.1f}%."
        else:
            base_score = 92
            explanation = f"DISCREPANZA ESTREMA: dichiarano {declared_improvement:.1f}%, reale {-real_change:.1f}%."

    # Penalità per red flags
    red_flag_penalty = min(red_flags_count * 5, 20)

    # Aggiustamento per confidenza NLP (bassa confidenza → score più moderato)
    confidence_factor = confidence / 100.0
    adjusted_score = base_score * confidence_factor + (base_score * (1 - confidence_factor) * 0.5)
    final_score = min(100, int(adjusted_score + red_flag_penalty))

    # Etichetta
    if final_score < 20:
        label = "✅ ONESTA"
    elif final_score < 40:
        label = "🟡 SOSPETTA"
    elif final_score < 60:
        label = "🟠 DISCUTIBILE"
    elif final_score < 80:
        label = "🔴 IPOCRITA"
    else:
        label = "💀 MASSIMA IPOCRISIA"

    return {
        "bs_score":          final_score,
        "label":             label,
        "explanation":       explanation,
        "satellite_delta":   satellite_delta_pct,
        "declared_reduction": declared_reduction_pct,
        "red_flags_penalty": red_flag_penalty,
        "confidence":        confidence,
    }


# ---------------------------------------------------------------------------
# Generatore tweet
# ---------------------------------------------------------------------------

def generate_tweet(company: str, scoring: dict, nlp_result: dict) -> str:
    score     = scoring["bs_score"]
    label     = scoring["label"]
    declared  = scoring["declared_reduction"]
    satellite = scoring["satellite_delta"]
    excerpt   = nlp_result.get("raw_excerpt", "")

    if score >= 80:
        opening = f"⚠️ {company} ha un Water BS Score di {score}/100."
    elif score >= 60:
        opening = f"🔴 {company} — Water BS Score: {score}/100."
    elif score >= 40:
        opening = f"🟠 {company} — Water BS Score: {score}/100."
    else:
        opening = f"✅ {company} — Water BS Score: {score}/100."

    lines = [opening]

    if declared is not None and satellite is not None:
        lines.append(f"Dichiarano: -{declared:.1f}% di prelievi idrici.")
        lines.append(f"I satelliti misurano: {satellite:+.1f}% di variazione reale.")

    if excerpt:
        lines.append(f'Loro dicono: "{excerpt[:80]}..."')

    lines.append("I satelliti non mentono. #IdroVeritas #Greenwashing #OpenData")

    tweet = "\n".join(lines)

    # Twitter ha limite 280 caratteri
    if len(tweet) > 280:
        tweet = tweet[:277] + "..."

    return tweet


# ---------------------------------------------------------------------------
# Pipeline completa: prende i risultati degli altri moduli e produce output
# ---------------------------------------------------------------------------

def run_full_analysis(
    target: dict,
    satellite_coverage_before: float,
    satellite_coverage_after: float,
    nlp_result: dict,
) -> dict:
    """
    Mette insieme tutti i pezzi:
    - Calcola la variazione reale dai satelliti
    - Legge i dati dichiarati dall'NLP
    - Produce BS Score + tweet + report JSON
    """
    company = target["name"]

    # Variazione percentuale reale
    if satellite_coverage_before > 0:
        satellite_delta = ((satellite_coverage_after - satellite_coverage_before)
                           / satellite_coverage_before * 100.0)
    else:
        satellite_delta = 0.0

    declared_reduction = nlp_result.get("claimed_reduction_pct")
    confidence         = nlp_result.get("confidence", 50)
    red_flags_count    = len(nlp_result.get("red_flags", []))

    scoring = calculate_bs_score(
        satellite_delta_pct=satellite_delta,
        declared_reduction_pct=declared_reduction,
        confidence=confidence,
        red_flags_count=red_flags_count,
    )

    tweet = generate_tweet(company, scoring, nlp_result)

    full_report = {
        "company":      company,
        "analyzed_at":  datetime.now().isoformat(timespec="seconds"),
        "satellite": {
            "coverage_before_pct": round(satellite_coverage_before, 4),
            "coverage_after_pct":  round(satellite_coverage_after, 4),
            "delta_pct":           round(satellite_delta, 2),
        },
        "declared":  nlp_result,
        "scoring":   scoring,
        "tweet":     tweet,
    }

    # Salva report JSON
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    slug = company.replace(" ", "_").lower()
    report_path = REPORTS_DIR / f"{slug}_{datetime.now().strftime('%Y%m%d')}.json"
    report_path.write_text(
        json.dumps(full_report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Salva bozza tweet
    TWEETS_DIR.mkdir(parents=True, exist_ok=True)
    tweet_path = TWEETS_DIR / f"{slug}_{datetime.now().strftime('%Y%m%d')}.txt"
    tweet_path.write_text(tweet, encoding="utf-8")

    print(f"\n── Water BS Score: {company} ──────────────────")
    print(f"  Score:    {scoring['bs_score']}/100  {scoring['label']}")
    print(f"  Satellite delta: {satellite_delta:+.2f}%")
    print(f"  Dichiarato:      {declared_reduction}%")
    print(f"  Spiegazione:     {scoring['explanation']}")
    print(f"\n── Tweet bozza ─────────────────────────────────")
    print(tweet)
    print(f"────────────────────────────────────────────────")
    print(f"\n  Report salvato: {report_path}")
    print(f"  Tweet salvato:  {tweet_path}")

    return full_report


# ---------------------------------------------------------------------------
# CLI di test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # Simulazione dati per test senza satelliti reali
    test_target = {"name": "AcquaSpA Test"}

    fake_nlp = {
        "company":               "AcquaSpA Test",
        "claimed_reduction_pct": 20.0,
        "confidence":            85,
        "red_flags":             ["obiettivi non verificabili", "baseline non specificata"],
        "raw_excerpt":           "Abbiamo ridotto il consumo idrico del 20% rispetto al 2019.",
    }

    result = run_full_analysis(
        target=test_target,
        satellite_coverage_before=18.5,
        satellite_coverage_after=16.8,
        nlp_result=fake_nlp,
    )
