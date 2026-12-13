"""Residents per building from 2020 Census blocks (D-236; method approved by Prof. Praharaj 2026-12-06).

    /Users/.../Climate-Resilience---Miami-Dade/.venv/bin/python -I "Modelling Data from Web/scripts/benefit/build_block_population.py"

Replaces the NSI 2026 nighttime population in the Flood What-If tool with 2020 Census block populations
(P.L. 94-171) distributed over the block's eligible buildings. Published 2020 counts are used as they are
(no scaling to 2025 or 2026). Residents only: no workers, visitors or other daytime population.

Processing order (as required):
  1. physical buildings: NSI records at an identical point are one building (D-218 rule, M11);
  2. 2020 block: point-in-polygon of the NSI point (no footprint polygons are on disk; see notes);
  3. eligibility: residential components, group-quarters (GQ) candidates by P5 category, construction year
     (tax roll ACT_YR_BLT; 2021 or later on a single-building parcel = not in the 2020 baseline);
  4. housing-unit-equivalent (HUE) weights per residential component, method recorded per record;
  5. allocation: household population = P1 - P5 total, by HUE share; GQ population by P5 category to
     compatible buildings (size share), else to residential buildings (flagged), else unallocated;
  6. reconciliation per block: P1 = allocated household + allocated GQ + unallocated household + unallocated GQ.

Outputs:
  data/processed/benefit/block_population_buildings.parquet  one row per NSI record (fd_id), see SCHEMA
  data/processed/benefit/block_population_audit.parquet      one row per 2020 block in Miami-Dade
  outputs/block_population/summary.json, calibration.csv, gq_by_category.csv, h1_by_type.csv

Privacy: owner names and addresses in the tax roll are never read (usecols).
Precision: float64 throughout, no rounding.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import census_blocks_2020 as cb  # noqa: E402

CENSUS_DAY_YEAR = 2020            # Census reference date 1 April 2020
TOL = 1e-6                        # absolute tolerance (persons) for conservation checks, float64 sums
MIN_N = 10                        # minimum comparables for an area-per-unit ratio (calibration rule)
RING_M = 3000.0                   # "neighbouring tracts" step of the calibration: comparables within 3 km
RES_OCC = {"RES1", "RES2", "RES3A", "RES3B", "RES3C", "RES3D", "RES3E", "RES3F"}
GOV_DOR = {"080", "081", "086", "087", "088", "089"}     # DOR land use: governmental and military
COLLEGE_DOR = {"072", "084", "087"}                      # private schools and colleges, public colleges, state (FIU)
NURSING_DOR = {"006", "074", "078"}                      # retirement homes, homes for the aged, sanitariums/rest homes
CHARITY_DOR = {"007", "071", "075"}                      # misc residential (boarding homes), churches, charitable

# P5 category -> (primary rule, secondary rule); each rule: f(occ_base, dor_uc) -> bool (vectorised below)
GQ_RULES = {
    "gq_correctional_adult": ("RES5 on governmental land (080, 081, 086-089)",
                              "any record on governmental land, or 073, 075, 085"),
    "gq_juvenile": ("RES5 on governmental or charitable land (080, 081, 086-089, 075)",
                    "any record on governmental land, or 071, 073, 075, 085"),
    "gq_nursing": ("RES6, or a residential record on 006, 074, 078",
                   "COM6 or COM7, or any record on 006, 073, 074, 078, 085"),
    "gq_other_institutional": ("COM6 (hospital), or RES6 on 073, 078, 085",
                               "any record on 073, 078, 085, or COM7"),
    "gq_college_housing": ("RES3, RES4 or RES5 on 072, 084, 087",
                           "EDU2, or any record on 072, 084"),
    "gq_military": ("RES1 to RES5 on 081 or 088",
                    "any record on 081 or 088"),
    "gq_other_noninstitutional": ("RES5 or RES6 (any land), or a residential record on 007, 071, 075",
                                  "RES4, or any record on 007, 071, 075"),
}


def gq_masks(occ, dor):
    """Primary and secondary compatibility masks (dict of category -> (primary, secondary) boolean arrays)."""
    occ = pd.Series(occ).astype(str).to_numpy()
    dor = pd.Series(dor).fillna("").astype(str).to_numpy()
    res = np.isin(occ, list(RES_OCC) + ["RES4", "RES5", "RES6"])
    res3 = np.char.startswith(occ.astype(str), "RES3")
    isin = lambda s: np.isin(dor, list(s))
    m = {
        "gq_correctional_adult": ((occ == "RES5") & isin(GOV_DOR), isin(GOV_DOR | {"073", "075", "085"})),
        "gq_juvenile": ((occ == "RES5") & isin(GOV_DOR | {"075"}), isin(GOV_DOR | {"071", "073", "075", "085"})),
        "gq_nursing": ((occ == "RES6") | (res & isin(NURSING_DOR)), np.isin(occ, ["COM6", "COM7"]) | isin(NURSING_DOR | {"073", "085"})),
        "gq_other_institutional": ((occ == "COM6") | ((occ == "RES6") & isin({"073", "078", "085"})),
                                   isin({"073", "078", "085"}) | (occ == "COM7")),
        "gq_college_housing": ((res3 | np.isin(occ, ["RES4", "RES5"])) & isin(COLLEGE_DOR), (occ == "EDU2") | isin({"072", "084"})),
        "gq_military": ((res & (occ != "RES6")) & isin({"081", "088"}), isin({"081", "088"})),
        "gq_other_noninstitutional": (np.isin(occ, ["RES5", "RES6"]) | (res & isin(CHARITY_DOR)), (occ == "RES4") | isin(CHARITY_DOR)),
    }
    return m


# ---------------------------------------------------------------- step 1: physical buildings
def physical_building_ids(lon, lat, fd_id):
    """D-218 rule: records at an identical NSI point are one physical building; id = smallest fd_id in the group."""
    d = pd.DataFrame({"lon": lon, "lat": lat, "fd_id": fd_id})
    return d.groupby(["lon", "lat"]).fd_id.transform("min").astype("int64").to_numpy()


# ---------------------------------------------------------------- step 2: blocks
def assign_blocks(fd_id, lon, lat, blocks):
    """Point-in-polygon (intersects, so boundary points are caught) of the NSI point in 2020 blocks (UTM 17N).
    Returns (geoid or None, hits). hits > 1 = ambiguous (point on a shared edge); the lowest GEOID is kept and
    flagged. hits == 0 = unmatched; no nearest-block fallback."""
    import geopandas as gpd
    pts = gpd.GeoDataFrame({"fd_id": fd_id}, geometry=gpd.points_from_xy(lon, lat), crs=4326).to_crs(blocks.crs)
    j = gpd.sjoin(pts, blocks[["census_block_geoid_2020", "geometry"]], predicate="intersects", how="left")
    hits = j.groupby("fd_id").census_block_geoid_2020.count()
    j = j.sort_values(["fd_id", "census_block_geoid_2020"]).drop_duplicates("fd_id").set_index("fd_id")
    geoid = pd.Series(fd_id).map(j.census_block_geoid_2020)
    return geoid.where(geoid.notna(), None).to_numpy(object), pd.Series(fd_id).map(hits).fillna(0).astype(int).to_numpy()


# ---------------------------------------------------------------- step 3: construction year
def parcel_years(nal, nal_to_parcel):
    """Per geo parcel: earliest and latest tax roll ACT_YR_BLT (actual year the parcel's primary structure was built;
    EFF_YR_BLT, the renovation-adjusted year, is never used), number of NAL records, 2026 deletion and new
    construction values (DOR NAL user guide 2026, pp. 15 and 18)."""
    d = nal.merge(nal_to_parcel[["PARCEL_ID", "parcel_geo_id"]], on="PARCEL_ID", how="inner")
    yr = d.ACT_YR_BLT.where(d.ACT_YR_BLT > 0)
    d = d.assign(yr=yr)
    g = d.groupby("parcel_geo_id")
    return pd.DataFrame({"act_yr_min": g.yr.min(), "act_yr_max": g.yr.max(), "nal_n": g.size(),
                         "del_val": g.DEL_VAL.sum(), "nconst_val": g.NCONST_VAL.sum()})


def year_rules(year_min, year_max, single_building_parcel, parcel_within):
    """Construction-year eligibility (amendment rule 3).
    Returns (year_built, year_flag, post2020_excluded):
      known_le2019 / built_2020 (eligible, temporally uncertain) / built_after_2020 (excluded, single-building parcel)
      / after_2020_multi_building_parcel (eligible, flagged: ACT_YR_BLT describes the parcel's primary structure only)
      / unknown (eligible, flagged)."""
    y = np.asarray(year_min, float)
    ymax = np.asarray(year_max, float)
    single = np.asarray(single_building_parcel, bool) & np.asarray(parcel_within, bool)
    known = np.isfinite(y)
    flag = np.full(len(y), "unknown", dtype=object)
    flag[known & (y <= CENSUS_DAY_YEAR - 1)] = "known_le2019"
    flag[known & (y == CENSUS_DAY_YEAR)] = "built_2020"
    after = known & (y >= CENSUS_DAY_YEAR + 1)
    flag[after & single] = "built_after_2020"
    flag[after & ~single] = "after_2020_multi_building_parcel"
    # a parcel whose primary structure predates 2021 but which also has a newer record: redevelopment evidence
    mixed = known & (y <= CENSUS_DAY_YEAR) & np.isfinite(ymax) & (ymax >= CENSUS_DAY_YEAR + 1)
    return np.where(known, y, np.nan), flag, flag == "built_after_2020", mixed


# ---------------------------------------------------------------- step 4: weights
def size_class(occ, area, edges_by_occ):
    """County quintile class of floor area within the occupancy type (edges from records with known units)."""
    out = np.zeros(len(area), int)
    for o, e in edges_by_occ.items():
        m = occ == o
        out[m] = np.searchsorted(e, area[m], side="right")
    return out


def calibrate_area_per_unit(known, target, area_col, label):
    """Area-per-unit ratio for each target record from comparables with known units (amendment rule 1):
    same occupancy type and size class, then: same tract (n >= MIN_N), else within RING_M of the record,
    else county, else county all sizes. Ratio = median(area / units). Returns ratio, level, n per target row."""
    from scipy.spatial import cKDTree
    ratio = np.full(len(target), np.nan)
    level = np.full(len(target), None, dtype=object)
    nn = np.zeros(len(target), int)
    k = known[known[area_col] > 0].copy()
    k["r"] = k[area_col] / k.units
    for (o, s), t in target.groupby(["occ", "size_class"]):
        idx = t.index.to_numpy()
        pool = k[(k.occ == o) & (k.size_class == s)]
        tree = cKDTree(pool[["x", "y"]].to_numpy()) if len(pool) else None
        for i in idx:
            row = target.loc[i]
            same = pool[pool.tract == row.tract]
            if len(same) >= MIN_N:
                ratio[target.index.get_loc(i)], level[target.index.get_loc(i)], nn[target.index.get_loc(i)] = same.r.median(), "tract", len(same)
                continue
            if tree is not None:
                near = pool.iloc[tree.query_ball_point([row.x, row.y], RING_M)]
                if len(near) >= MIN_N:
                    ratio[target.index.get_loc(i)], level[target.index.get_loc(i)], nn[target.index.get_loc(i)] = near.r.median(), "within_3km", len(near)
                    continue
            if len(pool) >= MIN_N:
                ratio[target.index.get_loc(i)], level[target.index.get_loc(i)], nn[target.index.get_loc(i)] = pool.r.median(), "county_size_class", len(pool)
                continue
            allo = k[k.occ == o]
            if len(allo) >= MIN_N:
                ratio[target.index.get_loc(i)], level[target.index.get_loc(i)], nn[target.index.get_loc(i)] = allo.r.median(), "county_all_sizes", len(allo)
    return ratio, level, nn


def hue_weights(rec, single_res_on_parcel):
    """Housing-unit-equivalent weight per residential component record (float64, no rounding).
    Hierarchy: 1 nsi_resunits (record unit count in NSI); 2 dor_parcel_units (tax roll NO_RES_UNTS, only when
    the record is the parcel's only residential component); 3 floor_area_calibrated; 4 footprint_calibrated;
    none -> no_weight (excluded and reported). No occupancy-type default is used."""
    n = len(rec)
    w = np.full(n, np.nan)
    method = np.full(n, None, dtype=object)
    units_obs = np.full(n, np.nan)
    comp = rec.hh_component.to_numpy()
    ru = rec.resunits.to_numpy(float)
    t1 = comp & (ru > 0)
    w[t1], method[t1], units_obs[t1] = ru[t1], "nsi_resunits", ru[t1]
    dor = rec.no_res_unts_parcel.to_numpy(float)
    t2 = comp & ~t1 & np.asarray(single_res_on_parcel, bool) & (np.nan_to_num(dor) > 0)
    w[t2], method[t2], units_obs[t2] = dor[t2], "dor_parcel_units", dor[t2]
    need = comp & ~t1 & ~t2
    calib = []
    if need.any():
        known = rec.loc[t1, ["occ", "sqft", "ftprntsqft", "x", "y", "tract"]].assign(units=ru[t1])
        for area_col, tag in (("sqft", "floor_area_calibrated"), ("ftprntsqft", "footprint_calibrated")):
            todo = need & np.isnan(w) & (rec[area_col].to_numpy(float) > 0)
            if not todo.any():
                continue
            kk = known.copy()
            edges = {o: np.unique(np.quantile(g[area_col], [0.2, 0.4, 0.6, 0.8])) for o, g in kk[kk[area_col] > 0].groupby("occ")}
            kk["size_class"] = size_class(kk.occ.to_numpy(), kk[area_col].to_numpy(float), edges)
            tg = rec.loc[todo, ["occ", area_col, "x", "y", "tract"]].copy()
            tg["size_class"] = size_class(tg.occ.to_numpy(), tg[area_col].to_numpy(float), edges)
            r, lev, nn = calibrate_area_per_unit(kk, tg, area_col, tag)
            ok = np.isfinite(r) & (r > 0)
            pos = np.flatnonzero(todo)
            w[pos[ok]] = tg[area_col].to_numpy(float)[ok] / r[ok]
            method[pos[ok]] = tag
            calib.append(pd.DataFrame({"fd_id": rec.fd_id.to_numpy()[pos], "method": tag, "occ": tg.occ.to_numpy(),
                                       "size_class": tg.size_class.to_numpy(), "area_sqft": tg[area_col].to_numpy(float),
                                       "area_per_unit": r, "level": lev, "n_comparables": nn, "hue": np.where(ok, tg[area_col].to_numpy(float) / r, np.nan)}))
    nw = comp & np.isnan(w)
    method[nw] = "no_weight"
    method[~comp] = "not_residential"
    return w, method, units_obs, (pd.concat(calib, ignore_index=True) if calib else pd.DataFrame())


# ---------------------------------------------------------------- step 5: allocation
def allocate(rec, blocks):
    """rec: one row per NSI record with physical_building_id, census_block_geoid_2020, eligible (bool, not
    post-2020), hue (NaN if not a residential component or no weight), sqft, gq primary/secondary masks
    (columns gqp_<cat>, gqs_<cat>). blocks: PL table. Returns (rec with record-level allocations, block audit,
    GQ table by category). Household and GQ are allocated separately; nothing crosses a block boundary."""
    cats = list(cb.P5_CATS.values())
    rec = rec.copy()
    g = rec.census_block_geoid_2020
    elig = rec.eligible.to_numpy(bool) & g.notna().to_numpy()
    hue = np.where(elig & np.isfinite(rec.hue.to_numpy(float)) & (rec.hue.to_numpy(float) > 0), rec.hue.to_numpy(float), 0.0)
    rec["_hue"] = hue
    bt = blocks.set_index("census_block_geoid_2020")
    hue_sum = rec.groupby("census_block_geoid_2020")._hue.sum()
    hh_pop = g.map(bt.household_pop).fillna(0).to_numpy(float)
    hs = g.map(hue_sum).fillna(0).to_numpy(float)
    rec["residents_household_2020"] = np.where(hs > 0, hh_pop * hue / np.where(hs > 0, hs, 1.0), 0.0)
    rec["residents_gq_2020"] = 0.0
    rec["residents_gq_fallback_2020"] = 0.0
    sq = np.where(elig, rec.sqft.to_numpy(float), 0.0)
    gq_rows = []
    audit = pd.DataFrame(index=bt.index)
    audit["hue_sum_eligible"] = hue_sum.reindex(bt.index).fillna(0.0)
    audit["alloc_household"] = rec.groupby("census_block_geoid_2020").residents_household_2020.sum().reindex(bt.index).fillna(0.0)
    audit["unalloc_household"] = np.where(audit.hue_sum_eligible > 0, 0.0, bt.household_pop.astype(float))
    audit["alloc_gq_matched"] = 0.0
    audit["alloc_gq_fallback"] = 0.0
    audit["unalloc_gq"] = 0.0
    gid = g.to_numpy(object)
    G = pd.Series(gid)
    hs_blk = audit.hue_sum_eligible
    cat_lists, how_lists = [[] for _ in range(len(rec))], [[] for _ in range(len(rec))]
    for c in cats:
        popb = bt[c].astype(float)
        wp = np.where(rec[f"gqp_{c}"].to_numpy(bool) & elig, np.maximum(sq, 1e-9), 0.0)   # size proxy: NSI floor area
        ws = np.where(rec[f"gqs_{c}"].to_numpy(bool) & elig, np.maximum(sq, 1e-9), 0.0)
        sp = pd.Series(wp).groupby(gid).sum().reindex(bt.index).fillna(0.0)
        ss = pd.Series(ws).groupby(gid).sum().reindex(bt.index).fillna(0.0)
        tier = pd.Series(np.select([popb <= 0, sp > 0, ss > 0, hs_blk > 0], ["none", "primary", "secondary", "residential_fallback"],
                                   "unallocated"), index=bt.index)
        t = G.map(tier).fillna("none").to_numpy(object)
        p = G.map(popb).fillna(0.0).to_numpy(float)
        den = np.select([t == "primary", t == "secondary", t == "residential_fallback"],
                        [G.map(sp).to_numpy(float), G.map(ss).to_numpy(float), hs], 1.0)
        num = np.select([t == "primary", t == "secondary", t == "residential_fallback"], [wp, ws, hue], 0.0)
        alloc = np.where(den > 0, p * num / np.where(den > 0, den, 1.0), 0.0)
        fb = np.where(t == "residential_fallback", alloc, 0.0)
        rec["residents_gq_2020"] += alloc
        rec["residents_gq_fallback_2020"] += fb
        for k in np.flatnonzero(alloc > 0):
            cat_lists[k].append(c)
            how_lists[k].append(t[k])
        ab = pd.Series(alloc).groupby(gid).sum().reindex(bt.index).fillna(0.0)
        matched = ab.where(tier.isin(["primary", "secondary"]), 0.0)
        fbb = ab.where(tier == "residential_fallback", 0.0)
        un = popb.where(tier == "unallocated", 0.0)
        audit[f"{c}_matched"], audit[f"{c}_fallback"], audit[f"{c}_unalloc"], audit[f"{c}_tier"] = matched, fbb, un, tier
        audit["alloc_gq_matched"] += matched
        audit["alloc_gq_fallback"] += fbb
        audit["unalloc_gq"] += un
        gq_rows.append({"category": c, "p5_population": int(popb.sum()), "blocks": int((popb > 0).sum()),
                        "matched_primary": float(ab[tier == "primary"].sum()), "matched_secondary": float(ab[tier == "secondary"].sum()),
                        "residential_fallback": float(fbb.sum()), "unallocated": float(un.sum()),
                        **{f"blocks_{x}": int((tier == x).sum()) for x in ("primary", "secondary", "residential_fallback", "unallocated")}})
    rec["gq_category"] = [";".join(x) if x else None for x in cat_lists]
    rec["gq_match"] = [";".join(x) if x else None for x in how_lists]
    rec["residents_block2020"] = rec.residents_household_2020 + rec.residents_gq_2020
    audit["alloc_gq"] = audit.alloc_gq_matched + audit.alloc_gq_fallback
    return rec.drop(columns="_hue"), audit, pd.DataFrame(gq_rows)


def to_buildings(rec):
    """Building totals and the carrier record. Every NSI record keeps its own share; the building total is put on
    one carrier record (largest HUE weight, then most GQ residents, then largest floor area, then smallest fd_id)
    so a sum over records counts each physical building exactly once."""
    r = rec
    tot = r.groupby("physical_building_id")[["residents_household_2020", "residents_gq_2020", "residents_gq_fallback_2020", "residents_block2020"]].sum()
    order = r.assign(_h=np.nan_to_num(r.hue.to_numpy(float)), _g=r.residents_gq_2020, _s=r.sqft)
    order = order.sort_values(["physical_building_id", "_h", "_g", "_s", "fd_id"], ascending=[True, False, False, False, True])
    carrier = order.drop_duplicates("physical_building_id").set_index("physical_building_id").fd_id
    is_c = r.fd_id.to_numpy() == r.physical_building_id.map(carrier).to_numpy()
    out = r.copy()
    for c in tot.columns:
        out[f"bldg_{c}"] = r.physical_building_id.map(tot[c]).to_numpy()
        out[c] = np.where(is_c, out[f"bldg_{c}"], 0.0)
    out["population_carrier"] = is_c
    return out


def allocation_flags(r):
    """Building-level flag (one value per physical building, copied to its records). 'unavailable_*' values mean
    there is no estimate (residents stored as NaN), which the UI must not show as 0."""
    pb = r.groupby("physical_building_id")
    any_comp = pb.hh_component.any()
    any_gq_cand = pb.gq_candidate.any()
    post = pb.post2020_excluded.all()
    no_blk = pb.census_block_geoid_2020.apply(lambda s: s.isna().all())
    no_w = pb.apply(lambda d: bool((d.hh_component & d.eligible & ~(d.hue > 0)).any() and not (d.hue > 0).any()), include_groups=False)
    tot = pb.bldg_residents_block2020.first()
    fb = pb.bldg_residents_gq_fallback_2020.first() > 0
    blk_pop = pb.block_p1.first()
    f = pd.Series("zero_not_residential", index=tot.index, dtype=object)
    f[(any_comp | any_gq_cand) & (tot <= 0)] = "zero_block_population_elsewhere"
    f[(any_comp | any_gq_cand) & (blk_pop <= 0)] = "zero_block_no_population"
    f[tot > 0] = "allocated"
    f[(tot > 0) & fb] = "allocated_incl_gq_fallback"
    f[post & (any_comp | any_gq_cand)] = "zero_built_after_2020"
    f[no_w] = "unavailable_no_weight"
    f[no_blk] = "unavailable_no_block"
    return r.physical_building_id.map(f).to_numpy(object)


FLAG_CODES = {"zero_not_residential": 0, "allocated": 1, "allocated_incl_gq_fallback": 2, "zero_built_after_2020": 3,
              "zero_block_no_population": 4, "zero_block_population_elsewhere": 5, "unavailable_no_weight": 6,
              "unavailable_no_block": 7}


# ---------------------------------------------------------------- step 6: reconciliation
def reconcile(audit, blocks, rec):
    bt = blocks.set_index("census_block_geoid_2020")
    a = audit.join(bt)
    a["p1_check"] = a.alloc_household + a.alloc_gq + a.unalloc_household + a.unalloc_gq
    a["conservation_error"] = a.p1_check - a.p1_total
    bsum = rec.groupby("census_block_geoid_2020").residents_block2020.sum().reindex(a.index).fillna(0.0)
    a["building_sum"] = bsum
    a["building_sum_minus_allocated"] = bsum - (a.alloc_household + a.alloc_gq)
    hh_err = (a.alloc_household + a.unalloc_household - a.household_pop).abs().max()
    gq_err = (a.alloc_gq + a.unalloc_gq - a.p5_gq_total).abs().max()
    chk = {"tolerance_persons": TOL,
           "max_abs_block_conservation_error": float(a.conservation_error.abs().max()),
           "max_abs_household_conservation_error": float(hh_err), "max_abs_gq_conservation_error": float(gq_err),
           "max_abs_building_sum_vs_allocated": float(a.building_sum_minus_allocated.abs().max()),
           "blocks_failing": int((a.conservation_error.abs() > TOL).sum())}
    chk["passed"] = bool(chk["max_abs_block_conservation_error"] <= TOL and hh_err <= TOL and gq_err <= TOL
                         and chk["max_abs_building_sum_vs_allocated"] <= TOL)
    return a, chk


# ---------------------------------------------------------------- main
def load_inputs():
    import pyogrio  # noqa: F401
    C = ["fd_id", "bid", "lon", "lat", "occtype", "resunits", "sqft", "ftprntsqft", "num_story", "cbfips", "parcel_geo_id",
         "parcel_match", "students", "residents_night", "dor_uc_mode", "no_res_unts_parcel", "GEOID_tract"]
    b = pd.read_parquet(paths.BUILDINGS_PARQUET, columns=C)
    nal = pd.read_csv(paths.DOR_DIR / "extract" / "NAL23F202601.csv", usecols=["PARCEL_ID", "ACT_YR_BLT", "EFF_YR_BLT", "DEL_VAL", "NCONST_VAL"],
                      dtype={"PARCEL_ID": str}, low_memory=False)
    for c in ["ACT_YR_BLT", "EFF_YR_BLT", "DEL_VAL", "NCONST_VAL"]:
        nal[c] = pd.to_numeric(nal[c], errors="coerce")
    n2p = pd.read_csv(paths.OUT_BENEFIT / "stage1" / "nal_to_parcel.csv.gz", dtype=str)
    return b, nal, n2p


def year_field_checks(nal):
    a, e = nal.ACT_YR_BLT, nal.EFF_YR_BLT
    k = (a > 0) & (e > 0)
    return {"field_used": "ACT_YR_BLT (Actual Year Built: year the parcel's primary structure was built; DOR 2026 NAL user guide p. 18)",
            "field_not_used": "EFF_YR_BLT (effective year, adjusted for substantial changes such as renovation)",
            "nal_records": int(len(nal)), "act_blank_or_zero": int((~(a > 0)).sum()),
            "act_after_2026": int((a > 2026).sum()), "act_before_1800": int(((a > 0) & (a < 1800)).sum()),
            "both_present": int(k.sum()), "eff_later_than_act": int((k & (e > a)).sum()), "eff_equal_act": int((k & (e == a)).sum()),
            "eff_earlier_than_act": int((k & (e < a)).sum()),
            "records_act_ge_2021": int((a >= 2021).sum()), "records_eff_ge_2021_but_act_le_2020": int(((e >= 2021) & (a > 0) & (a <= 2020)).sum())}


def build(b, nal, n2p, blocks_pl, blocks_geo, log=print):
    S = {}
    rec = b.copy()
    rec["occ"] = rec.occtype.str.split("-").str[0]
    # 1 physical buildings
    rec["physical_building_id"] = physical_building_ids(rec.lon.to_numpy(), rec.lat.to_numpy(), rec.fd_id.to_numpy())
    S["records"], S["physical_buildings"] = int(len(rec)), int(rec.physical_building_id.nunique())
    S["records_in_multi_record_buildings"] = int(rec.physical_building_id.duplicated(keep=False).sum())
    # 2 blocks
    geoid, hits = assign_blocks(rec.fd_id.to_numpy(), rec.lon.to_numpy(), rec.lat.to_numpy(), blocks_geo)
    rec["census_block_geoid_2020"] = pd.array(geoid, dtype="string")
    rec["block_hits"] = hits
    rec["block_assign_method"] = "nsi_point_in_polygon"
    pbk = rec.groupby("physical_building_id").census_block_geoid_2020.nunique()
    S["block_assignment"] = {"method": "NSI point in 2020 block polygon (intersects); no footprint polygons available",
                             "records_unmatched": int((hits == 0).sum()), "records_ambiguous_on_edge": int((hits > 1).sum()),
                             "buildings_split_across_blocks": int((pbk > 1).sum()),
                             "records_disagree_with_nsi_cbfips": int(((rec.census_block_geoid_2020 != rec.cbfips) & rec.census_block_geoid_2020.notna()).sum())}
    tx, ty = __import__("pyproj").Transformer.from_crs(4326, 26917, always_xy=True).transform(rec.lon.to_numpy(), rec.lat.to_numpy())
    rec["x"], rec["y"], rec["tract"] = tx, ty, rec.GEOID_tract
    # 3 eligibility
    rec["hh_component"] = rec.occ.isin(RES_OCC).to_numpy() | (rec.resunits.to_numpy(float) > 0)
    masks = gq_masks(rec.occ, rec.dor_uc_mode)
    for c, (p, s) in masks.items():
        rec[f"gqp_{c}"], rec[f"gqs_{c}"] = p, s
    rec["gq_candidate"] = np.any([p for p, _ in masks.values()], axis=0)
    py = parcel_years(nal, n2p)
    within = rec.parcel_match.eq("within").to_numpy()
    nb = rec[within].groupby("parcel_geo_id").physical_building_id.nunique()
    single = rec.parcel_geo_id.map(nb).eq(1).to_numpy()
    ymin = rec.parcel_geo_id.map(py.act_yr_min).to_numpy(float)
    ymax = rec.parcel_geo_id.map(py.act_yr_max).to_numpy(float)
    rec["year_built"], rec["year_built_flag"], rec["post2020_excluded"], rec["parcel_mixed_years"] = year_rules(ymin, ymax, single, within)
    rec["parcel_del_val"] = rec.parcel_geo_id.map(py.del_val).to_numpy(float)
    rec["eligible"] = ~rec.post2020_excluded.to_numpy(bool)
    S["year_built"] = {"by_flag_records": rec.year_built_flag.value_counts().to_dict(),
                       "by_flag_buildings": rec.drop_duplicates("physical_building_id").year_built_flag.value_counts().to_dict(),
                       "parcels_mixed_years_records": int(rec.parcel_mixed_years.sum()),
                       "field_checks": year_field_checks(nal)}
    # 4 weights
    rp = rec[rec.hh_component & within].groupby("parcel_geo_id").fd_id.size()
    single_res = rec.parcel_geo_id.map(rp).eq(1).to_numpy() & within
    w, meth, uobs, calib = hue_weights(rec, single_res)
    rec["hue"], rec["population_weight_method"], rec["housing_units"] = w, meth, uobs
    rec["population_weight"] = np.where(rec.eligible & np.isfinite(rec.hue.to_numpy(float)), rec.hue, 0.0)   # 0 = gets no household share
    # 5 allocation
    rec, audit, gq = allocate(rec, blocks_pl)
    rec = to_buildings(rec)
    rec["block_p1"] = rec.census_block_geoid_2020.map(blocks_pl.set_index("census_block_geoid_2020").p1_total).astype(float)
    rec["population_allocation_flag"] = allocation_flags(rec)
    na = rec.population_allocation_flag.str.startswith("unavailable").to_numpy()
    for c in ["residents_household_2020", "residents_gq_2020", "residents_gq_fallback_2020", "residents_block2020"]:
        rec.loc[na, c] = np.nan
        rec.loc[na, f"bldg_{c}"] = np.nan
    # 6 reconciliation
    a, chk = reconcile(audit, blocks_pl, rec.fillna({"residents_block2020": 0.0}))
    return rec, a, gq, calib, chk, S


def h1_validation(rec, a):
    """H1 total housing units (DAS invariant) as primary check; occupied/vacant as secondary diagnostics."""
    comp = rec[rec.hh_component & rec.census_block_geoid_2020.notna()]
    obs = comp.population_weight_method.isin(["nsi_resunits", "dor_parcel_units"])
    est = comp.population_weight_method.isin(["floor_area_calibrated", "footprint_calibrated"])
    e = comp.eligible
    g = comp.census_block_geoid_2020
    a = a.copy()
    a["hu_observed_eligible"] = comp[obs & e].groupby(g[obs & e]).hue.sum().reindex(a.index).fillna(0.0)
    a["hu_estimated_eligible"] = comp[est & e].groupby(g[est & e]).hue.sum().reindex(a.index).fillna(0.0)
    a["hu_all_incl_post2020"] = comp.groupby(g).hue.sum().reindex(a.index).fillna(0.0)
    a["hu_building_eligible"] = a.hu_observed_eligible + a.hu_estimated_eligible
    a["hu_diff_vs_h1"] = a.hu_building_eligible - a.h1_total
    a["hh_pop_per_occupied_unit"] = np.where(a.h1_occupied > 0, a.household_pop / a.h1_occupied.where(a.h1_occupied > 0, 1), np.nan)
    dom = comp[e].groupby(g[e]).apply(lambda d: d.groupby("occ").hue.sum().idxmax() if d.hue.notna().any() else None, include_groups=False)
    a["dominant_res_type"] = dom.reindex(a.index)
    d = a.hu_diff_vs_h1
    big = (d.abs() >= 10) & (d.abs() >= 0.25 * a.h1_total.clip(lower=1))
    a["hu_large_discrepancy"] = big
    R = {"primary_check": "H1_001N total housing units (invariant under the 2020 Disclosure Avoidance System)",
         "county_h1_total": int(a.h1_total.sum()), "county_h1_occupied_secondary": int(a.h1_occupied.sum()),
         "county_h1_vacant_secondary": int(a.h1_vacant.sum()),
         "building_units_observed_eligible": float(a.hu_observed_eligible.sum()), "building_units_estimated_eligible": float(a.hu_estimated_eligible.sum()),
         "building_units_all_incl_post2020": float(a.hu_all_incl_post2020.sum()),
         "block_diff": {"exact_match_blocks": int((d.abs() < 1e-9).sum()), "within_2_units": int((d.abs() <= 2).sum()),
                        "blocks": int(len(d)), "mean_abs": float(d.abs().mean()), "median_abs": float(d.abs().median()),
                        "p95_abs": float(d.abs().quantile(0.95)), "sum_abs": float(d.abs().sum()),
                        "large_discrepancy_blocks": int(big.sum()), "large_rule": "abs diff >= 10 units and >= 25% of H1"},
         "blocks_h1_occupied_but_no_eligible_residential": int(((a.h1_occupied > 0) & (a.hue_sum_eligible <= 0)).sum()),
         "blocks_h1_total_but_no_eligible_residential": int(((a.h1_total > 0) & (a.hue_sum_eligible <= 0)).sum()),
         "household_pop_per_occupied_unit_county_secondary": float(a.household_pop.sum() / a.h1_occupied.sum())}
    bt = a[a.dominant_res_type.notna()].groupby("dominant_res_type").agg(blocks=("h1_total", "size"), h1_total=("h1_total", "sum"),
                                                                         building_units=("hu_building_eligible", "sum"),
                                                                         mean_abs_diff=("hu_diff_vs_h1", lambda s: s.abs().mean()),
                                                                         large=("hu_large_discrepancy", "sum"))
    return a, R, bt.reset_index()


def block_diagnostics(rec, a):
    """Edge cases per block: why population is unallocated, residential buildings in empty blocks, redevelopment
    evidence (amendment rule 4). Diagnostics only: nothing is moved between blocks."""
    g = rec.census_block_geoid_2020
    info = pd.DataFrame({"n_records": rec.groupby(g).size(), "n_buildings": rec.groupby(g).physical_building_id.nunique(),
                         "n_res_components": rec.groupby(g).hh_component.sum(),
                         "n_res_components_eligible": rec[rec.hh_component & rec.eligible].groupby(g[rec.hh_component & rec.eligible]).size(),
                         "n_post2020_buildings": rec[rec.post2020_excluded].groupby(g[rec.post2020_excluded]).physical_building_id.nunique(),
                         "n_parcel_mixed_years": rec[rec.parcel_mixed_years].groupby(g[rec.parcel_mixed_years]).physical_building_id.nunique(),
                         "n_parcel_deletion_2026": rec[rec.parcel_del_val > 0].groupby(g[rec.parcel_del_val > 0]).physical_building_id.nunique()})
    a = a.join(info).fillna({c: 0 for c in info.columns})
    for c in info.columns:
        a[c] = a[c].astype("int64")
    a["unalloc_cause"] = np.select(
        [(a.unalloc_household + a.unalloc_gq) <= 0, a.n_records == 0,
         (a.n_res_components > 0) & (a.n_res_components_eligible == 0), a.n_res_components == 0],
        ["none", "no_nsi_record_in_block", "only_post2020_residential", "no_residential_record"], "other")
    a["redevelopment_evidence"] = (a.p1_total > 0) & ((a.n_post2020_buildings > 0) | (a.n_parcel_mixed_years > 0))
    a["deletion_2026_in_populated_block"] = (a.p1_total > 0) & (a.n_parcel_deletion_2026 > 0)
    a["residential_in_zero_pop_block"] = (a.p1_total == 0) & (a.n_res_components_eligible > 0)
    # block group check for "no_nsi_record_in_block": do the other blocks of the block group carry the missing units?
    bg = a.index.str[:12]
    bgs = a.groupby(bg)[["h1_total", "hu_building_eligible"]].sum()
    a["bg_units_minus_h1"] = (bgs.hu_building_eligible - bgs.h1_total).reindex(bg).to_numpy()
    return a


def main():
    t0 = time.time()
    out_dir = paths.OUT_BLOCK_POP
    out_dir.mkdir(parents=True, exist_ok=True)
    print("loading inputs")
    b, nal, n2p = load_inputs()
    bp = cb.load_pl_blocks()
    pl_chk = cb.validate_pl(bp)
    bg = cb.load_block_polygons()
    rec, a, gq, calib, chk, S = build(b, nal, n2p, bp, bg)
    a, h1, h1_type = h1_validation(rec, a)
    a = block_diagnostics(rec, a)
    un = a[a.unalloc_cause != "none"]
    S["unallocated_by_cause"] = un.groupby("unalloc_cause").agg(blocks=("p1_total", "size"), household=("unalloc_household", "sum"),
                                                                 gq=("unalloc_gq", "sum"), h1_total=("h1_total", "sum")).to_dict("index")
    nr = un[un.unalloc_cause == "no_nsi_record_in_block"]
    S["no_record_blocks_bg_check"] = {"blocks": int(len(nr)), "h1_units_in_these_blocks": int(nr.h1_total.sum()),
                                      "block_group_surplus_covers_block_h1": int((nr.bg_units_minus_h1 >= 0).sum()),
                                      "note": "block group building units minus H1 >= 0 means the block group's other blocks hold at least as many units as the whole block group has: consistent with NSI points sitting in a neighbouring block"}
    S["edge_cases"] = {
        "populated_blocks_without_eligible_residential": int(((a.household_pop > 0) & (a.hue_sum_eligible <= 0)).sum()),
        "household_unallocated": float(a.unalloc_household.sum()), "gq_unallocated": float(a.unalloc_gq.sum()),
        "records_unmatched_to_block": S["block_assignment"]["records_unmatched"], "records_ambiguous": S["block_assignment"]["records_ambiguous_on_edge"],
        "residential_buildings_in_zero_population_blocks": int(rec[(rec.block_p1 == 0) & rec.hh_component & rec.eligible].physical_building_id.nunique()),
        "zero_population_blocks_with_residential": int(a.residential_in_zero_pop_block.sum()),
        "buildings_built_after_2020_excluded": int(rec[rec.post2020_excluded].physical_building_id.nunique()),
        "buildings_after_2020_multi_building_parcel_kept": int(rec[rec.year_built_flag == "after_2020_multi_building_parcel"].physical_building_id.nunique()),
        "buildings_built_2020_flagged": int(rec[rec.year_built_flag == "built_2020"].physical_building_id.nunique()),
        "buildings_year_unknown": int(rec[rec.year_built_flag == "unknown"].physical_building_id.nunique()),
        "residential_records_without_weight": int((rec.population_weight_method == "no_weight").sum()),
        "gq_blocks_residential_fallback": int(sum((a[f"{c}_tier"] == "residential_fallback").sum() for c in cb.P5_CATS.values())),
        "multi_record_buildings_consolidated": int(rec[rec.physical_building_id.duplicated(keep=False)].physical_building_id.nunique()),
        "records_in_multi_record_buildings": S["records_in_multi_record_buildings"],
        "populated_blocks_with_redevelopment_evidence": int(a.redevelopment_evidence.sum()),
        "residents_in_blocks_with_redevelopment_evidence": int(a.loc[a.redevelopment_evidence, "p1_total"].sum()),
    }
    S["census_checks"] = pl_chk
    S["tiger_invalid_geometries_fixed"] = bg.attrs.get("invalid_fixed")
    S["conservation"] = chk
    tot = float(rec.residents_block2020.sum())
    S["county"] = {"p1_total": int(bp.p1_total.sum()), "allocated_total": tot,
                   "allocated_household": float(rec.residents_household_2020.sum()), "allocated_gq": float(rec.residents_gq_2020.sum()),
                   "allocated_gq_via_residential_fallback": float(rec.residents_gq_fallback_2020.sum()),
                   "unallocated_household": float(a.unalloc_household.sum()), "unallocated_gq": float(a.unalloc_gq.sum()),
                   "coverage_pct": 100.0 * tot / bp.p1_total.sum()}
    comp = rec[rec.hh_component]
    S["weights"] = {"records_by_method": rec.population_weight_method.value_counts().to_dict(),
                    "buildings_by_method": rec[rec.hh_component].groupby("physical_building_id").population_weight_method.agg(lambda s: "+".join(sorted(set(s)))).value_counts().to_dict(),
                    "household_pop_by_method": rec.assign(hh=np.nan_to_num(rec.residents_household_2020)).groupby("population_weight_method").hh.sum().to_dict()}
    # population resting on observed vs estimated units, measured per record before the carrier step
    S["flags_buildings"] = rec.drop_duplicates("physical_building_id").population_allocation_flag.value_counts().to_dict()
    S["h1_validation"] = h1
    S["elapsed_s"] = round(time.time() - t0)
    keep = ["fd_id", "physical_building_id", "census_block_geoid_2020", "block_assign_method", "block_hits", "occtype", "hh_component",
            "gq_candidate", "residents_nsi", "housing_units", "population_weight", "population_weight_method", "hue",
            "year_built", "year_built_flag", "post2020_excluded", "parcel_mixed_years", "parcel_del_val", "eligible",
            "gq_category", "gq_match", "residents_household_2020", "residents_gq_2020", "residents_gq_fallback_2020", "residents_block2020",
            "bldg_residents_household_2020", "bldg_residents_gq_2020", "bldg_residents_gq_fallback_2020", "bldg_residents_block2020",
            "population_carrier", "population_allocation_flag"]
    rec["residents_nsi"] = rec.residents_night.astype(float)
    rec[keep].to_parquet(paths.BLOCK_POP_BUILDINGS_PARQUET, index=False)
    a.reset_index().to_parquet(paths.BLOCK_POP_AUDIT_PARQUET, index=False)
    gq.to_csv(out_dir / "gq_by_category.csv", index=False)
    calib.to_csv(out_dir / "calibration.csv", index=False)
    h1_type.to_csv(out_dir / "h1_by_type.csv", index=False)
    (out_dir / "summary.json").write_text(json.dumps(S, indent=2, default=str))
    print(json.dumps({k: S[k] for k in ("county", "conservation", "flags_buildings")}, indent=1, default=str))
    if not chk["passed"]:
        raise SystemExit("conservation checks failed")


if __name__ == "__main__":
    main()
