"""Shoreline ground: the current method and three variants for chosen walls (D-232, analysis only).

    .venv/bin/python -I scripts/benefit/shore_ground_variants.py

The tool's measuring points (build_shore_ground.py, D-222, D-227): every 20 m along the FEMA coastal shoreline,
the 3DEP 1 m DEM is read every 2 m outward on both sides to 100 m as the mean of the 3 x 3 cells around each
sample (at least 3 of 9 cells with a value); empty cells are water; on each side the median of the first 3 samples
with land, and the side where land starts closer. 3DEP stores open water as a flat surface near 0.06 m NAVD88
(0.2 ft), not as empty, so samples over open water can count as land.

For each measuring point of the walls below this script re-reads the raw cells and reports:
  current   the method above (recomputed, checked against shore_ground.json)
  walk_m    how far from the shoreline the first land sample on the chosen side is
  water27   of the 27 cells behind the 3 samples used, how many look like water (empty or at or below WATER_FT)
  a         land = cells above WATER_FT (cells at or below are water), 3 x 3 mean
  b         3 x 3 median instead of mean (land = any value, as now)
  ab        both
  c         as ab, but a point with no land on either side within 100 m is skipped (no ground) instead of being
            filled from the nearest point (the current method fills from up to 200 m)
Display only: the flood test uses the wall top, never the ground (D-227), so damage, cost and benefit per
dollar cannot change.

Writes outputs/benefit/typical_projects/shore_ground_variants.json and .csv.
"""
import json
import warnings
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
from build_shore_ground import FIRST_N, OFFSETS_M, stations  # noqa: E402
from compare_dem import ENV, FT, tile_urls  # noqa: E402

WATER_FT = 1.0     # cells at or below 1 ft NAVD88 look like water: 3DEP's flattened water is 0.2 ft (D-232)
MIN_CELLS = 3      # as build_shore_ground: a sample needs at least 3 of its 9 cells
# measuring point indexes (shore_ground.json order) of the walls studied, read from the tool on 2026-12-01
WALLS = {
    "Example 1 (Maurice Gibb, top 7 ft)": (range(3333, 3341), 7.0),
    "Museum Park A (north, 4,078 ft, top 12 ft)": (range(9466, 9528), 12.0),
    "Museum Park B (south, over the Port Blvd bridge, 4,076 ft, top 12 ft)": (range(9431, 9493), 12.0),
}
OUT = paths.OUT_BENEFIT / "typical_projects" / "shore_ground_variants"


