"""Flood What-If: county summary grid shown before buildings appear (D-229).

    .venv/bin/python -I scripts/benefit/what_if_grid.py --compare      # 500 m and 1 km stats and preview maps
    .venv/bin/python -I scripts/benefit/what_if_grid.py --size 1000    # write the grid file for the tool

Square cells on the UTM 17N grid (EPSG:26917), aligned with the tool's 2 km tiles (the cell size divides
2,000 m, so every cell lies inside one tile and the browser can rebuild it from the tiles it already loads).
Same model as the tool: Module A water levels and Module B yearly damage (eyd_low/mid/high), the same
"wet" rule as export_what_if.py (water above the ground in a storm) and the D-218 building rule (records at
the same NSI point are one building).

Per cell:
  buildings        physical buildings of any kind (wet or dry), the denominator of the 100-year share
  flood_b          flooding buildings: water above the ground in at least one of the five storms
  flood_r          the same as use records (D-218), for the parity check
  residents        estimated residents (2020 Census blocks, D-236) in the flooding buildings; each building once
                   (carrier record); buildings with no estimate add nothing
  eyd_low/mid/high expected yearly damage today, sum over records ($, Module B)
  b100             buildings with water above the ground in the 100-year (1%) storm
  few              1 when flood_b is 1 to FEW_MIN - 1: no colour and no numbers in the tool (privacy, see the methodology note)
  dry              1 when the square has buildings but none floods in any modelled storm (D-231): drawn in a light
                   neutral colour, "No flooding in modelled storms", so empty-looking areas do not read as missing data

Output (private admin data, D-095): outputs/admin_data/what_if/grid.json, uploaded to the admin bucket.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import module_b_eyd as mb  # noqa: E402

OUT = paths.ADMIN_WHAT_IF_DIR
TILE_M = 2000.0
# Small-count rule: CDC WONDER suppresses "statistics representing fewer than ten persons (0-9)"
# (Underlying Cause of Death help page, read 2026-12-01). Here: a cell with 1 to 9 flooding buildings gets no colour
# and no numbers; in shown cells, residents and 100-year counts of 1 to 9 are shown as "fewer than 10" (the browser).
FEW_MIN = 10
BREAK_Q = (0.2, 0.4, 0.6, 0.8)   # colour classes: quintiles of yearly damage over the shown cells (M13)
TO_LL = Transformer.from_crs("EPSG:26917", "EPSG:4326", always_xy=True)


def load():
    A = mb.load_a()
    B = pd.read_parquet(paths.MODULE_B_PARQUET, columns=["fd_id", "eyd_low", "eyd_mid", "eyd_high"])
    assert (A.fd_id.to_numpy() == B.fd_id.to_numpy()).all()
    ground = A.ground_elev_ft_navd88.to_numpy(float)
    wet = np.zeros(len(A), bool)
    wet100 = None
    for ev in mb.EVENTS:
        w, _ = mb.levels(A, ev)
        wet |= w > ground
        if ev == "p01":
            wet100 = w > ground
    return pd.DataFrame({
        "x": A.x_utm.to_numpy(float), "y": A.y_utm.to_numpy(float), "wet": wet, "wet100": wet100,
        "res": A.residents_block2020.fillna(0.0).to_numpy(float),   # D-236; NaN = no estimate, adds nothing
        "ng": A.ground_elev_ft_navd88.isna().to_numpy(),   # no ground height: not modelled (D-233)
        "eyd_low": B.eyd_low.to_numpy(float), "eyd_mid": B.eyd_mid.to_numpy(float), "eyd_high": B.eyd_high.to_numpy(float)})


def cells(D, size):
    assert TILE_M % size == 0
    # cell from the position as the browser reads it: tile origin + float32 offset (export_what_if.py), so a point
    # within a fraction of a millimetre of a cell edge lands in the same cell on both sides
    def at(v):
        o = np.floor(v / TILE_M) * TILE_M
        return np.floor((o + (v - o).astype(np.float32).astype(float)) / size).astype(int)
    D = D.assign(cx=at(D.x.to_numpy()), cy=at(D.y.to_numpy()))
    # one row per physical building (D-218): wet / wet100 if any record is
    Bd = D.groupby(["x", "y"], sort=False).agg(cx=("cx", "first"), cy=("cy", "first"), wet=("wet", "max"), wet100=("wet100", "max"),
                                                 ng=("ng", "max"))
    bc = Bd.groupby(["cx", "cy"]).agg(buildings=("wet", "size"), flood_b=("wet", "sum"), b100=("wet100", "sum"), no_ground=("ng", "sum"))
    W = D[D.wet]
    rc = W.groupby(["cx", "cy"]).agg(flood_r=("wet", "size"), residents=("res", "sum"),
                                     eyd_low=("eyd_low", "sum"), eyd_mid=("eyd_mid", "sum"), eyd_high=("eyd_high", "sum"))
    G = bc.join(rc, how="left").fillna(0).reset_index()
    # every square with a building is kept; squares where none floods are drawn as "no flooding" (D-231)
    G = G[G.buildings > 0].reset_index(drop=True)
    G["few"] = ((G.flood_b > 0) & (G.flood_b < FEW_MIN)).astype(int)
    G["dry"] = (G.flood_b == 0).astype(int)
    return G


def square(cx, cy, size):
    x0, y0 = cx * size, cy * size
    return [[round(v, 6) for v in TO_LL.transform(px, py)] for px, py in ((x0, y0), (x0 + size, y0), (x0 + size, y0 + size), (x0, y0 + size))]


def summary(G, size):
    W = G[G.dry == 0]
    shown = W[W.few == 0]
    return {"cell_m": size, "cells_with_buildings": int(len(G)), "cells_dry": int(G.dry.sum()),
            "buildings_in_dry_cells": int(G.buildings[G.dry == 1].sum()),
            "cells_with_flooding": int(len(W)), "cells_few": int(G.few.sum()),
            "share_cells_few": round(float(W.few.mean()), 3),
            "flooding_buildings_in_few_cells": int(G.flood_b[G.few == 1].sum()),
            "eyd_mid_in_few_cells": round(float(G.eyd_mid[G.few == 1].sum())),
            "flood_b_per_shown_cell_median": float(shown.flood_b.median()),
            "flood_b_per_shown_cell_p10_p90": [float(shown.flood_b.quantile(.1)), float(shown.flood_b.quantile(.9))],
            "eyd_mid_per_shown_cell_quantiles": {q: round(float(shown.eyd_mid.quantile(q))) for q in (.1, .25, .5, .75, .9, .99)},
            "eyd_mid_max": round(float(G.eyd_mid.max())),
            "total_flood_b": int(G.flood_b.sum()), "total_flood_r": int(G.flood_r.sum()), "total_eyd_mid": round(float(G.eyd_mid.sum()))}


def compare(D):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    out = {}
    fig, axes = plt.subplots(1, 2, figsize=(14, 9))
    breaks = [0, 1e5, 3e5, 1e6, 3e6, 1e12]
    cmap = ListedColormap(["#fee8c8", "#fdbb84", "#fc8d59", "#d7301f", "#7f0000"])
    norm = BoundaryNorm(breaks, cmap.N)
    for ax, size in zip(axes, (500, 1000)):
        G = cells(D, size)
        out[size] = summary(G, size)
        s = G[G.few == 0]
        f = G[G.few == 1]
        ax.scatter(f.cx * size + size / 2, f.cy * size + size / 2, s=(size / 1000) ** 2 * 4, marker="s", c="#d0d0d0", linewidths=0)
        ax.scatter(s.cx * size + size / 2, s.cy * size + size / 2, s=(size / 1000) ** 2 * 4, marker="s",
                   c=s.eyd_mid, cmap=cmap, norm=norm, linewidths=0)
        ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(f"{size} m cells: {len(s):,} coloured, {len(f):,} few-building (grey)")
    fig.suptitle("Yearly flood damage per cell, middle case ($): <100k, 100k-300k, 300k-1M, 1M-3M, 3M+")
    png = paths.ROOT / "outputs" / "what_if_grid_compare.png"
    fig.savefig(png, dpi=110, bbox_inches="tight")
    (paths.ROOT / "outputs" / "what_if_grid_compare.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1)); print(png)


def sig2(v):
    """Round to 2 significant figures so the legend reads cleanly ($51,280 -> $51,000)."""
    if v <= 0:
        return 0
    e = int(np.floor(np.log10(v))) - 1
    return int(round(v / 10 ** e) * 10 ** e)


def breaks(G):
    shown = G.eyd_mid[(G.few == 0) & (G.dry == 0)]
    return {"quantiles": list(BREAK_Q), "exact": [round(float(shown.quantile(q))) for q in BREAK_Q],
            "rounded": [sig2(float(shown.quantile(q))) for q in BREAK_Q]}


def write(D, size):
    G = cells(D, size)
    rows = []
    for r in G.itertuples():
        rows.append({"cx": int(r.cx), "cy": int(r.cy), "sq": square(r.cx, r.cy, size), "few": int(r.few), "dry": int(r.dry),
                     "buildings": int(r.buildings), "no_ground": int(r.no_ground), "flood_b": int(r.flood_b), "flood_r": int(r.flood_r), "b100": int(r.b100),
                     "residents": round(float(r.residents), 1), "eyd_low": round(float(r.eyd_low), 2),
                     "eyd_mid": round(float(r.eyd_mid), 2), "eyd_high": round(float(r.eyd_high), 2)})
    doc = {"decision": "D-229, D-231, D-233, D-236", "cell_m": size, "crs": "EPSG:26917", "few_min": FEW_MIN, "breaks": breaks(G), "summary": summary(G, size), "cells": rows}
    (OUT / "grid.json").write_text(json.dumps(doc, separators=(",", ":")))
    print(json.dumps({"breaks": doc["breaks"], **doc["summary"]}, indent=1)); print(OUT / "grid.json", round((OUT / "grid.json").stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    D = load()
    if "--compare" in sys.argv:
        compare(D)
    else:
        write(D, float(sys.argv[sys.argv.index("--size") + 1]))
