"""2020 Census block controls for Miami-Dade (D-236): P.L. 94-171 P1, H1, P5 and TIGER/Line 2020 block polygons.

Inputs (downloaded 2026-12-07 02:39 UTC, see data/raw/census2020/download_log.json):
  data/raw/census2020/pl94171/fl2020.pl.zip   2020 Census Redistricting Data (P.L. 94-171) Summary File, Florida
  data/raw/census2020/tiger/tl_2020_12_tabblock20.zip   TIGER/Line 2020 tabulation blocks, Florida

The summary file is the legacy pipe-delimited format: a geographic header (flgeo2020.pl) and three data
segments joined on LOGRECNO. Segment 1 holds P1 (71 cells) then P2; segment 2 holds P3, P4 then H1
(last 3 cells); segment 3 holds P5 (10 cells). Block rows are summary level 750; Miami-Dade is county 086.
GEOIDs are kept as 15-character strings.
"""
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
import paths  # noqa: E402

STATE, COUNTY = "12", "086"
COUNTY_P1_TOTAL = 2_701_767          # published 2020 Census total for Miami-Dade County (P1_001N)
P5_CATS = {                            # P5 cell -> short name (Census table P5, Group Quarters Population by Major GQ Type)
    "P0050003": "gq_correctional_adult",
    "P0050004": "gq_juvenile",
    "P0050005": "gq_nursing",
    "P0050006": "gq_other_institutional",
    "P0050008": "gq_college_housing",
    "P0050009": "gq_military",
    "P0050010": "gq_other_noninstitutional",
}
GEO_COLS = {2: "SUMLEV", 7: "LOGRECNO", 9: "GEOCODE", 14: "COUNTY", 90: "POP100", 91: "HU100"}


def _read_pl(zf, name, usecols, names):
    with zf.open(name) as f:
        d = pd.read_csv(f, sep="|", header=None, usecols=usecols, dtype=str, encoding="latin-1")
    d.columns = names
    return d


def load_pl_blocks(zip_path=None):
    """One row per 2020 block in Miami-Dade with P1, H1 and P5 counts (int64) and derived household population."""
    zip_path = Path(zip_path or paths.CENSUS2020_PL_ZIP)
    with zipfile.ZipFile(zip_path) as zf:
        geo = _read_pl(zf, "flgeo2020.pl", list(GEO_COLS), list(GEO_COLS.values()))
        geo = geo[(geo.SUMLEV == "750") & (geo.COUNTY == COUNTY)]
        keep = set(geo.LOGRECNO)
        s1 = _read_pl(zf, "fl000012020.pl", [4, 5], ["LOGRECNO", "P0010001"])
        # segment 2: 5 id fields, P3 (71), P4 (73), H1 (3) -> H1 is in columns 5+71+73 .. +2
        h0 = 5 + 71 + 73
        s2 = _read_pl(zf, "fl000022020.pl", [4, h0, h0 + 1, h0 + 2], ["LOGRECNO", "H0010001", "H0010002", "H0010003"])
        s3 = _read_pl(zf, "fl000032020.pl", [4] + list(range(5, 15)), ["LOGRECNO"] + [f"P00500{i:02d}" for i in range(1, 11)])
    d = geo
    for s in (s1, s2, s3):
        d = d.merge(s[s.LOGRECNO.isin(keep)], on="LOGRECNO", how="left", validate="one_to_one")
    num = [c for c in d.columns if c.startswith(("P00", "H00")) or c in ("POP100", "HU100")]
    d[num] = d[num].astype("int64")
    out = pd.DataFrame({
        "census_block_geoid_2020": d.GEOCODE.astype(str),
        "p1_total": d.P0010001, "h1_total": d.H0010001, "h1_occupied": d.H0010002, "h1_vacant": d.H0010003,
        "p5_gq_total": d.P0050001, "p5_institutional": d.P0050002, "p5_noninstitutional": d.P0050007,
        **{v: d[k] for k, v in P5_CATS.items()},
        "pop100_geo": d.POP100, "hu100_geo": d.HU100,
    })
    out["household_pop"] = out.p1_total - out.p5_gq_total
    return out.sort_values("census_block_geoid_2020").reset_index(drop=True)


