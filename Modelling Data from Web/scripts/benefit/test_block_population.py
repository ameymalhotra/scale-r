"""Tests for the 2020 block apportionment (D-236). Standard library unittest, synthetic data, no files read.

    .venv/bin/python -I "Modelling Data from Web/scripts/benefit/test_block_population.py"
"""
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_block_population as bbp  # noqa: E402
import census_blocks_2020 as cb  # noqa: E402

CATS = list(cb.P5_CATS.values())


def blocks(rows):
    """rows: geoid -> dict(p1, gq={cat: n}, h1=...)"""
    out = []
    for g, r in rows.items():
        d = {"census_block_geoid_2020": g, "p1_total": r["p1"], "h1_total": r.get("h1", 0), "h1_occupied": r.get("h1", 0), "h1_vacant": 0}
        for c in CATS:
            d[c] = r.get("gq", {}).get(c, 0)
        d["p5_gq_total"] = sum(d[c] for c in CATS)
        d["household_pop"] = d["p1_total"] - d["p5_gq_total"]
        out.append(d)
    return pd.DataFrame(out)


def records(rows):
    """rows: list of dicts with fd_id, pb, blk, occ, units, sqft, dor, post (post-2020), hue (optional override)."""
    d = pd.DataFrame(rows)
    d["physical_building_id"] = d.pb
    d["census_block_geoid_2020"] = d.blk
    d["eligible"] = ~d.get("post", pd.Series(False, index=d.index)).fillna(False).astype(bool)
    d["hh_component"] = d.occ.isin(bbp.RES_OCC) | (d.units > 0)
    d["hue"] = np.where(d.hh_component, d.units.where(d.units > 0), np.nan)
    if "hue_override" in d:
        d["hue"] = d.hue_override
    m = bbp.gq_masks(d.occ, d.dor)
    for c, (p, s) in m.items():
        d[f"gqp_{c}"], d[f"gqs_{c}"] = p, s
    d["gq_candidate"] = np.any([p for p, _ in m.values()], axis=0)
    d["post2020_excluded"] = ~d.eligible
    return d


def run(recs, blks):
    r, a, gq = bbp.allocate(recs, blks)
    r = bbp.to_buildings(r)
    r["block_p1"] = r.census_block_geoid_2020.map(blks.set_index("census_block_geoid_2020").p1_total).astype(float)
    r["population_allocation_flag"] = bbp.allocation_flags(r)
    a2, chk = bbp.reconcile(a, blks, r)
    return r, a2, gq, chk


