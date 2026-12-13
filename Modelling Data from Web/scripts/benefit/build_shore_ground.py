"""Ground elevation along the FEMA coastal shoreline from the USGS 3DEP 1 m DEM (D-222).

    /Users/.../Climate-Resilience---Miami-Dade/.venv/bin/python -I scripts/benefit/build_shore_ground.py

A seawall's height is given above the ground it stands on (the professor's request, D-222). The top of the
wall is then ground at the wall + height, in ft NAVD88, the datum of the storm water levels.

Stations every STEP_M metres along the shoreline the What-If tool snaps walls to (shoreline.geojson, the FEMA
2027 transect baseline simplified to 2 m). At each station the 3DEP DEM (the same surface as every building's
ground, D-166) is read every 2 m outward from the line on both sides, out to 100 m, as the mean of the 3 x 3
cells (1 m cells). Since D-234 a cell counts as water when it is empty or at or below WATER_FT (1 ft NAVD88: 3DEP stores
open water as a flat surface at about 0.2 ft, close to Virginia Key's mean higher high water, 0.23 ft NAVD88),
and a sample is the MEDIAN of the land cells (at least 3 of 9); before D-234 it was the mean of all non-empty
cells, so flattened water counted as land (D-232 study). The FEMA line can sit tens of metres from where land
starts, so on each side the first FIRST_N values with land are kept: the ground nearest the water's edge.
The land side is the side where land starts closer to the line (ties: the higher one). The station's ground
is the median of those values. Only where a station's points fall outside the 3DEP tiles (the islands and
keys of south Biscayne Bay, outside the county's lidar project) is the NOAA 3 m DEM (2015 and 2018 county lidar,
the source of the public Elevation layer and of the buildings' fallback in D-166) read the same way; where
3DEP covers the area but is empty, that is water, and NOAA there picks up values at the water's edge. A station with no land within 100 m on either side is skipped (no value, source "skipped_no_land"; since
D-234: before, it took the nearest station's value within FILL_M metres). `source` says which.

Writes data/processed/benefit/shore_ground_3dep.parquet (line, s_m = position along the line, x_utm, y_utm,
ground_ft_navd88, source) and a
summary json. Must not import geopandas or pyogrio (see sample_rasters.py).
"""
import json
import warnings
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
from compare_dem import ENV, FT, tile_urls  # noqa: E402

STEP_M = 20.0
OFFSETS_M = tuple(float(d) for d in range(2, 101, 2))
FIRST_N = 3
FILL_M = 200.0        # no longer used (D-234: stations without land are skipped, not filled)
WATER_FT = 1.0        # cells at or below this (ft NAVD88) are water (D-234; see M12 for the justification)
BLOCK = 512
NOAA_WATER = -50.0   # metres; the NOAA DEM codes open water as -99 m (as sample_rasters.DEM_WATER)


def stations():
    """Points every STEP_M along each shoreline line, with the unit normal of the segment they sit on."""
    gj = json.loads((paths.ADMIN_WHAT_IF_DIR / "shoreline.geojson").read_text())
    to = Transformer.from_crs("EPSG:4326", "EPSG:26917", always_xy=True)
    rows = []
    li = 0
    for f in gj["features"]:
        g = f["geometry"]
        parts = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        for part in parts:
            ll = np.asarray(part, float)
            x, y = to.transform(ll[:, 0], ll[:, 1])
            seg = np.hypot(np.diff(x), np.diff(y))
            cum = np.r_[0, np.cumsum(seg)]
            if cum[-1] <= 0:
                li += 1     # keep the browser's line numbering (one per part, in file order)
                continue
            for s in np.arange(STEP_M / 2, cum[-1], STEP_M) if cum[-1] > STEP_M else [cum[-1] / 2]:
                k = min(np.searchsorted(cum, s, side="right") - 1, len(seg) - 1)
                while seg[k] == 0 and k > 0:
                    k -= 1
                u = (s - cum[k]) / seg[k] if seg[k] else 0.0
                px, py = x[k] + u * (x[k + 1] - x[k]), y[k] + u * (y[k + 1] - y[k])
                dx, dy = (x[k + 1] - x[k]) / seg[k], (y[k + 1] - y[k]) / seg[k]
                rows.append((li, s, px, py, -dy, dx))
            li += 1
    return pd.DataFrame(rows, columns=["line", "s", "x", "y", "nx", "ny"])