def validate_pl(d):
    """Census-internal consistency checks; returns a dict of results and raises on any failure."""
    cats = list(P5_CATS.values())
    r = {
        "blocks": int(len(d)),
        "geoid_unique": bool(d.census_block_geoid_2020.is_unique),
        "geoid_all_15_char": bool(d.census_block_geoid_2020.str.len().eq(15).all()),
        "geoid_all_miami_dade": bool(d.census_block_geoid_2020.str[:5].eq(STATE + COUNTY).all()),
        "p1_sum": int(d.p1_total.sum()),
        "p1_sum_equals_published_2701767": bool(d.p1_total.sum() == COUNTY_P1_TOTAL),
        "p1_equals_geoheader_pop100": bool((d.p1_total == d.pop100_geo).all()),
        "h1_equals_geoheader_hu100": bool((d.h1_total == d.hu100_geo).all()),
        "all_counts_nonnegative": bool((d.select_dtypes("int64") >= 0).all().all()),
        "h1_occupied_plus_vacant_equals_total": bool((d.h1_occupied + d.h1_vacant == d.h1_total).all()),
        "p5_inst_plus_noninst_equals_total": bool((d.p5_institutional + d.p5_noninstitutional == d.p5_gq_total).all()),
        "p5_categories_sum_to_total": bool((d[cats].sum(axis=1) == d.p5_gq_total).all()),
        "p5_institutional_parts": bool((d[cats[:4]].sum(axis=1) == d.p5_institutional).all()),
        "gq_not_above_p1": bool((d.p5_gq_total <= d.p1_total).all()),
        "household_pop_nonnegative": bool((d.household_pop >= 0).all()),
        "household_pop_sum": int(d.household_pop.sum()),
        "gq_pop_sum": int(d.p5_gq_total.sum()),
        "h1_total_sum": int(d.h1_total.sum()), "h1_occupied_sum": int(d.h1_occupied.sum()), "h1_vacant_sum": int(d.h1_vacant.sum()),
        "blocks_with_population": int((d.p1_total > 0).sum()),
        "blocks_with_gq": int((d.p5_gq_total > 0).sum()),
        "blocks_household_pop_but_no_occupied_units": int(((d.household_pop > 0) & (d.h1_occupied == 0)).sum()),
        "blocks_occupied_units_but_no_household_pop": int(((d.household_pop == 0) & (d.h1_occupied > 0)).sum()),
    }
    bad = [k for k, v in r.items() if isinstance(v, bool) and not v]
    if bad:
        raise ValueError(f"2020 Census block checks failed: {bad}")
    return r


def load_block_polygons(zip_path=None, crs="EPSG:26917"):
    """TIGER/Line 2020 blocks in Miami-Dade, validated, in UTM 17N metres (the What-If export CRS)."""
    import geopandas as gpd
    import pyogrio
    zip_path = Path(zip_path or paths.CENSUS2020_TIGER_ZIP)
    g = pyogrio.read_dataframe(f"zip://{zip_path}", columns=["GEOID20", "COUNTYFP20", "ALAND20", "AWATER20", "POP20", "HOUSING20"],
                               where=f"COUNTYFP20 = '{COUNTY}'")
    g = gpd.GeoDataFrame(g, geometry="geometry").to_crs(crs)
    g["GEOID20"] = g.GEOID20.astype(str)
    invalid = ~g.geometry.is_valid
    n_invalid = int(invalid.sum())
    if n_invalid:
        g.loc[invalid, "geometry"] = g.loc[invalid, "geometry"].make_valid()
    g.attrs["invalid_fixed"] = n_invalid
    return g.rename(columns={"GEOID20": "census_block_geoid_2020"})