def raw_cells(E, N):
    """The 9 cells (m NAVD88, NaN where empty) around each point, shape (n, 9)."""
    urls = tile_urls()
    out = np.full((len(E), 9), np.nan)
    tile = np.array(["x%dy%d" % (int(a // 10000), int(np.ceil(c / 10000))) for a, c in zip(E, N)])
    with rasterio.Env(**ENV):
        for t in np.unique(tile):
            if t not in urls:
                continue
            m = np.flatnonzero(tile == t)
            with rasterio.open("/vsicurl/" + urls[t]) as r:
                T, nod = r.transform, r.nodata
                c, rr = ~T * (E[m], N[m])
                rows, cols = np.floor(rr).astype(int), np.floor(c).astype(int)
                r0, c0 = rows.min() - 1, cols.min() - 1
                a = r.read(1, window=Window(c0, r0, cols.max() - c0 + 2, rows.max() - r0 + 2), boundless=True, fill_value=nod).astype(float)
            a[(a == nod) | (a < -50)] = np.nan
            for k, (i, j) in enumerate(zip(rows - r0, cols - c0)):
                out[m[k]] = a[i - 1:i + 2, j - 1:j + 2].reshape(-1)
    return out


def sample_value(cells_ft, land_above, use_median):
    ok = np.isfinite(cells_ft) & (cells_ft > WATER_FT if land_above else True)
    v = np.where(ok, cells_ft, np.nan)
    cnt = ok.sum(-1)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        val = np.nanmedian(v, -1) if use_median else np.nansum(v, -1) / np.maximum(cnt, 1)
    return np.where(cnt >= MIN_CELLS, val, np.nan)


def land_side(v):
    """v: (2 sides, offsets, n). As build_shore_ground.land_side, plus the chosen side and its first-land offset index."""
    n = v.shape[2]
    med = np.full((2, n), np.nan); first = np.full((2, n), np.inf); firstk = np.full((2, n), -1)
    off = np.asarray(OFFSETS_M)
    for s in (0, 1):
        ok = np.isfinite(v[s]); rank = np.cumsum(ok, 0); keep = ok & (rank <= FIRST_N)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med[s] = np.nanmedian(np.where(keep, v[s], np.nan), 0)
        has = ok.any(0)
        first[s, has] = off[ok.argmax(0)[has]]; firstk[s, has] = ok.argmax(0)[has]
        med[s, keep.sum(0) == 0] = np.nan
    side = np.where((first[1] < first[0]) | ((first[1] == first[0]) & (med[1] > med[0])), 1, 0)
    ar = np.arange(n)
    return med[side, ar], first[side, ar], side, ~np.isfinite(first).any(0)


def summary(g, top):
    g = np.asarray(g, float); g = g[np.isfinite(g)]
    if not len(g):
        return {"points": 0}
    h = top - g
    return {"points": int(len(g)), "ground_median": round(float(np.median(g)), 2),
            "height_typical": round(float(top - np.median(g)), 2),
            "height_p10_p90": [round(float(np.percentile(h, 10)), 2), round(float(np.percentile(h, 90)), 2)],
            "height_min_max": [round(float(h.min()), 2), round(float(h.max()), 2)],
            "share_below_ground_pct": round(100 * float((g >= top).mean()), 1)}


def main():
    sg = json.loads((paths.ADMIN_WHAT_IF_DIR / "shore_ground.json").read_text())
    S = stations()
    key = {(int(l), round(float(s), 1)): k for k, (l, s) in enumerate(zip(S.line, S.s))}
    want = sorted({i for r, _ in WALLS.values() for i in r})
    st = np.array([key[(sg["line"][i], round(sg["s"][i], 1))] for i in want])
    X, Y, NX, NY = (S[c].to_numpy()[st] for c in ("x", "y", "nx", "ny"))
    E, N = [], []
    for side in (1, -1):
        for d in OFFSETS_M:
            E.append(X + side * d * NX); N.append(Y + side * d * NY)
    cells = raw_cells(np.concatenate(E), np.concatenate(N)) / FT            # ft
    cells = cells.reshape(2, len(OFFSETS_M), len(want), 9)
    res = {}
    for name, (la, md) in {"current": (False, False), "a": (True, False), "b": (False, True), "ab": (True, True)}.items():
        v = sample_value(cells, la, md)
        res[name] = land_side(v) + (v,)
    g0, walk0, side0, empty0, v0 = res["current"]
    rows = []
    for k, i in enumerate(want):
        sd = side0[k]
        used = []
        if np.isfinite(walk0[k]):
            ok = np.isfinite(v0[sd, :, k]); used = list(np.flatnonzero(ok)[:FIRST_N])
        c27 = cells[sd, used, k, :] if used else np.zeros((0, 9))
        water27 = int((~np.isfinite(c27) | (c27 <= WATER_FT)).sum())
        first9 = c27[0] if len(used) else np.full(9, np.nan)
        rows.append({"idx": i, "lat": sg["lat"][i], "lon": sg["lon"][i], "ground_tool": sg["ground"][i],
                     "current": round(float(g0[k]), 2) if np.isfinite(g0[k]) else None,
                     "walk_m": None if not np.isfinite(walk0[k]) else float(walk0[k]),
                     "water_cells_of_27": water27, "water_cells_first_sample_of_9": int((~np.isfinite(first9) | (first9 <= WATER_FT)).sum()),
                     **{f"{n}": (round(float(res[n][0][k]), 2) if np.isfinite(res[n][0][k]) else None) for n in ("a", "b", "ab")},
                     **{f"walk_{n}_m": (float(res[n][1][k]) if np.isfinite(res[n][1][k]) else None) for n in ("a", "ab")},
                     "skipped_c": bool(res["ab"][3][k])})
    R = pd.DataFrame(rows)
    out = {"water_ft": WATER_FT, "first_n": FIRST_N, "offsets_m": [OFFSETS_M[0], OFFSETS_M[-1]],
           "check_current_vs_tool_max_abs_ft": round(float(np.nanmax(np.abs(R.current.astype(float) - R.ground_tool))), 3),
           "walls": {}}
    for name, (r, top) in WALLS.items():
        W = R[R.idx.isin(list(r))]
        c = W.ab.astype(float).where(~W.skipped_c)
        out["walls"][name] = {"top_ft": top, "current_tool": summary(W.ground_tool, top), "current_recomputed": summary(W.current.astype(float), top),
                              "a": summary(W.a.astype(float), top), "b": summary(W.b.astype(float), top),
                              "ab": summary(W.ab.astype(float), top), "c": {**summary(c, top), "skipped": int(W.skipped_c.sum())}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    R.to_csv(OUT.with_suffix(".csv"), index=False)
    OUT.with_suffix(".json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
