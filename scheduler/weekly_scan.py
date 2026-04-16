#!/usr/bin/env python3
"""
IdroVeritas - Weekly Scanner
Orchestratore principale. Legge watchlist.json, gira su ogni target,
scarica immagini satellitari, analizza i report e produce i BS Score.
Pensato per girare ogni domenica (cron o Task Scheduler).
"""

import json
import sys
from pathlib import Path
from datetime import datetime

# Aggiungi il path del progetto
sys.path.insert(0, str(Path(__file__).parent.parent / "core"))

from satellite_eye    import fetch_images_for_target
from water_math       import load_band, calculate_ndwi, water_coverage_percentage
from bullshit_detector import analyze_target
from scoring_engine   import run_full_analysis

WATCHLIST_PATH = Path(__file__).parent.parent / "targets" / "watchlist.json"
DATA_DIR       = Path(__file__).parent.parent / "data"
LOG_PATH       = DATA_DIR / "scan_log.txt"


# ---------------------------------------------------------------------------
# Logger
# ---------------------------------------------------------------------------
def log(msg: str):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------------------
# Analisi satellitare per target
# ---------------------------------------------------------------------------
def get_satellite_coverage(image_paths: list) -> tuple[float | None, float | None]:
    """
    Prende le ultime due immagini scaricate e restituisce
    (coverage_before, coverage_after) in percentuale.
    """
    if len(image_paths) < 2:
        if len(image_paths) == 1:
            # Una sola immagine: nessun confronto temporale possibile
            try:
                green, _ = load_band(image_paths[0], "B03")
                nir,   _ = load_band(image_paths[0], "B08")
                ndwi     = calculate_ndwi(green, nir)
                cov      = water_coverage_percentage(ndwi)
                return cov, cov   # before == after, delta = 0
            except Exception as e:
                log(f"  ⚠️ Errore lettura banda: {e}")
                return None, None
        return None, None

    coverages = []
    for path in image_paths[:2]:
        try:
            green, _ = load_band(path, "B03")
            nir,   _ = load_band(path, "B08")
            ndwi     = calculate_ndwi(green, nir)
            cov      = water_coverage_percentage(ndwi)
            coverages.append(cov)
            log(f"  → Copertura acqua ({path.name[:30]}...): {cov:.2f}%")
        except Exception as e:
            log(f"  ⚠️ Errore calcolo NDWI per {path.name}: {e}")
            coverages.append(None)

    # image_paths[0] = più recente (ordinati per data desc)
    # Per il confronto vogliamo (before=vecchia, after=recente)
    if len(coverages) == 2 and all(c is not None for c in coverages):
        return coverages[1], coverages[0]   # [1]=prima, [0]=dopo
    return None, None


# ---------------------------------------------------------------------------
# Scan di un singolo target
# ---------------------------------------------------------------------------
def scan_target(target: dict) -> dict | None:
    name = target["name"]
    log(f"═══ Analisi: {name} ═══════════════════════════════")

    # 1. Satelliti
    image_paths = []
    if target.get("bbox"):
        image_paths = fetch_images_for_target(target, days_back=60)
    else:
        log(f"  ⚠️ bbox non definita per {name}, skip satelliti.")

    cov_before, cov_after = get_satellite_coverage(image_paths)

    if cov_before is None:
        log(f"  ⚠️ Nessun dato satellitare disponibile per {name}.")
        # Usa valori di default per continuare comunque con il report
        cov_before, cov_after = 10.0, 10.0

    # 2. Report NLP
    nlp_result = {}
    if target.get("report_url"):
        try:
            nlp_result = analyze_target(target)
        except Exception as e:
            log(f"  ⚠️ Errore analisi report: {e}")
            nlp_result = {"company": name, "claimed_reduction_pct": None,
                          "confidence": 0, "red_flags": [], "raw_excerpt": ""}
    else:
        log(f"  ℹ️ Nessun report_url per {name}, solo dati satellitari.")
        nlp_result = {"company": name, "claimed_reduction_pct": None,
                      "confidence": 0, "red_flags": [], "raw_excerpt": ""}

    # 3. BS Score
    try:
        report = run_full_analysis(
            target=target,
            satellite_coverage_before=cov_before,
            satellite_coverage_after=cov_after,
            nlp_result=nlp_result,
        )
        return report
    except Exception as e:
        log(f"  ❌ Errore scoring: {e}")
        return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    log("🌊 IdroVeritas Weekly Scan — START")

    if not WATCHLIST_PATH.exists():
        log(f"❌ watchlist.json non trovata in {WATCHLIST_PATH}")
        sys.exit(1)

    watchlist = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
    targets   = watchlist.get("targets", [])

    if not targets:
        log("⚠️ Nessun target nella watchlist.")
        sys.exit(0)

    log(f"📋 {len(targets)} target da analizzare.")

    results  = []
    failures = []

    for target in targets:
        if not target.get("active", True):
            log(f"  ⏭  Skip (inattivo): {target['name']}")
            continue
        try:
            result = scan_target(target)
            if result:
                results.append(result)
        except Exception as e:
            log(f"  ❌ Errore inatteso per {target['name']}: {e}")
            failures.append(target["name"])

    # Riepilogo
    log("═══════════════════════════════════════════════")
    log(f"✅ Completati: {len(results)}/{len(targets)}")
    if failures:
        log(f"❌ Falliti:    {', '.join(failures)}")

    # Top offenders
    if results:
        sorted_results = sorted(results, key=lambda r: r["scoring"]["bs_score"], reverse=True)
        log("\n🏆 TOP BS SCORE QUESTA SETTIMANA:")
        for r in sorted_results[:3]:
            score = r["scoring"]["bs_score"]
            label = r["scoring"]["label"]
            log(f"  {score:3d}/100  {label}  — {r['company']}")

    log("🌊 IdroVeritas Weekly Scan — END\n")


if __name__ == "__main__":
    main()
