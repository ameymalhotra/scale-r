"""Checks for the bay-side Example 1 and the wall ground rule (D-226). Analysis only.

    /Users/.../Climate-Resilience---Miami-Dade/.venv/bin/python -I scripts/benefit/seawall_example_checks.py

1. Measuring points per wall under the old rule (points within 15 m of the wall, D-222) and the new rule
   (points between the wall's two ends along the shoreline, D-226), for the old and new Example 1 and the 10
   typical walls; median ground and height above ground of a 6 ft NAVD88 top under each.
2. FEMA's storm water levels (10, 25, 50, 100, 500-year; highest coastal source, ft NAVD88) at the buildings
   behind the wall for the new Example 1 stretch and the best bay stretch (#1, D-225), and which storms a 6, 7
   and 8 ft top keeps out (a storm is kept out at a building when its level is below the top).
Writes outputs/benefit/typical_projects/seawall_example_checks.json.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely import LineString, distance, points

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import module_b_eyd as mb  # noqa: E402
import module_c_projects as mc  # noqa: E402

OUT = paths.OUT_BENEFIT / "typical_projects" / "seawall_example_checks.json"
TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:26917", always_xy=True)
NEW_EX1 = (25.7894, -80.1447)
BAY_BEST = (25.7843, -80.1439)
STORMS = {"p10": "10-year", "p04": "25-year", "p02": "50-year", "p01": "100-year", "p002": "500-year"}


def old_rule(M, line, radius=15.0):
    S = M.shore
    wall = LineString(np.c_[TO_UTM.transform(*np.array(line).T)])
    d = distance(points(np.c_[S["x"], S["y"]]), wall)
    n = d <= radius
    return int(n.sum()), (float(np.median(S["ground"][n])) if n.any() else None)


def scan_line(lat, lon):
    R = pd.read_csv(paths.OUT_BENEFIT / "typical_projects" / "bay_example_scan.csv")
    r = R.iloc[int(np.argmin(np.hypot(R.lat - lat, R.lon - lon)))]
    return json.loads(r.line_lonlat), r


def storm_levels(M, line, tops=(6.0, 7.0, 8.0)):
    t, _ = M.seawall_reasons(line, max(tops))
    behind = t[t.reason.isin(["protected", "overtopped"])].fd_id
    A = M.A.set_index("fd_id").loc[behind]
    out = {"buildings_behind_wall": int(pd.unique(M.bldg_of.reindex(behind)).size), "storms": {}}
    for ev, name in STORMS.items():
        lv = np.full(len(A), -np.inf)
        for src in mb.COASTAL:
            lv = np.fmax(lv, np.nan_to_num(A[f"wse_{src}_{ev}"].to_numpy(float), nan=-np.inf))
        ok = np.isfinite(lv)
        v = lv[ok]
        row = {"median_ft": round(float(np.median(v)), 2), "min_ft": round(float(v.min()), 2), "max_ft": round(float(v.max()), 2)}
        for top in tops:
            row[f"kept_out_by_{top:g}ft_share"] = round(float(np.mean(v < top)), 3)
        out["storms"][name] = row
    return out


def main():
    M = mc.Model()
    R = {"rules": [], "storm_levels": {}}
    walls = []
    ex = json.loads((paths.ADMIN_WHAT_IF_DIR / "examples.json").read_text())
    old_ex = next(e for e in ex if e["kind"] == "seawall")
    walls.append(("Old Example 1 (Miami Beach ocean front)", old_ex["line"], 6.0))
    new_line, _ = scan_line(*NEW_EX1)
    walls.append(("New Example 1 (Miami Beach bayfront, 355 m from SCALER-0734)", new_line, 7.0))
    fx = json.loads((paths.ADMIN_WHAT_IF_DIR / "parity_fixture.json").read_text())
    for n in range(1, 11):
        r = next(q for q in fx["runs"] if q["id"] == f"typical S{n} +6 ft")
        walls.append((f"Typical S{n}", r["line"], 6.0))
    for name, line, top in walls:
        n_old, g_old = old_rule(M, line)
        g = M.wall_ground(line, top)
        R["rules"].append({"wall": name, "top_ft": top, "old_points": n_old, "old_median_ground": g_old,
                           "new_points": g["points"], "new_how": g["how"], "new_median_ground": g["ground_median"],
                           "new_min_ground": g["ground_min"], "new_max_ground": g["ground_max"],
                           "height_median_old": None if g_old is None else top - g_old, "height_median_new": g.get("height_median"),
                           "height_range_new": [g.get("height_min"), g.get("height_max")],
                           "top_below_ground_somewhere": g.get("top_below_ground_somewhere")})
    best_line, _ = scan_line(*BAY_BEST)
    R["storm_levels"]["new_example_1"] = storm_levels(M, new_line)
    R["storm_levels"]["bay_stretch_1"] = storm_levels(M, best_line)
    R["new_example_1_line"] = new_line
    OUT.write_text(json.dumps(R, indent=1, default=float))
    print(json.dumps(R["rules"], indent=0, default=float)[:100])


if __name__ == "__main__":
    main()
