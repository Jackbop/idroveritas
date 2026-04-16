#!/usr/bin/env python3
"""
IdroVeritas - Satellite Eye (aggiornato Aprile 2026)
Scarica immagini Sentinel-2 via Copernicus Data Space (OData API + download redirect).
"""

import os
import json
import requests
import zipfile
import time
from pathlib import Path
from datetime import datetime, timedelta

COPERNICUS_USER = os.environ.get("COPERNICUS_USER", "")
COPERNICUS_PASS = os.environ.get("COPERNICUS_PASS", "")

TOKEN_URL  = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
SEARCH_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
DOWNLOAD_DIR = Path(__file__).parent.parent / "data" / "sentinel"

def get_access_token(user: str, password: str) -> str:
    resp = requests.post(TOKEN_URL, data={
        "client_id": "cdse-public",
        "grant_type": "password",
        "username": user,
        "password": password,
    })
    resp.raise_for_status()
    return resp.json()["access_token"]

def search_sentinel2(bbox, date_start, date_end, cloud_cover_max=20, max_results=3):
    lon_min, lat_min, lon_max, lat_max = bbox
    polygon = f"POLYGON(({lon_min} {lat_min},{lon_max} {lat_min},{lon_max} {lat_max},{lon_min} {lat_max},{lon_min} {lat_min}))"
    params = {
        "$filter": (
            f"Collection/Name eq 'SENTINEL-2' and "
            f"Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType' and att/OData.CSC.StringAttribute/Value eq 'S2MSI2A') and "
            f"ContentDate/Start gt {date_start}T00:00:00.000Z and "
            f"ContentDate/Start lt {date_end}T23:59:59.000Z and "
            f"Attributes/OData.CSC.DoubleAttribute/any(att:att/Name eq 'cloudCover' and att/OData.CSC.DoubleAttribute/Value lt {cloud_cover_max}) and "
            f"OData.CSC.Intersects(area=geography'SRID=4326;{polygon}')"
        ),
        "$orderby": "ContentDate/Start desc",
        "$top": max_results,
        "$expand": "Attributes",
    }
    resp = requests.get(SEARCH_URL, params=params, timeout=30)
    resp.raise_for_status()
    products = resp.json().get("value", [])
    results = []
    for p in products:
        results.append({
            "id":   p["Id"],
            "name": p["Name"],
            "date": p["ContentDate"]["Start"][:10],
            "size": p.get("ContentLength", 0),
        })
    return results

def download_product(product_id: str, product_name: str, token: str) -> Path:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    out_zip  = DOWNLOAD_DIR / f"{product_name}.zip"
    out_dir  = DOWNLOAD_DIR / product_name

    if out_dir.exists():
        print(f"  → Già scaricato: {product_name}")
        return out_dir

    headers = {"Authorization": f"Bearer {token}"}

    # 1. Richiedi il download e ottieni l'URL temporaneo
    print(f"  → Richiesta download per {product_name}...")
    req_url = f"{SEARCH_URL}({product_id})/OData.CSC.Download"
    resp = requests.get(req_url, headers=headers, allow_redirects=False)
    if resp.status_code != 302:
        raise Exception(f"Errore richiesta download: {resp.status_code} - {resp.text}")
    download_url = resp.headers["Location"]

    # 2. Scarica il file dall'URL temporaneo
    print(f"  → Download in corso...")
    with requests.get(download_url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(out_zip, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)

    # 3. Decomprimi
    print(f"  → Decompressione...")
    with zipfile.ZipFile(out_zip, "r") as z:
        z.extractall(DOWNLOAD_DIR)
    out_zip.unlink()

    return out_dir

def fetch_images_for_target(target: dict, days_back: int = 60) -> list[Path]:
    if not COPERNICUS_USER or not COPERNICUS_PASS:
        print("⚠️  COPERNICUS_USER / COPERNICUS_PASS non impostati.")
        return []

    bbox       = tuple(target["bbox"])
    date_end   = datetime.today().strftime("%Y-%m-%d")
    date_start = (datetime.today() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    print(f"🛰  Ricerca immagini per {target['name']} ({date_start} → {date_end}) ...")
    products = search_sentinel2(bbox, date_start, date_end)

    if not products:
        print(f"  → Nessuna immagine trovata.")
        return []

    token = get_access_token(COPERNICUS_USER, COPERNICUS_PASS)
    paths = []
    for p in products[:2]:
        try:
            path = download_product(p["id"], p["name"], token)
            paths.append(path)
        except Exception as e:
            print(f"  ❌ Download fallito per {p['name']}: {e}")

    return paths

if __name__ == "__main__":
    test_target = {
        "name": "Lago di Bracciano",
        "bbox": [12.10, 42.05, 12.25, 42.18],
    }
    paths = fetch_images_for_target(test_target, days_back=60)
    for p in paths:
        print(f"  ✅ {p}")
