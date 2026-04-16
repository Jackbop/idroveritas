#!/usr/bin/env python3
"""
IdroVeritas - Water Math Engine
Calcola l'NDWI (Normalized Difference Water Index) da immagini Sentinel-2.
NDWI = (Green - NIR) / (Green + NIR)
Valori > 0 indicano acqua.
"""

import rasterio
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path

# Bande Sentinel-2 per NDWI
BAND_GREEN = "B03"   # Green (banda 3)
BAND_NIR   = "B08"   # Near Infrared (banda 8)


def load_band(image_path: Path, band_name: str) -> tuple[np.ndarray, dict]:
    """
    Carica una banda specifica da un'immagine Sentinel-2 (formato .jp2 o .tif).
    I file Sentinel-2 hanno nomi come: T33TUG_20230801T100029_B03_10m.jp2
    """
    patterns = [
        f"*_{band_name}_*.jp2",
        f"*_{band_name}_*.tif",
        f"*_{band_name}.jp2",
        f"*_{band_name}.tif",
    ]
    band_files = []
    for pattern in patterns:
        band_files += list(image_path.rglob(pattern))  # rglob per cercare anche nelle sottocartelle

    if not band_files:
        raise FileNotFoundError(f"Banda {band_name} non trovata in {image_path}")

    band_file = band_files[0]
    print(f"  → Caricamento: {band_file.name}")

    with rasterio.open(band_file) as src:
        band_array = src.read(1).astype(np.float32)
        meta = src.meta.copy()

    return band_array, meta


def calculate_ndwi(green_band: np.ndarray, nir_band: np.ndarray) -> np.ndarray:
    """
    NDWI = (Green - NIR) / (Green + NIR)
    Gestisce la divisione per zero con np.where.
    """
    denominator = green_band + nir_band
    ndwi = np.where(denominator > 0, (green_band - nir_band) / denominator, 0.0)
    return ndwi.astype(np.float32)


def water_coverage_percentage(ndwi: np.ndarray, threshold: float = 0.0) -> float:
    """
    Percentuale di pixel classificati come acqua (NDWI > threshold).
    Default threshold = 0.0 (standard per Sentinel-2).
    """
    water_pixels = np.sum(ndwi > threshold)
    total_pixels = ndwi.size
    return round((water_pixels / total_pixels) * 100.0, 4)


def compare_coverage(coverage_before: float, coverage_after: float) -> dict:
    """
    Confronta due misurazioni nel tempo.
    Restituisce delta assoluto, delta percentuale e un giudizio.
    """
    delta_abs  = coverage_after - coverage_before
    delta_perc = (delta_abs / coverage_before * 100.0) if coverage_before > 0 else 0.0

    if delta_perc < -10:
        verdict = "CRITICO"
    elif delta_perc < -5:
        verdict = "ATTENZIONE"
    elif delta_perc < 0:
        verdict = "LIEVE CALO"
    else:
        verdict = "STABILE"

    return {
        "coverage_before": coverage_before,
        "coverage_after":  coverage_after,
        "delta_abs":        round(delta_abs, 4),
        "delta_perc":       round(delta_perc, 2),
        "verdict":          verdict,
    }


def save_ndwi_image(ndwi: np.ndarray, output_path: Path, meta: dict):
    """Salva l'NDWI come GeoTIFF georeferenziato."""
    meta.update({"dtype": "float32", "count": 1})
    with rasterio.open(output_path, "w", **meta) as dst:
        dst.write(ndwi, 1)
    print(f"  → NDWI salvato in {output_path}")


def plot_ndwi(ndwi: np.ndarray, title: str = "NDWI", save_path: Path = None):
    """
    Visualizza l'NDWI. Se save_path è fornito, salva il PNG invece di mostrarlo.
    """
    fig, ax = plt.subplots(figsize=(10, 8))
    im = ax.imshow(ndwi, cmap="RdYlBu", vmin=-1, vmax=1)
    plt.colorbar(im, ax=ax, label="NDWI")
    ax.set_title(title, fontsize=14)
    ax.axis("off")

    if save_path:
        plt.savefig(save_path, dpi=150, bbox_inches="tight")
        print(f"  → Immagine salvata in {save_path}")
        plt.close()
    else:
        plt.show()


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    import json

    if len(sys.argv) < 2:
        print("Uso:    python water_math.py /percorso/cartella/Sentinel2/")
        print("Oppure: python water_math.py /cartella/data1/ /cartella/data2/  (confronto temporale)")
        sys.exit(1)

    path1 = Path(sys.argv[1])
    if not path1.exists():
        print(f"❌ Cartella non trovata: {path1}")
        sys.exit(1)

    # ── Analisi singola immagine ──────────────────────────────────────
    print(f"\n📡 Caricamento bande da {path1.name} ...")
    green, meta = load_band(path1, BAND_GREEN)
    nir,   _    = load_band(path1, BAND_NIR)

    print("🔢 Calcolo NDWI ...")
    ndwi1    = calculate_ndwi(green, nir)
    coverage1 = water_coverage_percentage(ndwi1)
    print(f"✅ Copertura acqua: {coverage1:.2f}%")

    plot_ndwi(ndwi1, title=f"NDWI — {path1.name}\nCopertura acqua: {coverage1:.1f}%")

    # ── Confronto temporale (opzionale) ──────────────────────────────
    if len(sys.argv) >= 3:
        path2 = Path(sys.argv[2])
        if not path2.exists():
            print(f"❌ Seconda cartella non trovata: {path2}")
            sys.exit(1)

        print(f"\n📡 Caricamento bande da {path2.name} ...")
        green2, _ = load_band(path2, BAND_GREEN)
        nir2,   _ = load_band(path2, BAND_NIR)

        ndwi2     = calculate_ndwi(green2, nir2)
        coverage2 = water_coverage_percentage(ndwi2)
        print(f"✅ Copertura acqua (dopo): {coverage2:.2f}%")

        result = compare_coverage(coverage1, coverage2)
        print("\n── Risultato confronto ─────────────────────────")
        print(json.dumps(result, indent=2))
        print("────────────────────────────────────────────────")

        plot_ndwi(ndwi2, title=f"NDWI — {path2.name}\nCopertura acqua: {coverage2:.1f}%")