class Basics(unittest.TestCase):
    def test_household_shares_and_conservation(self):
        B = blocks({"A": {"p1": 10}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES3E", "units": 4, "sqft": 9000, "dor": "003"}])
        r, a, gq, chk = run(R, B)
        self.assertTrue(chk["passed"])
        self.assertAlmostEqual(r.set_index("fd_id").residents_block2020[1], 2.0)
        self.assertAlmostEqual(r.set_index("fd_id").residents_block2020[2], 8.0)

    def test_no_intermediate_rounding(self):
        B = blocks({"A": {"p1": 10}})
        R = records([{"fd_id": i, "pb": i, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1000, "dor": "001"} for i in range(3)])
        r, *_ = run(R, B)
        self.assertTrue(np.allclose(r.residents_block2020, 10 / 3))
        self.assertNotEqual(r.residents_block2020.iloc[0], round(r.residents_block2020.iloc[0], 2))

    def test_mixed_use_counted_once_on_carrier(self):
        B = blocks({"A": {"p1": 12}})
        R = records([{"fd_id": 10, "pb": 10, "blk": "A", "occ": "COM1", "units": 0, "sqft": 3000, "dor": "012"},
                     {"fd_id": 11, "pb": 10, "blk": "A", "occ": "RES3B", "units": 3, "sqft": 3000, "dor": "012"},
                     {"fd_id": 12, "pb": 12, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        s = r.set_index("fd_id")
        self.assertAlmostEqual(s.bldg_residents_block2020[10], 9.0)
        self.assertAlmostEqual(s.bldg_residents_block2020[11], 9.0)        # both records show the building total
        self.assertAlmostEqual(s.residents_block2020[10] + s.residents_block2020[11], 9.0)   # sum over records counts once
        self.assertEqual(int(s.population_carrier[[10, 11]].sum()), 1)
        self.assertTrue(s.population_carrier[11])                           # the residential record carries it
        self.assertAlmostEqual(r.residents_block2020.sum(), 12.0)

    def test_commercial_only_gets_zero(self):
        B = blocks({"A": {"p1": 5}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "COM4", "units": 0, "sqft": 5000, "dor": "011"},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, *_ = run(R, B)
        s = r.set_index("fd_id")
        self.assertEqual(s.residents_block2020[1], 0.0)
        self.assertEqual(s.population_allocation_flag[1], "zero_not_residential")

    def test_post_2020_zero_and_population_to_others(self):
        B = blocks({"A": {"p1": 6}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001", "post": True},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        s = r.set_index("fd_id")
        self.assertEqual(s.residents_block2020[1], 0.0)
        self.assertEqual(s.population_allocation_flag[1], "zero_built_after_2020")
        self.assertAlmostEqual(s.residents_block2020[2], 6.0)
        self.assertTrue(chk["passed"])

    def test_populated_block_with_only_post_2020_is_unallocated(self):
        B = blocks({"A": {"p1": 7}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES3A", "units": 2, "sqft": 2000, "dor": "008", "post": True}])
        r, a, gq, chk = run(R, B)
        self.assertEqual(a.loc["A", "unalloc_household"], 7.0)
        self.assertEqual(r.residents_block2020.sum(), 0.0)
        self.assertTrue(chk["passed"])

    def test_zero_population_block(self):
        B = blocks({"A": {"p1": 0}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        self.assertEqual(r.residents_block2020.iloc[0], 0.0)
        self.assertEqual(r.population_allocation_flag.iloc[0], "zero_block_no_population")

    def test_populated_block_without_buildings(self):
        B = blocks({"A": {"p1": 4}, "B": {"p1": 3, "gq": {"gq_nursing": 3}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        self.assertEqual(a.loc["B", "unalloc_household"] + a.loc["B", "unalloc_gq"], 3.0)
        self.assertEqual(r.residents_block2020.sum(), 4.0)                 # nothing crosses into block A
        self.assertTrue(chk["passed"])

    def test_missing_weight_is_excluded_and_flagged(self):
        B = blocks({"A": {"p1": 5}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES3A", "units": 0, "sqft": 0, "dor": "008", "hue_override": np.nan},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001", "hue_override": 1.0}])
        r, a, gq, chk = run(R, B)
        s = r.set_index("fd_id")
        self.assertEqual(s.population_allocation_flag[1], "unavailable_no_weight")
        self.assertAlmostEqual(s.residents_block2020[2], 5.0)


class GroupQuarters(unittest.TestCase):
    def test_gq_matched_not_double_counted(self):
        B = blocks({"A": {"p1": 110, "gq": {"gq_nursing": 100}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES6", "units": 0, "sqft": 40000, "dor": "074"},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        s = r.set_index("fd_id")
        self.assertAlmostEqual(s.residents_gq_2020[1], 100.0)
        self.assertAlmostEqual(s.residents_household_2020[1], 0.0)
        self.assertAlmostEqual(s.residents_household_2020[2], 10.0)
        self.assertAlmostEqual(r.residents_block2020.sum(), 110.0)
        self.assertEqual(gq.set_index("category").matched_primary["gq_nursing"], 100.0)

    def test_gq_split_by_size(self):
        B = blocks({"A": {"p1": 300, "gq": {"gq_correctional_adult": 300}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES5", "units": 0, "sqft": 10000, "dor": "087"},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES5", "units": 0, "sqft": 20000, "dor": "087"}])
        r, *_ = run(R, B)
        s = r.set_index("fd_id")
        self.assertAlmostEqual(s.residents_gq_2020[1], 100.0)
        self.assertAlmostEqual(s.residents_gq_2020[2], 200.0)

    def test_unmatched_gq_falls_back_to_residential_and_is_flagged(self):
        B = blocks({"A": {"p1": 14, "gq": {"gq_other_noninstitutional": 6}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        s = r.set_index("fd_id")
        self.assertAlmostEqual(s.residents_gq_fallback_2020[1], 3.0)
        self.assertAlmostEqual(s.residents_gq_2020[1], 3.0)
        self.assertAlmostEqual(s.residents_household_2020[1], 4.0)
        self.assertEqual(s.population_allocation_flag[1], "allocated_incl_gq_fallback")
        self.assertEqual(a.loc["A", "gq_other_noninstitutional_tier"], "residential_fallback")
        self.assertTrue(chk["passed"])

    def test_gq_with_nothing_eligible_is_unallocated(self):
        B = blocks({"A": {"p1": 50, "gq": {"gq_military": 50}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "COM4", "units": 0, "sqft": 5000, "dor": "011"}])
        r, a, gq, chk = run(R, B)
        self.assertEqual(a.loc["A", "unalloc_gq"], 50.0)
        self.assertEqual(r.residents_block2020.sum(), 0.0)
        self.assertTrue(chk["passed"])

    def test_secondary_tier_when_no_primary(self):
        B = blocks({"A": {"p1": 29, "gq": {"gq_military": 29}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "COM1", "units": 0, "sqft": 1000, "dor": "088"},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "COM7", "units": 0, "sqft": 3000, "dor": "088"}])
        r, a, gq, chk = run(R, B)
        self.assertAlmostEqual(r.set_index("fd_id").residents_gq_2020[2], 29 * 0.75)
        self.assertEqual(a.loc["A", "gq_military_tier"], "secondary")

    def test_post_2020_gq_building_excluded(self):
        B = blocks({"A": {"p1": 80, "gq": {"gq_nursing": 80}}})
        R = records([{"fd_id": 1, "pb": 1, "blk": "A", "occ": "RES6", "units": 0, "sqft": 9000, "dor": "074", "post": True},
                     {"fd_id": 2, "pb": 2, "blk": "A", "occ": "RES1", "units": 1, "sqft": 1500, "dor": "001"}])
        r, a, gq, chk = run(R, B)
        s = r.set_index("fd_id")
        self.assertEqual(s.residents_gq_2020[1], 0.0)
        self.assertAlmostEqual(s.residents_gq_fallback_2020[2], 80.0)


class Rules(unittest.TestCase):
    def test_year_rules(self):
        y, flag, excl, mixed = bbp.year_rules([1990, 2020, 2021, 2023, np.nan, 2010], [1990, 2020, 2021, 2023, np.nan, 2022],
                                              [True, True, True, False, True, True], [True, True, True, True, True, True])
        self.assertEqual(list(flag), ["known_le2019", "built_2020", "built_after_2020", "after_2020_multi_building_parcel", "unknown", "known_le2019"])
        self.assertEqual(list(excl), [False, False, True, False, False, False])
        self.assertEqual(list(mixed), [False, False, False, False, False, True])

    def test_nearest_parcel_match_is_not_reliable_for_exclusion(self):
        _, flag, excl, _ = bbp.year_rules([2022], [2022], [True], [False])
        self.assertFalse(excl[0])
        self.assertEqual(flag[0], "after_2020_multi_building_parcel")

    def test_physical_ids(self):
        ids = bbp.physical_building_ids([1.0, 1.0, 2.0], [5.0, 5.0, 5.0], [30, 20, 10])
        self.assertEqual(list(ids), [20, 20, 10])

    def test_hue_hierarchy(self):
        rec = pd.DataFrame({"fd_id": [1, 2, 3, 4], "occ": ["RES3A", "RES3A", "RES3A", "COM1"], "hh_component": [True, True, True, False],
                            "resunits": [2, 0, 0, 0], "no_res_unts_parcel": [2, 3, np.nan, np.nan], "sqft": [2000.0, 1800.0, 2100.0, 900.0],
                            "ftprntsqft": [1000.0, 900.0, 700.0, 900.0], "x": [0.0, 10, 20, 30], "y": [0.0, 0, 0, 0], "tract": ["t"] * 4})
        # calibration needs MIN_N comparables: add 12 known RES3A records of 1,000 sq ft per unit
        extra = pd.DataFrame({"fd_id": range(100, 112), "occ": "RES3A", "hh_component": True, "resunits": 2, "no_res_unts_parcel": 2.0,
                              "sqft": 2000.0, "ftprntsqft": 1000.0, "x": 5.0, "y": 5.0, "tract": "t"})
        rec = pd.concat([rec, extra], ignore_index=True)
        single = np.array([False, True, False, False] + [False] * 12)
        w, method, uobs, calib = bbp.hue_weights(rec, single)
        self.assertEqual(list(method[:4]), ["nsi_resunits", "dor_parcel_units", "floor_area_calibrated", "not_residential"])
        self.assertEqual(w[1], 3.0)
        self.assertAlmostEqual(w[2], 2.1)          # 2,100 sq ft / 1,000 sq ft per unit (same size class), fractional kept
        self.assertTrue(np.isnan(uobs[2]))         # estimated units are not reported as observed
        self.assertEqual(calib.level.iloc[0], "tract")
        self.assertEqual(int(calib.n_comparables.iloc[0]), 13)

    def test_pl_checks_raise_on_inconsistency(self):
        d = blocks({"A": {"p1": 5, "gq": {"gq_nursing": 9}}})
        for c in ["p5_institutional", "p5_noninstitutional", "pop100_geo", "hu100_geo"]:
            d[c] = 0
        d["census_block_geoid_2020"] = "120860001001000"
        with self.assertRaises(ValueError):
            cb.validate_pl(d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
