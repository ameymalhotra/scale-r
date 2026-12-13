"""Shoreline ground (D-234): sensitivity to the water cutoff and the search distance, countywide. Analysis only.

    .venv/bin/python -I scripts/benefit/shore_ground_sensitivity.py

Same stations and method as build_shore_ground.py (D-234): each sample is the median of the 3 x 3 cells above the
cutoff (at least 3 of 9), on each side the median of the first FIRST_N samples with land, the side where land starts
closer; NOAA 3 m (one cell) only for stations whose points fall outside the 3DEP tiles; no land within the search
distance on either side = skipped. Varied one at a time (the user's design): cutoff 0.5 and 1.5 ft at 100 m;
search distance 50 and 200 m at 1.0 ft.
The 1.0 ft / 100 m case is the method adopted in D-234 and must equal shore_ground_3dep.parquet (checked).
Also compares the adopted case with the method before D-234 (shore_ground_3dep_before_d234.parquet).

Writes outputs/benefit/spec_alignment/shore_ground_sensitivity.json and .parquet (ground per station and run, in
build order).
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
from build_shore_ground import BLOCK, FIRST_N, NOAA_WATER, stations  # noqa: E402
from compare_dem import ENV, FT, tile_urls  # noqa: E402

BASE = (1.0, 100)
RUNS = [BASE, (0.5, 100), (1.5, 100), (1.0, 50), (1.0, 200)]   # one at a time
OFFSETS = np.arange(2.0, 201.0, 2.0)
OUT = paths.OUT_BENEFIT / "spec_alignment" / "shore_ground_sensitivity.json"


def raw_3dep(e, n):
    """The 9 cells (m, NaN where empty) around each point, shape (9, n), and whether it is inside the 3DEP tiles."""
    tile = np.array(["x%dy%d" % (int(a // 10000), int(np.ceil(c / 10000))) for a, c in zip(e, n)])
    urls = tile_urls()
    tf = {}
    with rasterio.Env(**ENV):
        for k in np.unique(tile):
            if k in urls:
                with rasterio.open("/vsicurl/" + urls[k]) as r:
                    tf[k] = (r.transform, r.nodata)
    row = np.full(len(e), -1); col = np.full(len(e), -1)
    for k, (T, _) in tf.items():
        m = tile == k
        c, r_ = ~T * (e[m], n[m])
        row[m], col[m] = np.floor(r_).astype(int), np.floor(c).astype(int)
    ok = (row >= 0) & (col >= 0) & np.isin(tile, list(tf))
    key = pd.Series(np.where(ok, [f"{t}|{r // BLOCK}|{c // BLOCK}" for t, r, c in zip(tile, row, col)], ""))
    groups = key[ok].groupby(key[ok]).indices
    idx_all = np.flatnonzero(ok)
    out = np.full((9, len(e)), np.nan, dtype=np.float32)
    print(f"{len(groups):,} blocks for {ok.sum():,} points", flush=True)

    def read_block(k):
        loc = idx_all[groups[k]]
        t, br, bc = k.split("|"); br, bc = int(br), int(bc)
        nod = tf[t][1]
        for attempt in range(5):
            try:
                with rasterio.Env(**ENV), rasterio.open("/vsicurl/" + urls[t]) as r:
                    a = r.read(1, window=Window(bc * BLOCK - 1, br * BLOCK - 1, BLOCK + 2, BLOCK + 2), boundless=True, fill_value=nod).astype(float)
                a[(a == nod) | (a < -50)] = np.nan
                rr = row[loc] - br * BLOCK + 1; cc = col[loc] - bc * BLOCK + 1
                return loc, np.stack([a[rr + i, cc + j] for i in (-1, 0, 1) for j in (-1, 0, 1)])
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(4 * (attempt + 1))

    done = 0; t0 = time.time()
    with ThreadPoolExecutor(max_workers=16) as ex:
        for loc, w in ex.map(read_block, list(groups)):
            out[:, loc] = w
            done += 1
            if done % 1000 == 0:
                print(f"{done:,}/{len(groups):,} blocks, {time.time() - t0:.0f}s", flush=True)
    return out, ok


def sample_values(cells_m, cutoff_ft):
    """Median of the cells above the cutoff, where at least 3 of 9 are; ft."""
    c = np.where(cells_m > cutoff_ft * FT, cells_m, np.nan)
    cnt = np.isfinite(c).sum(0)
    v = np.full(c.shape[1], np.nan, dtype=np.float32)
    ok = cnt >= 3
    v[ok] = np.nanmedian(c[:, ok], 0) / FT
    return v


def land_side(v, offs):
    """v (2, len(offs), n) ft -> ground per station (first FIRST_N land samples, closer side; ties: higher)."""
    n = v.shape[2]
    med = np.full((2, n), np.nan); first = np.full((2, n), np.inf)
    for s in (0, 1):
        ok = np.isfinite(v[s]); rank = np.cumsum(ok, 0); keep = ok & (rank <= FIRST_N)
        kv = np.where(keep, v[s], np.nan)
        has = keep.any(0)
        med[s, has] = np.nanmedian(kv[:, has], 0)
        first[s, has] = offs[ok.argmax(0)[has]]
    pick1 = (first[1] < first[0]) | ((first[1] == first[0]) & (med[1] > med[0]))
    return med[np.where(pick1, 1, 0), np.arange(n)]


def main():
    from build_shore_ground import sample_noaa
    S = stations()
    n = len(S)
    E, N = [], []
    for side in (1, -1):
        for d in OFFSETS:
            E.append(S.x.to_numpy() + side * d * S.nx.to_numpy()); N.append(S.y.to_numpy() + side * d * S.ny.to_numpy())
    E, N = np.concatenate(E), np.concatenate(N)
    cells, inside = raw_3dep(E, N)
    outside = ~inside.reshape(2, len(OFFSETS), n).all(axis=(0, 1))
    # NOAA (one cell) for stations partly outside the 3DEP tiles, as build_shore_ground (read once, to 200 m)
    miss_pts = np.zeros((2, len(OFFSETS), n), bool); miss_pts[:, :, outside] = True
    noaa = np.full(2 * len(OFFSETS) * n, np.nan)
    flat = miss_pts.reshape(-1)
    noaa[flat] = sample_noaa(E[flat], N[flat], water_ft=None) / FT   # no cutoff here: each run applies its own (PR #15 review)
    noaa[noaa < NOAA_WATER / FT] = np.nan
    noaa = noaa.reshape(2, len(OFFSETS), n)
    res = {}
    for c in sorted({c for c, _ in RUNS}):
        v = sample_values(cells, c).reshape(2, len(OFFSETS), n)
        vn = np.where(noaa > c, noaa, np.nan)
        for d in sorted({d for cc, d in RUNS if cc == c}):
            m = OFFSETS <= d
            g = land_side(v[:, m], OFFSETS[m])
            gn = land_side(vn[:, m], OFFSETS[m])
            use = ~np.isfinite(g) & outside & np.isfinite(gn)     # NOAA only where 3DEP does not cover the points
            g[use] = gn[use]
            res[(c, d)] = g
    # per-station ground of every run (private output, for the wall-level sensitivity)
    pd.DataFrame({f"g_{c}ft_{d}m": res[(c, d)] for (c, d) in RUNS}).to_parquet(OUT.with_suffix(".parquet"), index=False)
    base = res[BASE]
    built = pd.read_parquet(paths.SHORE_GROUND_PARQUET).ground_ft_navd88.to_numpy(float)
    check = {"stations": n, "base_equals_build": bool(np.allclose(np.round(base, 2), built, equal_nan=True, atol=0.011)),
             "max_abs_diff_vs_build_ft": float(np.nanmax(np.abs(np.round(base, 2) - built)))}

    def compare(a, b):
        both = np.isfinite(a) & np.isfinite(b)
        dif = np.abs(a[both] - b[both])
        ch = dif > 0.005
        return {"skipped": int((~np.isfinite(b)).sum()), "valued_both": int(both.sum()),
                "changed_value": int(ch.sum()), "share_changed_pct": round(100 * float(ch.mean()), 1),
                "median_abs_change_ft_of_changed": round(float(np.median(dif[ch])), 2) if ch.any() else 0.0,
                "p90_abs_change_ft_of_changed": round(float(np.percentile(dif[ch], 90)), 2) if ch.any() else 0.0,
                "newly_skipped": int((np.isfinite(a) & ~np.isfinite(b)).sum()),
                "newly_valued": int((~np.isfinite(a) & np.isfinite(b)).sum())}

    out = {"decision": "D-234", "base": {"cutoff_ft": BASE[0], "search_m": BASE[1]}, "check": check,
           "base_skipped": int((~np.isfinite(base)).sum()),
           "variants_vs_base": {f"cutoff {c} ft, search {d} m": compare(base, g) for (c, d), g in res.items() if (c, d) != BASE}}
    before = pd.read_parquet(paths.BENEFIT_DIR / "shore_ground_3dep_before_d234.parquet").ground_ft_navd88.to_numpy(float)
    out["adopted_vs_before_d234"] = compare(before, base)
    out["before_d234_points_at_0_2_ft"] = int(np.isclose(before, 0.2, atol=0.005).sum())
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