def sample(e, n):
    """3 x 3 mean of the 1 m cells around each point (NaN where empty or outside the tiles), metres NAVD88,
    and whether each point is inside the 3DEP tiles."""
    tile = np.array(["x%dy%d" % (int(a // 10000), int(np.ceil(c / 10000))) for a, c in zip(e, n)])
    urls = tile_urls()
    tf = {}
    with rasterio.Env(**ENV):
        for k in np.unique(tile):
            if k in urls:
                with rasterio.open("/vsicurl/" + urls[k]) as r:
                    tf[k] = (r.transform, r.nodata)
    row = np.full(len(e), -1)
    col = np.full(len(e), -1)
    for k, (T, _) in tf.items():
        m = tile == k
        c, r_ = ~T * (e[m], n[m])
        row[m], col[m] = np.floor(r_).astype(int), np.floor(c).astype(int)
    ok = (row >= 0) & (col >= 0) & np.isin(tile, list(tf))
    key = pd.Series(np.where(ok, [f"{t}|{r // BLOCK}|{c // BLOCK}" for t, r, c in zip(tile, row, col)], ""))
    groups = key[ok].groupby(key[ok]).indices
    idx_all = np.flatnonzero(ok)
    out = np.full(len(e), np.nan)
    print(f"{len(groups):,} blocks for {ok.sum():,} points ({(~ok).sum():,} outside the tiles)", flush=True)

    def read_block(k):
        loc = idx_all[groups[k]]
        t, br, bc = k.split("|")
        br, bc = int(br), int(bc)
        nod = tf[t][1]
        for attempt in range(5):
            try:
                with rasterio.Env(**ENV), rasterio.open("/vsicurl/" + urls[t]) as r:
                    a = r.read(1, window=Window(bc * BLOCK - 1, br * BLOCK - 1, BLOCK + 2, BLOCK + 2),
                               boundless=True, fill_value=nod).astype(float)
                a[(a == nod) | (a < -50) | (a <= WATER_FT * FT)] = np.nan   # empty or water-like (D-234)
                rr = row[loc] - br * BLOCK + 1
                cc = col[loc] - bc * BLOCK + 1
                win = np.stack([a[rr + i, cc + j] for i in (-1, 0, 1) for j in (-1, 0, 1)])
                cnt = np.isfinite(win).sum(0)
                out_v = np.full(len(loc), np.nan)
                ok3 = cnt >= 3                     # median only where 3 or more land cells (no all-empty slices)
                if ok3.any():
                    out_v[ok3] = np.nanmedian(win[:, ok3], 0)   # median of land cells (D-234)
                return loc, out_v
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(4 * (attempt + 1))

    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=16) as ex:
        for loc, v in ex.map(read_block, list(groups)):
            out[loc] = v
            done += 1
            if done % 500 == 0:
                print(f"{done:,}/{len(groups):,} blocks, {time.time() - t0:.0f}s", flush=True)
    return out, ok


def sample_noaa(e, n, water_ft=WATER_FT):
    """NOAA 3 m DEM cell under each point (UTM in), metres NAVD88; NaN where empty or flagged as water, and (unless
    water_ft is None) at or below water_ft ft NAVD88. The sensitivity runs pass None and apply their own cutoff."""
    lon, lat = Transformer.from_crs("EPSG:26917", "EPSG:4269", always_xy=True).transform(e, n)
    url = "/vsicurl/" + paths.NOAA_DEM_URL
    with rasterio.Env(**ENV), rasterio.open(url) as r:
        rows, cols = rasterio.transform.rowcol(r.transform, lon, lat)
        rows, cols = np.asarray(rows), np.asarray(cols)
        by, bx = r.block_shapes[0]
        nod = r.nodata
    key = (rows // by) * 100000 + (cols // bx)
    out = np.full(len(e), np.nan)
    groups = pd.Series(np.arange(len(e))).groupby(key).indices

    def read(k):
        idx = groups[k]
        tr, tc = k // 100000, k % 100000
        for attempt in range(5):
            try:
                with rasterio.Env(**ENV), rasterio.open(url) as r:
                    a = r.read(1, window=Window(tc * bx, tr * by, bx, by), boundless=True, fill_value=nod).astype(float)
                v = a[rows[idx] - tr * by, cols[idx] - tc * bx]
                v[(v == nod) | (v < NOAA_WATER)] = np.nan
                if water_ft is not None:
                    v[v <= water_ft * FT] = np.nan   # water-like too (D-234)
                return idx, v
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(4 * (attempt + 1))

    with ThreadPoolExecutor(max_workers=8) as ex:
        for idx, v in ex.map(read, list(groups)):
            out[idx] = v
    print(f"NOAA: {len(groups):,} blocks, {np.isfinite(out).sum():,} of {len(e):,} points with a value", flush=True)
    return out


def land_side(v):
    """v: (2 sides, offsets in increasing distance, n) ft. Per side: median of the first FIRST_N values with land
    going outward, and the offset where land starts. Land side: land starts closer (ties: higher median).
    Returns (ground, both sides empty)."""
    n = v.shape[2]
    med = np.full((2, n), np.nan)
    first = np.full((2, n), np.inf)
    off = np.asarray(OFFSETS_M)
    for s in (0, 1):
        ok = np.isfinite(v[s])                                  # (offsets, n)
        rank = np.cumsum(ok, axis=0)
        keep = ok & (rank <= FIRST_N)
        cnt = keep.sum(0)
        vals = np.where(keep, v[s], np.nan)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med[s] = np.nanmedian(vals, axis=0)
        has = ok.any(0)
        first[s, has] = off[ok.argmax(0)[has]]
        med[s, cnt == 0] = np.nan
    pick1 = (first[1] < first[0]) | ((first[1] == first[0]) & (med[1] > med[0]))
    side = np.where(pick1, 1, 0)
    return med[side, np.arange(n)], ~np.isfinite(first).any(0)


def main():
    t0 = time.time()
    S = stations()
    print(f"{len(S):,} stations on {S.line.nunique():,} shoreline lines", flush=True)
    ex, ny_ = [], []
    for side in (1, -1):
        for d in OFFSETS_M:
            ex.append(S.x.to_numpy() + side * d * S.nx.to_numpy())
            ny_.append(S.y.to_numpy() + side * d * S.ny.to_numpy())
    E, N = np.concatenate(ex), np.concatenate(ny_)
    v3, inside = sample(E, N)
    v = v3.reshape(2, len(OFFSETS_M), len(S)) / FT   # ft NAVD88
    g, empty3 = land_side(v)
    src = np.where(np.isfinite(g), "3dep_land_side", "none").astype(object)
    # NOAA only where the station's points are outside the 3DEP tiles, not where 3DEP is empty (water)
    outside = ~inside.reshape(2, len(OFFSETS_M), len(S)).all(axis=(0, 1))
    miss = np.flatnonzero(empty3 & outside)
    if len(miss):
        pts = np.zeros((2, len(OFFSETS_M), len(S)), bool)
        pts[:, :, miss] = True
        vn = np.full(v.shape, np.nan)
        flat = pts.reshape(-1)
        vn.reshape(-1)[flat] = sample_noaa(E[flat], N[flat]) / FT
        gn, _ = land_side(vn)
        use = miss[np.isfinite(gn[miss])]
        g[use] = gn[use]
        src[use] = "noaa_3m_land_side"
    # stations with no land within 100 m on either side are skipped (D-234), not filled from a neighbour
    src[~np.isfinite(g)] = "skipped_no_land"
    out = pd.DataFrame({"line": S.line, "s_m": S.s.round(2), "x_utm": S.x.round(2), "y_utm": S.y.round(2),
                        "ground_ft_navd88": np.round(g, 2), "source": src})
    out.to_parquet(paths.SHORE_GROUND_PARQUET, index=False)
    gg = out.ground_ft_navd88.dropna()
    R = {"decision": "D-234", "stations": len(out), "step_m": STEP_M, "offsets_m": [OFFSETS_M[0], OFFSETS_M[-1]], "first_n": FIRST_N,
         "water_ft": WATER_FT, "sample": "3 x 3 median of land cells (>= 3 of 9)", "seconds": round(time.time() - t0),
         "source_counts": out.source.value_counts().to_dict(),
         "ground_ft_navd88": {"p05": round(float(gg.quantile(.05)), 2), "median": round(float(gg.median()), 2),
                              "p95": round(float(gg.quantile(.95)), 2)},
         "both_sides_empty_3dep_share": round(float(np.mean(empty3)), 4), "stations_partly_outside_3dep": int(outside.sum()),
         "dem": "USGS 3DEP 1 m, FL_MiamiDade_D23, NAVD88 (GEOID18); gaps: NOAA SE Florida 3 m DEM, NAVD88"}
    (paths.OUT_BENEFIT / "spec_alignment" / "shore_ground_summary.json").write_text(json.dumps(R, indent=2))
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main()
