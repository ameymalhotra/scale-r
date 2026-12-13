"""Old (NSI 2026) vs new (2020 Census blocks, D-236) residents protected in representative What-If scenarios.

    .venv/bin/python -I "Modelling Data from Web/scripts/benefit/compare_population_scenarios.py"

Every scenario keeps its wall, homes, heights, flood levels and thresholds identical; only the population changes.
Residents protected:
  nsi_tool        what the tool showed before D-236: NSI residents_night summed over protected NSI records
  nsi_building    NSI residents_night summed over every record of each protected physical building (same counting
                  rule as the new figure, so the method effect is separated from the counting fix)
  block2020       new: 2020 block residents of each protected physical building, counted once (spatially allocated
                  residents only; unallocated block residents are never in any building)
  alt_taxroll     sensitivity: household weights from tax roll NO_RES_UNTS split by NSI units within the parcel
  alt_floorarea   sensitivity: household weights = floor area / county median floor area per unit of the NSI type
Areas: 1 km squares (UTM 17N) chosen by the building mix of their flooding records; the area scenario raises every
flooding record in the square by 3 ft (a uniform diagnostic, not a tool preset). Tool scenarios: Example B1 seawall,
examples E4 and E8, and the tool's "raise the 50 most damaged single-family homes" in the single-family square.
Writes outputs/block_population/scenario_comparison.csv and .json.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import module_c_projects as mc  # noqa: E402

CELL_M = 1000.0
RAISE_FT = 3.0


def alt_weights(P, B, blocks):
    """Household residents per record under two alternative weightings (GQ residents kept as in the main run)."""
    d = P.merge(B, on="fd_id", how="left")
    comp = d.hh_component & d.eligible & d.census_block_geoid_2020.notna()
    nsi_u = d.resunits.where(d.resunits > 0, 0.0).astype(float)
    par = d.parcel_geo_id.where(d.parcel_match.eq("within"))
    ps = nsi_u.where(comp, 0.0).groupby(par).transform("sum")
    dor = d.no_res_unts_parcel.astype(float)
    w_tax = np.where(comp & (dor > 0) & (ps > 0), dor * nsi_u / ps.replace(0, np.nan), np.where(comp, d.population_weight, 0.0))
    known = comp & (nsi_u > 0) & (d.sqft > 0)
    med = (d.sqft[known] / nsi_u[known]).groupby(d.occ[known]).median()
    w_area = np.where(comp & (d.sqft > 0), d.sqft / d.occ.map(med).fillna((d.sqft[known] / nsi_u[known]).median()), 0.0)
    hh = d.census_block_geoid_2020.map(blocks.set_index("census_block_geoid_2020").household_pop).fillna(0).to_numpy(float)
    out = {}
    for name, w in (("alt_taxroll", w_tax), ("alt_floorarea", w_area)):
        w = np.nan_to_num(np.asarray(w, float))
        s = pd.Series(w).groupby(d.census_block_geoid_2020.to_numpy()).transform("sum").to_numpy()
        rec = np.where(s > 0, hh * w / np.where(s > 0, s, 1), 0.0) + d.residents_gq_2020.fillna(0).to_numpy()   # carrier GQ
        out[name] = pd.Series(rec, index=d.fd_id).groupby(d.physical_building_id.to_numpy()).sum()
        out[name + "_county"] = float(rec.sum())
    return out


def main():
    import census_blocks_2020 as cb
    M = mc.Model()
    A = M.A
    P = pd.read_parquet(paths.BLOCK_POP_BUILDINGS_PARQUET)
    B = pd.read_parquet(paths.BUILDINGS_PARQUET, columns=["fd_id", "resunits", "sqft", "parcel_geo_id", "parcel_match", "no_res_unts_parcel"])
    P["occ"] = P.occtype.str.split("-").str[0]
    blocks = cb.load_pl_blocks()
    alt = alt_weights(P, B, blocks)
    nsi = A.set_index("fd_id").residents_night
    pb_of = P.set_index("fd_id").physical_building_id
    new_b = P.groupby("physical_building_id").bldg_residents_block2020.first()
    gq_b = P.groupby("physical_building_id").bldg_residents_gq_2020.first()
    fb_b = P.groupby("physical_building_id").bldg_residents_gq_fallback_2020.first()
    nsi_b = P.groupby("physical_building_id").residents_nsi.sum()
    flag_b = P.groupby("physical_building_id").population_allocation_flag.first()
    blk_b = P.groupby("physical_building_id").census_block_geoid_2020.first()
    audit = pd.read_parquet(paths.BLOCK_POP_AUDIT_PARQUET).set_index("census_block_geoid_2020")

    def summarise(name, kind, per, note=""):
        red = per.eyd_mid_before - per.eyd_mid_after
        recs = per.fd_id[red > 0]
        pbs = pd.Index(pb_of.reindex(recs).dropna().astype("int64").unique())
        new = float(new_b.reindex(pbs).sum())
        old_tool = float(nsi.reindex(recs).sum())
        blks = blk_b.reindex(pbs).dropna().unique()
        a = audit.reindex(blks)
        return {"scenario": name, "kind": kind, "physical_buildings_protected": int(len(pbs)), "records_protected": int(len(recs)),
                "nsi_tool": old_tool, "nsi_building": float(nsi_b.reindex(pbs).sum()), "block2020": new,
                "abs_diff_vs_tool": new - old_tool, "pct_diff_vs_tool": (100 * (new - old_tool) / old_tool) if old_tool else None,
                "abs_diff_vs_nsi_building": new - float(nsi_b.reindex(pbs).sum()),
                "alt_taxroll": float(alt["alt_taxroll"].reindex(pbs).sum()), "alt_floorarea": float(alt["alt_floorarea"].reindex(pbs).sum()),
                "gq_residents": float(gq_b.reindex(pbs).sum()), "gq_via_residential_fallback": float(fb_b.reindex(pbs).sum()),
                "buildings_built_after_2020": int((flag_b.reindex(pbs) == "zero_built_after_2020").sum()),
                "buildings_unavailable": int(flag_b.reindex(pbs).astype(str).str.startswith("unavailable").sum()),
                "blocks_touched": int(len(blks)), "blocks_touched_with_unallocated": int(((a.unalloc_household + a.unalloc_gq) > 0).sum()),
                "blocks_touched_large_hu_discrepancy": int(a.hu_large_discrepancy.sum()), "note": note}

    rows = []
    ex = {e["id"]: e for e in json.loads((paths.ADMIN_WHAT_IF_DIR / "examples.json").read_text())}
    r, per = M.seawall(ex["B1"]["line"], ex["B1"]["crest_ft"])
    rows.append(summarise("B1 seawall, Miami Beach bayfront near Maurice Gibb Park (+7 ft)", "seawall (tool example)", per))
    for k in ("E4", "E8"):
        r, per = M.elevate(ex[k]["fd_ids"], ex[k]["raise_ft"])
        rows.append(summarise(f"{k} {ex[k]['label']} (+{ex[k]['raise_ft']:g} ft)", "raise one home (tool example)", per))

    # areas: 1 km squares by the mix of their flooding records (baseline middle damage > 0)
    wet = M.B.eyd_mid.to_numpy() > 0
    D = pd.DataFrame({"fd_id": A.fd_id, "pb": pb_of.reindex(A.fd_id).to_numpy(), "occ": A.occtype.str.split("-").str[0],
                      "units": A.resunits.astype(float), "cx": np.floor(A.x_utm / CELL_M).astype(int), "cy": np.floor(A.y_utm / CELL_M).astype(int)})[wet]
    D["gq"] = D.pb.map(gq_b).fillna(0)
    multi = D.groupby("pb").fd_id.transform("size") > 1
    g = D.assign(res1=D.occ.eq("RES1"), com=D.occ.str.startswith("COM"), mf=np.where(D.occ.isin(["RES3E", "RES3F"]), D.units, 0.0),
                 multi=multi).groupby(["cx", "cy"])
    c = pd.DataFrame({"n": g.size(), "res1": g.res1.mean(), "com": g.com.mean(), "mf": g.mf.sum() / g.units.sum().replace(0, np.nan),
                      "multi": g.multi.sum(), "gq": g.gq.max()})
    big = c[c.n >= 100]
    picks = {"Single-family neighbourhood (highest RES1 share)": big.res1.idxmax(),
             "Dense multifamily (highest share of units in RES3E/F)": c[c.n >= 50].mf.idxmax(),
             "Commercial district (highest COM share)": c[c.n >= 50].com.idxmax(),
             "Mixed-use (most records in multi-use buildings)": c.multi.idxmax(),
             "Group quarters (square with the largest GQ building)": c.gq.idxmax()}
    for label, (cx, cy) in picks.items():
        ids = D.fd_id[(D.cx == cx) & (D.cy == cy)].tolist()
        r, per = M.elevate(ids, RAISE_FT)
        cc = c.loc[(cx, cy)]
        rows.append(summarise(f"{label}: square {cx}_{cy}, raise all {len(ids)} flooding records +{RAISE_FT:g} ft", "area diagnostic", per,
                              note=f"RES1 share {cc.res1:.2f}, COM share {cc.com:.2f}, RES3E/F unit share {cc.mf:.2f}, records in multi-use buildings {int(cc.multi)}"))
    # the tool's raise-homes mode inside the single-family square: 50 most damaged single-family homes
    cx, cy = picks["Single-family neighbourhood (highest RES1 share)"]
    sel = D[(D.cx == cx) & (D.cy == cy) & D.occ.eq("RES1")].merge(M.B[["fd_id", "eyd_mid"]], on="fd_id").nlargest(50, "eyd_mid")
    r, per = M.elevate(sel.fd_id.tolist(), RAISE_FT)
    rows.append(summarise(f"Raise the 50 most damaged single-family homes, square {cx}_{cy} (+{RAISE_FT:g} ft)", "raise homes (tool mode)", per))

    T = pd.DataFrame(rows)
    out = paths.OUT_BLOCK_POP
    T.to_csv(out / "scenario_comparison.csv", index=False)
    (out / "scenario_comparison.json").write_text(json.dumps({"rows": rows, "county_alt_totals": {k: v for k, v in alt.items() if k.endswith("county")}}, indent=1, default=float))
    pd.set_option("display.width", 250)
    print(T[["scenario", "physical_buildings_protected", "nsi_tool", "nsi_building", "block2020", "pct_diff_vs_tool", "alt_taxroll", "alt_floorarea", "gq_residents"]].round(1).to_string())


if __name__ == "__main__":
    main()
