"""Score the blind audit of shoreline measuring points (D-234): the method before D-234 vs after.

    .venv/bin/python -I scripts/benefit/score_shore_audit.py LABELS.csv

The rule was written into the audit README on 2026-12-05, before any label was given (Amey's instruction):
  Labels (what is under the red dot on the tool's satellite basemap): land, water, wetland, bridge, building.
  Each method gives a point either a ground value or none (skipped / no value).
  - land:            correct if the method gives a value.
  - water:           correct if the method gives none (a skipped point labelled water is correct).
  - wetland:         (mangrove or marsh edge) correct if the method gives none; scored and reported separately.
  - bridge/building: correct if the method gives none (a value there is a structure, not the ground).
Reported overall (land, water, bridge, building) and for wetland, each for all points and north / south of 25.70 deg N.
Before = shore_ground_3dep_before_d234.parquet; after = shore_ground_3dep.parquet (same station order; the audit
points' station indexes are in outputs/benefit/audit_shore_ground/points.json).
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
import paths  # noqa: E402

LABELS = ("land", "water", "wetland", "bridge", "building")
NORTH = 25.70
AUDIT = paths.OUT_BENEFIT / "audit_shore_ground"


def correct(label, has_value):
    return has_value if label == "land" else not has_value


def score(df, col):
    out = {}
    for area, m in (("all", np.ones(len(df), bool)), ("north_of_25.70", df.lat >= NORTH), ("south_of_25.70", df.lat < NORTH)):
        d = df[m]
        main = d[d.label != "wetland"]; wet = d[d.label == "wetland"]
        out[area] = {"points": int(len(d)),
                     "overall_correct": f"{int(main[col].sum())} of {len(main)}",
                     "overall_share_pct": round(100 * float(main[col].mean()), 1) if len(main) else None,
                     "wetland_correct": f"{int(wet[col].sum())} of {len(wet)}",
                     "by_label": {lab: f"{int(d[d.label == lab][col].sum())} of {int((d.label == lab).sum())}" for lab in LABELS}}
    return out


def main():
    pts = pd.DataFrame(json.loads((AUDIT / "points.json").read_text()))
    lab = pd.read_csv(sys.argv[1], dtype=str)
    lab["label"] = lab.label.str.strip().str.lower().str.split().str[0]   # "land (mangrove)" -> "land"
    bad = lab[~lab.label.isin(LABELS)]
    if len(bad):
        raise SystemExit(f"unknown or empty labels: {bad.to_dict('records')}")
    ids_pts, ids_lab = set(pts.point_id.astype(str)), set(lab.point_id.astype(str))
    dup = lab.point_id[lab.point_id.duplicated()].tolist()
    if ids_pts != ids_lab or dup:   # PR #15 review: a missing or mistyped id must not silently shrink the sample
        raise SystemExit(f"labels do not match the {len(ids_pts)} sampled points: missing {sorted(ids_pts - ids_lab)}, "
                         f"unknown {sorted(ids_lab - ids_pts)}, duplicated {dup}")
    df = pts.assign(point_id=pts.point_id.astype(str)).merge(lab, on="point_id", validate="one_to_one")
    before = pd.read_parquet(paths.BENEFIT_DIR / "shore_ground_3dep_before_d234.parquet").ground_ft_navd88.to_numpy(float)
    after = pd.read_parquet(paths.SHORE_GROUND_PARQUET).ground_ft_navd88.to_numpy(float)
    df["before_value"] = np.isfinite(before[df.station])
    df["after_value"] = np.isfinite(after[df.station])
    df["before_ok"] = [correct(a, b) for a, b in zip(df.label, df.before_value)]
    df["after_ok"] = [correct(a, b) for a, b in zip(df.label, df.after_value)]
    R = {"rule": __doc__.split("Labels")[1].split("Before =")[0].strip(), "before": score(df, "before_ok"), "after": score(df, "after_ok"),
         "points": df[["point_id", "lat", "label", "before_value", "after_value", "before_ok", "after_ok"]].to_dict("records")}
    (AUDIT / "audit_scores.json").write_text(json.dumps(R, indent=1, default=bool))
    print(json.dumps({k: R[k] for k in ("before", "after")}, indent=1))


if __name__ == "__main__":
    main()
