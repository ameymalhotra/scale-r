"""Admin Flood What-If: Python answers for the browser parity test (D-200).

    /Users/.../Climate-Resilience---Miami-Dade/.venv/bin/python -I scripts/benefit/what_if_parity_fixture.py

Reruns every Part 2 project (D-197, D-198) directly in Module C and writes the inputs and Python's damage
avoided (low, middle, high) to outputs/admin_data/what_if/parity_fixture.json (private, git-ignored):
- typical seawall, 10 placements, crest +6 and +8 ft;
- typical FEMA elevation, 10 placements (most damaged home), plus the 5th and 10th home, and the
  Elevate Florida case (10 homes); raise 3 ft;
- real projects: shoreline seawalls that run (stated or assumed crest, and +8 ft), port bulkheads,
  and the Miami Beach elevation SCALER-0684;
- the two coastline-scan stretches with the largest losses avoided;
- walls set by height above the ground at the wall (D-222): the 10 typical placements and the Example 1
  stretch at 3 ft above ground, with Python's ground at the wall.
src/admin/viz/whatif/whatIfParity.test.js reruns each in the browser engine.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from shapely.ops import substring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import typical_projects_part2 as tp  # noqa: E402
import module_c_projects as mc  # noqa: E402
from progress import Progress  # noqa: E402

OUT = paths.ADMIN_WHAT_IF_DIR / "parity_fixture.json"


def main():
    tp.P = Progress("what-if parity fixture")
    E = tp.Engine()
    M, A = E.M, E.M.A
    runs = []

    def wall(rid, line, crest=None, height=None):
        # also the reason for every flooding building near the wall, for the explanation layer parity check (D-204)
        extra = {}
        if height is not None:          # height above the ground at the wall (D-222)
            base, n, how = M.wall_base(line)
            crest = base + height
            extra = {"height_ft": float(height), "ground_at_wall_python": base, "ground_stations_python": n, "ground_how_python": how}
        t, r = M.seawall_reasons(line, crest)
        by_b, mixed = mc.building_reasons(t)   # one reason per building (D-218)
        runs.append({"id": rid, "kind": "seawall", "line": [[float(a), float(b)] for a, b in line], "crest_ft": float(crest),
                     "avoided": r["losses_avoided_per_year"], "buildings_affected_python": r["buildings_affected"],
                     "buildings_protected_python": r["buildings_protected"], "records_affected_python": r["records_affected"],
                     "building_reason_counts": {k: int(v) for k, v in by_b.value_counts().items()}, "mixed_buildings": mixed,
                     "reasons": [[int(f), str(q)] for f, q in zip(t.fd_id, t.reason)], **extra})

    def elev(rid, ids, raise_ft=tp.RAISE):
        r, _ = M.elevate(ids, raise_ft)
        runs.append({"id": rid, "kind": "elevation", "fd_ids": [int(i) for i in ids], "raise_ft": float(raise_ft),
                     "avoided": r["losses_avoided_per_year"], "buildings_affected_python": r["buildings_affected"],
                     "buildings_protected_python": r["buildings_protected"], "records_affected_python": r["records_affected"]})

    # typical seawall placements, rebuilt exactly as in Part 2
    L = 550 * tp.FT
    st = tp.seawall_sites(E, L)
    pick = tp.choose(st, "eyd_on_stretch", "place")
    lines = {}
    for n, (_, p) in enumerate(pick.iterrows(), 1):
        g = E.base.geometry.iloc[int(p.line)]
        seg = substring(g, p.station - L / 2, p.station + L / 2)
        lines[f"S{n}"] = [tp.TO_LL.transform(*c) for c in seg.coords]
    for sid, line in lines.items():
        for crest in (6.0, 8.0):
            wall(f"typical {sid} +{crest:g} ft", line, crest)
        wall(f"typical {sid} 3 ft above ground", line, height=3.0)
    # two strongest coastline-scan stretches
    scan = pd.read_csv(tp.OUT / "part2_seawall_scan.csv").sort_values("avoided_mid", ascending=False).head(2)
    scan_lines = {}
    for k, (_, p) in enumerate(scan.iterrows(), 1):
        g = E.base.geometry.iloc[int(p.line)]
        seg = substring(g, p.station - L / 2, p.station + L / 2)
        scan_lines[k] = ([tp.TO_LL.transform(*c) for c in seg.coords], p.place)
        wall(f"scan best {k} +6 ft", scan_lines[k][0], tp.CREST)
    # typical elevation placements
    b = pd.read_csv(tp.OUT / "part2_typical_placements.csv", dtype={"tract": str})
    fema = b[b.case.str.startswith("typical elevation")]
    for _, p in fema.iterrows():
        mask = A.GEOID_tract.to_numpy() == p.tract
        ids, _ = E.top_homes(mask, 1)
        elev(f"typical {p.id} home 1", ids)
        for rank in (5, 10):
            ids, _ = E.top_homes(mask, 1, start=rank - 1)
            elev(f"typical {p.id} home {rank}", ids)
        ids, _ = E.top_homes(mask, 10)
        elev(f"Elevate Florida {p.id} 10 homes", ids)
    # real projects (Part 2A)
    d = pd.read_csv(tp.OUT / "part1_projects.csv")
    s = d[d.type.eq("seawall") & d.location_usable & d.cost_usable].copy()
    s["group"] = s.subtype.fillna("shoreline")
    for _, p in s[s.group.isin(["shoreline", "port bulkhead"])].iterrows():
        x, y = tp.TO_UTM.transform(p.Longitude, p.Latitude)
        want_ft = p.length_ft if pd.notna(p.length_ft) else p.cost_2025 / tp.COST_PER_FT
        line, dist, _, _ = E.wall_line(x, y, want_ft * tp.FT)
        if dist > tp.MAX_SNAP_M:
            continue
        crest = p.crest_ft_navd if pd.notna(p.crest_ft_navd) else tp.CREST
        wall(f"real {p.Project_ID} +{crest:g} ft", line, crest)
        if crest != 8.0:
            wall(f"real {p.Project_ID} +8 ft", line, 8.0)
    ids, _ = E.top_homes(E.place == "Miami Beach", 2)
    elev("real SCALER-0684 2 homes", ids)
    # Examples button in the view: a wall that pays back (the strongest stretch of the coastline scan at +8 ft,
    # D-212), typical elevation in Miami Shores (E4, most damaged home) and a low-damage placement (Brownsville, E8)
    def home(eid):
        ids = next(r["fd_ids"] for r in runs if r["id"] == f"typical {eid} home 1")
        row = A[A.fd_id.isin(ids)].iloc[0]
        return {"fd_ids": ids, "tiles": [f"{int(row.x_utm // 2000)}_{int(row.y_utm // 2000)}"]}
    place = dict(zip(b.id, b.place))
    # the scan names this stretch "Unincorporated Miami-Dade" because the FEMA shoreline runs just outside the city
    # outline, but the wall and every building behind it are on the Miami Beach ocean front (D-212)
    best_line, _ = scan_lines[1]
    wall("example B1 3 ft above ground", best_line, height=3.0)
    # D-222: the example wall is set by its height above the ground at the wall (was a top of +8 ft NAVD88)
    ex = [{"id": "B1", "kind": "seawall", "label": "Seawall on the strongest stretch of coast, Miami Beach (3 ft above ground)", "line": [[float(a), float(c)] for a, c in best_line], "height_ft": 3.0},
          {"id": "E4", "kind": "elevation", "label": f"Typical elevation, {place['E4']} (high damage)", "raise_ft": 3.0, **home("E4")},
          {"id": "E8", "kind": "elevation", "label": f"Typical elevation, {place['E8']} (low damage)", "raise_ft": 3.0, **home("E8")}]
    (paths.ADMIN_WHAT_IF_DIR / "examples.json").write_text(json.dumps(ex, indent=1))
    # countywide: physical buildings among the flooding records the browser has (D-218)
    county = {"flooding_records": int(M.wet.sum()), "flooding_buildings": int(pd.unique(M.bldg[M.wet]).size)}
    OUT.write_text(json.dumps({"about":"Python Module C answers for the browser parity test (D-200). Private, not committed.",
                               "county": county, "runs": runs}, indent=1, default=float))
    print(f"{len(runs)} runs written to {OUT}")
    tp.P.finish()


if __name__ == "__main__":
    main()
