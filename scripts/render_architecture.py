"""Render arsitektur SIGAP KAPUAS ke PNG (tanpa Node/Mermaid).

Sumber kebenaran teks: docs/01-Arsitektur.md.
Jalankan:  python scripts/render_architecture.py
Output:    docs/arsitektur.png
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "arsitektur.png"

BG = "#0b1220"
PANEL = "#0e1626"
TEXT = "#e6edf7"
MUTED = "#9fb3c8"
CYAN = "#38bdf8"
AMBER = "#f5c542"
GREEN = "#22c55e"
RED = "#ef4444"
EDGE_C = "#0e2a3a"
FOG_C = "#2a2410"
CORE_C = "#0f2a1e"
SRC_C = "#1a1f2e"


def panel(ax, x, y, w, h, label, fc, ec):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.15",
        linewidth=1.2, edgecolor=ec, facecolor=fc, alpha=0.55, zorder=1,
    ))
    ax.text(x + 0.15, y + h - 0.16, label, ha="left", va="center",
            color=ec, fontsize=10.5, fontweight="bold", zorder=2)


def box(ax, x, y, w, h, title, detail=None, fc="#13203a", ec=CYAN):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.10",
        linewidth=1.4, edgecolor=ec, facecolor=fc, zorder=2,
    ))
    if detail:
        ax.text(x + w / 2, y + h * 0.68, title, ha="center", va="center",
                color=TEXT, fontsize=9.2, fontweight="bold", zorder=3)
        ax.text(x + w / 2, y + h * 0.30, detail, ha="center", va="center",
                color=MUTED, fontsize=7.6, zorder=3, linespacing=1.15)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center",
                color=TEXT, fontsize=9.2, fontweight="bold", zorder=3)


def arrow(ax, x1, y1, x2, y2, color=CYAN, ls="-", rad=0.0, label=None,
          lx=None, ly=None):
    ax.add_patch(FancyArrowPatch(
        (x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=12,
        color=color, lw=1.8, linestyle=ls,
        connectionstyle=f"arc3,rad={rad}", zorder=4,
    ))
    if label:
        ax.text(lx if lx is not None else (x1 + x2) / 2,
                ly if ly is not None else (y1 + y2) / 2,
                label, ha="center", va="center", color=color, fontsize=7.4,
                bbox=dict(boxstyle="round,pad=0.16", fc=BG, ec="none", alpha=0.9),
                zorder=5)


fig, ax = plt.subplots(figsize=(16, 9), dpi=200)
fig.patch.set_facecolor(BG)
ax.set_facecolor(BG)
ax.set_xlim(0, 16)
ax.set_ylim(0, 9)
ax.axis("off")

# Title
ax.text(8, 8.78, "SIGAP KAPUAS - Arsitektur Edge-Fog-Core (Prototipe)",
        ha="center", va="center", color=TEXT, fontsize=16, fontweight="bold")
ax.text(8, 8.50, "Sensor & telemetri = SIMULASI  |  Data hidrologi/iklim/peta = nyata & diatribusikan",
        ha="center", va="center", color=AMBER, fontsize=8.6)

# Sumber nyata
panel(ax, 0.4, 7.15, 15.2, 1.25, "SUMBER NYATA (Open API / arsip)", SRC_C, MUTED)
src = [
    ("Open-Meteo Flood", "GloFAS +-5 km"),
    ("Open-Meteo Archive", "ERA5 hujan"),
    ("Open-Meteo Forecast", "cuaca operasional"),
    ("BMKG", "prakiraan desa"),
    ("OSM / geoBoundaries", "sungai, desa, fasilitas"),
]
sw, gap = 2.72, 0.22
sx = 0.6
for title, detail in src:
    box(ax, sx, 7.33, sw, 0.82, title, detail, fc="#141b2b", ec=MUTED)
    sx += sw + gap

# Ingestion strip
ax.add_patch(FancyBboxPatch(
    (3.0, 6.32), 12.2, 0.55, boxstyle="round,pad=0.01,rounding_size=0.10",
    linewidth=1.3, edgecolor=CYAN, facecolor="#0c2233", zorder=2,
))
ax.text(9.1, 6.595, "Ingestion & cache (retry - TTL - atribusi) -> Supabase",
        ha="center", va="center", color=CYAN, fontsize=8.8, fontweight="bold", zorder=3)
arrow(ax, 8.0, 7.15, 8.0, 6.88, color=MUTED, label=None)

# Panels
panel(ax, 0.4, 0.9, 4.6, 5.2, "EDGE - node sensor (SIMULASI)", EDGE_C, CYAN)
panel(ax, 5.6, 0.9, 4.3, 5.2, "FOG - posko / gateway", FOG_C, AMBER)
panel(ax, 10.5, 0.9, 5.1, 5.2, "CORE - command center", CORE_C, GREEN)

# EDGE boxes
box(ax, 0.65, 4.65, 4.1, 0.9, "Sensor AWLR", "muka air / debit - noise - baterai",
    fc="#0d2433", ec=CYAN)
box(ax, 0.65, 3.55, 4.1, 0.9, "SQLite WAL (buffer lokal)", "tulis SEBELUM publish - tahan reboot",
    fc="#0d2433", ec=CYAN)
box(ax, 0.65, 2.45, 4.1, 0.9, "Ambang lokal -> alarm CAP", "WASPADA / SIAGA / AWAS tanpa cloud",
    fc="#0d2433", ec=AMBER)
box(ax, 0.65, 1.35, 4.1, 0.9, "Outbox prioritas", "1 alarm - 2 telemetri baru - 3 riwayat",
    fc="#0d2433", ec=CYAN)

# FOG boxes
box(ax, 5.85, 4.35, 3.8, 1.0, "Mosquitto MQTT", "QoS 1 - topik kapuas/#",
    fc="#2a2410", ec=AMBER)
box(ax, 5.85, 2.95, 3.8, 1.0, "Gateway idempoten", "INSERT ON CONFLICT(msg_id)",
    fc="#2a2410", ec=AMBER)
box(ax, 5.85, 1.55, 3.8, 1.0, "ACK end-to-end", "kapuas/ack/<station>",
    fc="#2a2410", ec=GREEN)

# CORE boxes
box(ax, 10.75, 4.65, 4.6, 0.9, "Supabase PostGIS",
    "schema kapuas - SRID 4326 - GiST - UTC", fc="#0f2a1e", ec=GREEN)
box(ax, 10.75, 3.55, 4.6, 0.9, "Model 3 hari",
    "logistic + ambang Q90 - biaya FN 10x FP", fc="#0f2a1e", ec=GREEN)
box(ax, 10.75, 2.45, 4.6, 0.9, "FastAPI",
    "/api/status - kpi - alerts - spatial - geojson", fc="#0f2a1e", ec=GREEN)
box(ax, 10.75, 1.35, 4.6, 0.9, "Dashboard Leaflet",
    "status - 6 KPI - peta - alert CAP - sumber", fc="#0f2a1e", ec=GREEN)

# Arrows: ingestion -> DB
arrow(ax, 14.8, 6.32, 14.8, 5.55, color=MUTED, label="muat data nyata", lx=14.8, ly=6.18)

# Edge -> Fog
arrow(ax, 4.75, 1.80, 5.85, 4.85, color=CYAN, rad=-0.18,
      label="MQTT QoS 1", lx=5.05, ly=3.55)
# Fog internal
arrow(ax, 7.75, 4.35, 7.75, 3.95, color=AMBER, label="publish", lx=8.35, ly=4.15)
arrow(ax, 7.75, 2.95, 7.75, 2.55, color=AMBER, label="konfirmasi tulis", lx=8.75, ly=2.75)
# Gateway -> DB
arrow(ax, 9.65, 3.45, 10.75, 5.05, color=GREEN, rad=-0.12,
      label="INSERT", lx=10.35, ly=4.15)
# ACK back to edge (dashed)
arrow(ax, 5.85, 2.05, 4.75, 1.80, color=GREEN, ls="--", rad=0.0,
      label="ACK end-to-end", lx=5.30, ly=1.68)

# Core internal
arrow(ax, 13.05, 4.65, 13.05, 4.45, color=GREEN, label="ambang & prakiraan", lx=14.35, ly=4.55)
arrow(ax, 13.05, 3.55, 13.05, 3.35, color=GREEN)
arrow(ax, 13.05, 2.45, 13.05, 2.25, color=GREEN)

# Bottom note
ax.text(8, 0.45,
        "Kebijakan buffer penuh: buang telemetri tertua - alarm belum terkirim TIDAK pernah dibuang.  "
        "Uji 5 menit: 0 hilang, 0 duplikat, RTO ~114 s.",
        ha="center", va="center", color=MUTED, fontsize=8.0)
ax.text(8, 0.20,
        "PROTOTIPE PEMBELAJARAN - BUKAN DASAR KEPUTUSAN NYATA",
        ha="center", va="center", color=RED, fontsize=8.2, fontweight="bold")

OUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT, facecolor=BG, bbox_inches="tight", pad_inches=0.12)
plt.close(fig)
print("saved:", OUT)
