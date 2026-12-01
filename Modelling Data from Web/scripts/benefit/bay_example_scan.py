"""Candidate Example 1 walls away from the Atlantic beach front (analysis only, nothing in the tool changes).

    /Users/.../Climate-Resilience---Miami-Dade/.venv/bin/python -I scripts/benefit/bay_example_scan.py

Every 550 ft stretch of FEMA 2027 coastal shoreline (the line the What-If tool places walls on) on Biscayne
Bay, Card Sound, Florida Bay and Manatee Bay; the Atlantic Ocean lines are left out. Canal and marina edges
are not on that line, so they are not wall locations in the model (D-202). Stretch centres every STEP_M
metres; a stretch is kept if any wet building with a coastal level and ground below 8 ft has its nearest
shoreline point on it. Each kept stretch is run in Module C with a top of 6, 7 and 8 ft NAVD88.

Cost as in the What-If tool: $3,500 per ft (550 ft: $1,925,000), 50 years, maintenance 1% a year, 7%
(benefit per dollar from typical_projects_part2.ratio, the same formula as the browser). Ground at the wall
by the D-227 rule (points between the wall's ends). Nearest SCALE-R database seawall project (part1_projects.csv, type seawall, usable
location) and its distance.

Writes outputs/benefit/typical_projects/bay_example_scan.csv and bay_example_scan_top.json.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
from shapely import LineString, Point, distance, points
from shapely.ops import substring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import typical_projects_part2 as tp  # noqa: E402
from progress import Progress  # noqa: E402

LENGTH_FT = 550
COST = LENGTH_FT * 3500.0
STEP_M = 100.0
TOPS = (6.0, 7.0, 8.0)
SEPARATION_M = 500.0      # picks closer than this to a better pick are the same place
NEAR_PROJECT_M = 500.0
OUTF = tp.OUT / "bay_example_scan.csv"


def main():
    t0 = time.time()
    tp.P = Progress("bay example scan")
    E = tp.Engine()
    M, A, B = E.M, E.M.A, E.M.B
    L = LENGTH_FT * tp.FT
    bay = E.base[E.base.WTR_NM != "Atlantic Ocean"]
    keep = M.wet & A.wse_coastal_p01.notna().to_numpy() & (A.shore_dist_m.to_numpy() <= 2000) \
        & (A.ground_elev_ft_navd88.to_numpy() < max(TOPS))
    tree = cKDTree(np.c_[A.shore_x.to_numpy()[keep], A.shore_y.to_numpy()[keep]])
    rows = []
    for k, g in bay.geometry.items():
        if g.length < L:
            continue
        for s in np.arange(L / 2, g.length - L / 2 + 1, STEP_M):
            c = g.interpolate(s)
            if tree.query_ball_point([c.x, c.y], r=L / 2):
                rows.append({"line": k, "water": bay.WTR_NM[k], "station": s, "x": c.x, "y": c.y})
    st = pd.DataFrame(rows)
    print(f"{len(st):,} bay stretches with low wet buildings near them", flush=True)
    to_ll = Transformer.from_crs("EPSG:26917", "EPSG:4326", always_xy=True)
    d = pd.read_csv(tp.OUT / "part1_projects.csv")
    proj = d[d.type.eq("seawall") & d.location_usable].copy()
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:26917", always_xy=True)
    px, py = to_utm.transform(proj.Longitude.to_numpy(), proj.Latitude.to_numpy())
    ppts = points(np.c_[px, py])
    out = []
    tp.P.start("bay stretches", total=len(st))
    for n, (_, p) in enumerate(st.iterrows(), 1):
        seg = substring(E.base.geometry[int(p.line)], p.station - L / 2, p.station + L / 2)
        line = [to_ll.transform(*c) for c in seg.coords]
        r = {"line": int(p.line), "water": p.water, "station": p.station, "x": p.x, "y": p.y}
        for top in TOPS:
            res, per = M.seawall(line, top)
            red = per.eyd_mid_before - per.eyd_mid_after
            a = res["losses_avoided_per_year"]
            r[f"avoided_mid_{top:g}"] = a["mid"]
            r[f"avoided_low_{top:g}"] = a["low"]
            r[f"avoided_high_{top:g}"] = a["high"]
            r[f"buildings_{top:g}"] = res["buildings_protected"]
            r[f"residents_{top:g}"] = float(E.res.reindex(per.fd_id[red > 0]).sum())
            r[f"bcr_{top:g}"] = tp.ratio("seawall", a["mid"], COST)
        gw = M.wall_ground(line)
        g_, nst, how = gw["ground_median"], gw["points"], gw["how"]
        dd = distance(ppts, seg)
        j = int(np.argmin(dd))
        lon, lat = to_ll.transform(p.x, p.y)
        r.update({"ground_ft": g_, "ground_stations": nst, "ground_how": how, "lon": lon, "lat": lat,
                  "place": E.place_of(p.x, p.y), "nearest_project": proj.Project_ID.iloc[j],
                  "nearest_project_name": proj.Project_Name.iloc[j], "nearest_project_place": proj.Jurisdiction.iloc[j], "nearest_project_m": float(dd[j]),
                  "line_lonlat": json.dumps([[round(a_, 6), round(b_, 6)] for a_, b_ in line])})
        out.append(r)
        if n % 50 == 0:
            tp.P.update(n)
    tp.P.end()
    R = pd.DataFrame(out)
    R.to_csv(OUTF, index=False)

    def top5(df, by):
        picks = []
        for _, r in df.sort_values(by, ascending=False).iterrows():
            if all(np.hypot(r.x - q.x, r.y - q.y) >= SEPARATION_M for q in picks):
                picks.append(r)
            if len(picks) == 5:
                break
        return [{k: (v if not isinstance(v, np.generic) else v.item()) for k, v in q.items() if k != "line_lonlat"} for q in picks]

    S = {"stretches": len(R), "cost": COST, "step_m": STEP_M, "seconds": round(time.time() - t0),
         "pay_back_count": {f"{t:g}": int((R[f"bcr_{t:g}"] >= 1).sum()) for t in TOPS},
         "top5_by_bcr_6": top5(R, "bcr_6"), "top5_by_bcr_7": top5(R, "bcr_7"), "top5_by_bcr_8": top5(R, "bcr_8"),
         "top5_near_project_by_bcr_6": top5(R[R.nearest_project_m <= NEAR_PROJECT_M], "bcr_6"),
         "top5_near_project_by_bcr_8": top5(R[R.nearest_project_m <= NEAR_PROJECT_M], "bcr_8")}
    (tp.OUT / "bay_example_scan_top.json").write_text(json.dumps(S, indent=1, default=float))
    print(json.dumps({k: v for k, v in S.items() if not k.startswith("top5")}, indent=1))
    tp.P.finish()


if __name__ == "__main__":
    main()
