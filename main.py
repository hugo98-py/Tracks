# -*- coding: utf-8 -*-
"""
Created on Wed Apr 29 00:16:40 2026

@author: Hugo
"""

# main.py
# -*- coding: utf-8 -*-

import os
import base64
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import firebase_admin
from firebase_admin import credentials, firestore

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles


# ============================================================
# 1) CONFIGURACIÓN
# ============================================================

FIREBASE_KEY_B64 = os.getenv("FIREBASE_KEY_B64", "")

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)


# ============================================================
# 2) FASTAPI
# ============================================================

app = FastAPI(title="API Tracks Firebase → KML")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.mount("/downloads", StaticFiles(directory=DOWNLOAD_DIR), name="downloads")


# ============================================================
# 3) CONEXIÓN A FIREBASE
# ============================================================

if not FIREBASE_KEY_B64.strip():
    raise RuntimeError("FIREBASE_KEY_B64 está vacío. Configúrala en Render.")

try:
    cred_info = json.loads(base64.b64decode(FIREBASE_KEY_B64))
except Exception as e:
    raise RuntimeError(f"Error decodificando FIREBASE_KEY_B64: {e}")

if not firebase_admin._apps:
    firebase_admin.initialize_app(credentials.Certificate(cred_info))

db = firestore.client()


# ============================================================
# 4) HELPERS
# ============================================================

def safe_xml(value: Any) -> str:
    if value is None:
        return ""

    text = str(value)

    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def safe_filename(text: str) -> str:
    text = str(text).replace(" ", "_")
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", text)
    return text[:100].strip("_")

def parse_campana(campana_id: str):
    parts = campana_id.split("_")
    nombre = parts[1] if len(parts) > 1 else campana_id
    fecha = "-".join(parts[-3:]) if len(parts) >= 3 else ""
    return nombre, fecha

def parse_estacion(estacion_id: str):
    parts = estacion_id.split("_")
    return parts[-1] if len(parts) > 0 else estacion_id

def parse_metodologia(metodologia_id: str):
    parts = metodologia_id.split("_")
    return parts[-1] if len(parts) > 0 else metodologia_id

# ============================================================
# 5) ENDPOINT DE PRUEBA
# ============================================================

@app.get("/health")
def health():
    return {"ok": True}


# ============================================================
# 6) ENDPOINT PRINCIPAL
# ============================================================

@app.get("/export-tracks-kml")
def export_tracks_kml(
    request: Request,
    campanaID: str = Query(..., description="ID de campaña para filtrar tracks"),
):
    campanaID_clean = str(campanaID).strip().strip('"').strip("'")

    try:
        docs = list(db.collection("tracks").stream())
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error leyendo Firestore: {e}")

    tracks = []

    for doc in docs:
        data = doc.to_dict() or {}

        firebase_campana = str(data.get("campanaID", "")).strip()
        puntos = data.get("puntos", [])

        if firebase_campana != campanaID_clean:
            continue

        if not isinstance(puntos, list) or len(puntos) == 0:
            continue

        tracks.append({
            "trackID": data.get("trackID", doc.id),
            "campanaID": firebase_campana,
            "estacionID": data.get("estacionID", ""),
            "metodologiaID": data.get("metodologiaID", ""),
            "puntos": puntos,
        })

    kml = ""
    kml += '<?xml version="1.0" encoding="UTF-8"?>\n'
    kml += '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
    kml += '  <Document>\n'
    nombre_campana, fecha = parse_campana(campanaID_clean)
    kml += f'    <name>{safe_xml(nombre_campana)}_{safe_xml(fecha)}</name>\n'

    for track in tracks:
        metodologia_id = track["metodologiaID"]
        estacion_id = track["estacionID"]
        track_id = track["trackID"]
        puntos = track["puntos"]

        nombre_estacion = parse_estacion(estacion_id)
        nombre_metodologia = parse_metodologia(metodologia_id)
        nombre_track = f"{nombre_estacion}_{nombre_metodologia}"

        kml += '    <Placemark>\n'
        kml += f'      <name>{safe_xml(nombre_track)}</name>\n'
        kml += f'      <description>trackID: {safe_xml(track_id)}</description>\n'
        kml += '      <LineString>\n'
        kml += '        <tessellate>1</tessellate>\n'
        kml += '        <coordinates>\n'

        for punto in puntos:
            if not isinstance(punto, dict):
                continue

            lat = punto.get("lat") or punto.get("latitude")
            lng = punto.get("lng") or punto.get("longitude")

            if lat is None or lng is None:
                continue

            kml += f'          {lng},{lat},0\n'

        kml += '        </coordinates>\n'
        kml += '      </LineString>\n'
        kml += '    </Placemark>\n'

    kml += '  </Document>\n'
    kml += '</kml>\n'

    nombre_campana, fecha = parse_campana(campanaID_clean)
    filename = f"Tracks_{safe_filename(nombre_campana)}_{safe_filename(fecha)}.kml"
    output_path = DOWNLOAD_DIR / filename

    try:
        output_path.write_text(kml, encoding="utf-8")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error guardando KML: {e}")

    base_url = str(request.base_url).rstrip("/")
    download_url = f"{base_url}/downloads/{quote(filename)}"

    return {"download_url": download_url}
