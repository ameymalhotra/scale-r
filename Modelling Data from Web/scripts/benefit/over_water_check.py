"""Buildings over water: NSI records with no land underneath (D-233). Report only, the model is not changed.

A record counts as "over water" when
  (a) the USGS 3DEP 1 m ground is blank or at/below 1.0 ft NAVD88, and
  (b) it is inside FEMA open water (2027 zone OPEN WATER, or the 2009 NFHL zone OPEN WATER).
Also reports one named record (default fd_id 100198351, the Stiltsville-area GOV1 record) in full:
NSI fields, ground and floor used, FEMA zones and BFE, water level per storm (as Module B uses it, after the
FEMA extent cap of D-170) and the uncapped coastal level, and whether the export marks it dry.

Usage: python over_water_check.py [--data-dir DIR] [--fd-id N]
  DIR defaults to paths.BENEFIT_DIR (needs module_a_depth.parquet, module_b_eyd.parquet, ground_3dep.parquet,
  buildings.parquet). Writes over_water_check.json next to this script's outputs (paths.ANALYSIS_DIR) or prints it.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import module_b_eyd as mb  # noqa: E402

LOW_FT = 1.0   # "at or below about 1 ft NAVD88" (Amey, 2026-12-01): roughly mean higher high water in Biscayne Bay


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=paths.BENEFIT_DIR)
    ap.add_argument("--fd-id", type=int, default=100198351)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    d = a.data_dir

    A = pd.read_parquet(d / "module_a_depth.parquet")
    A["stories"] = A.num_story.clip(upper=60) if "stories" not in A else A.stories
    Bm = pd.read_parquet(d / "module_b_eyd.parquet", columns=["fd_id", "eyd_low", "eyd_mid", "eyd_high"])
    assert (A.fd_id.to_numpy() == Bm.fd_id.to_numpy()).all()
    G = pd.read_parquet(d / "ground_3dep.parquet").set_index("fd_id")
    NSI = pd.read_parquet(d / "buildings.parquet", columns=["fd_id", "firmzone", "nsi_ground_elev_ft", "ftprntsrc",
                                                            "bldgtype", "parcel_geo_id", "dor_uc_mode",
                                                            "ground_elev_filled", "ground_source"]).set_index("fd_id")

    ground = A.ground_elev_ft_navd88.to_numpy(float)
    wet = np.zeros(len(A), bool)
    w_ev = {}
    for ev in mb.EVENTS:
        w, _ = mb.levels(A, ev)
        w_ev[ev] = w
        wet |= w > ground                                   # same test as export_what_if.py ("dry" = never wet)

    g3 = G.ground_elev_ft_3dep.reindex(A.fd_id).to_numpy(float)
    low = np.isnan(g3) | (g3 <= LOW_FT)
    ow27 = A.zone27.eq("OPEN WATER").to_numpy()
    ow09 = A.fema_zone.eq("OPEN WATER").to_numpy()
    nsi_ow = NSI.firmzone.reindex(A.fd_id).eq("OPEN WATER").to_numpy()
    val = (A.val_struct + A.val_cont).to_numpy(float)
    eyd = Bm.eyd_mid.to_numpy(float)

    def summary(m):
        return {"records": int(m.sum()), "value_struct_plus_contents_usd": round(float(val[m].sum()), 0),
                "wet_in_at_least_one_storm_today": int((m & wet).sum()),
                "expected_yearly_damage_mid_usd": round(float(eyd[m].sum()), 0),
                "fd_ids": A.fd_id[m].astype(int).tolist()[:50],
                "occtype": A.occtype[m].value_counts().to_dict()}

    out = {
        "rule": f"3DEP ground blank or <= {LOW_FT} ft NAVD88 AND FEMA open water",
        "over_water_2027_or_2009": summary(low & (ow27 | ow09)),
        "over_water_2027": summary(low & ow27),
        "context": {
            "all_records": int(len(A)),
            "zone27_open_water": int(ow27.sum()), "zone2009_open_water": int(ow09.sum()),
            "nsi_firmzone_open_water": int(nsi_ow.sum()),
            "3dep_blank": int(np.isnan(g3).sum()), "3dep_le_1ft": int((g3 <= LOW_FT).sum()),
            "ground_used_blank": int(np.isnan(ground).sum()),
            "ground_used_blank_and_dry": int((np.isnan(ground) & ~wet).sum()),
            "3dep_blank_or_le_1ft_any_zone": summary(low),
        },
    }

    r = A[A.fd_id == a.fd_id]
    if len(r):
        i = r.index[0]
        n = NSI.loc[a.fd_id]
        out["record"] = {
            "fd_id": a.fd_id, "lon": float(A.lon[i]), "lat": float(A.lat[i]), "occtype": A.occtype[i],
            "stories": int(A.num_story[i]), "found_type": A.found_type[i], "found_ht_ft": float(A.found_ht[i]),
            "sqft": float(A.sqft[i]), "footprint_source": n.ftprntsrc, "val_struct": float(A.val_struct[i]),
            "val_cont": float(A.val_cont[i]), "residents_night": float(A.residents_night[i]),
            "nsi_firmzone": n.firmzone, "nsi_ground_elev_ft": float(n.nsi_ground_elev_ft),
            "parcel_geo_id": n.parcel_geo_id, "dor_use_code": n.dor_uc_mode, "tract": A.GEOID_tract[i],
            "ground_3dep_ft": None if np.isnan(g3[i]) else float(g3[i]),
            "ground_noaa_ft": None if pd.isna(A.ground_elev_ft_noaa[i]) else float(A.ground_elev_ft_noaa[i]),
            "ground_used_ft": None if np.isnan(ground[i]) else float(ground[i]),
            "ground_filled_for_floor": int(n.ground_elev_filled),
            "ground_fill_value_ft": round(float(A.ffe_ft_navd88[i] - 0.8), 3) if A.ffe_rule[i] == "foundation_only" else None,
            "county_median_ground_ft": round(float(np.nanmedian(ground)), 3),
            "floor_ft_navd88": float(A.ffe_ft_navd88[i]), "floor_rule": A.ffe_rule[i],
            "floor_estimated": int(A.ffe_estimated[i]),
            "zone27": A.zone27[i], "bfe27_ft": None if pd.isna(A.bfe27_ft[i]) else float(A.bfe27_ft[i]),
            "zone2009": A.fema_zone[i],
            "water_level_used_ft": {ev: (None if not np.isfinite(w_ev[ev][i]) else float(w_ev[ev][i])) for ev in mb.EVENTS},
            "coastal_level_uncapped_ft": {ev: float(A[f"wse_coastal_uncapped_{ev}"][i]) for ev in mb.EVENTS},
            "shore_dist_m": float(A.shore_dist_m[i]),
            "dry_in_every_storm": bool(not wet[i]),
            "eyd_mid_usd": float(eyd[i]),
        }
    txt = json.dumps(out, indent=2, default=str)
    if a.out:
        a.out.write_text(txt)
    print(txt)


if __name__ == "__main__":
    main()
