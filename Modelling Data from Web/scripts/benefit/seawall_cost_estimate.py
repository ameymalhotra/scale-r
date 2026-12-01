"""Seawall cost per linear foot from public projects in Miami-Dade and Broward (D-228). Report only: the tool
is not changed.

    /Users/.../Climate-Resilience---Miami-Dade/.venv/bin/python -I scripts/benefit/seawall_cost_estimate.py

Input: data/reference/seawall_cost_projects.csv (compiled by hand from Florida Senate Local Funding Initiative
Requests, city project pages, news reports of contract awards and the SCALE-R database; one row per project,
with its source URL, what the cost covers, and whether it enters the estimate).
Costs to 2025 dollars with annual CPI-U (US city average, all items; data/reference/cpi_u_annual.csv, D-144),
taking the year the cost was stated as the price year. Years after 2025 are taken as 2025 dollars.
Estimate: rows with in_estimate == "yes" (seawall-only, replacement or new, with a stated length and cost).
Percentiles: numpy linear interpolation (Hyndman and Fan type 7). The height test (cost per foot against the new
top elevation or the height raised) runs only with at least MIN_N_HEIGHT projects that state both.
Writes outputs/benefit/typical_projects/seawall_cost_summary.json.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
import paths  # noqa: E402

MIN_N_HEIGHT = 20
TOOL_COST_PER_FT = 3500.0
OUT = paths.OUT_BENEFIT / "typical_projects" / "seawall_cost_summary.json"


def stats(v):
    v = np.asarray(v, float)
    if not len(v):
        return {"n": 0}
    return {"n": int(len(v)), "median": round(float(np.median(v))), "p25": round(float(np.percentile(v, 25))),
            "p75": round(float(np.percentile(v, 75))), "min": round(float(v.min())), "max": round(float(v.max()))}


def main():
    d = pd.read_csv(paths.SEAWALL_COST_CSV, dtype=str, keep_default_na=False)
    cpi = pd.read_csv(paths.CPI_ANNUAL_CSV).set_index("year").factor_to_2025
    num = lambda c: pd.to_numeric(d[c], errors="coerce")
    d["year"] = num("cost_year")
    d["factor"] = d.year.clip(upper=2025).map(cpi)
    d["cost_2025"] = num("cost_usd") * d.factor
    d["length"] = num("length_lf")
    d["per_lf_2025"] = d.cost_2025 / d.length
    have = d.per_lf_2025.notna() & ~d.exclusion_reason.str.contains("duplicate", case=False)
    main_ = d[(d.in_estimate == "yes") & have]
    groups = {
        "seawall_only_replacement_new (the estimate)": main_,
        "plus repair and renovation": d[have & (d.scope == "seawall_only")],
        "plus bundled construction (no grants, design-only or ports)": d[have & d.scope.isin(["seawall_only", "bundled"])
                                                                        & ~d.cost_basis.str.contains("grant|design", case=False)
                                                                        & d.work_type.ne("repair_renovation")],
    }
    R = {"index": "CPI-U annual, US city average, all items (BLS CUUR0000SA0), factor to 2025 (D-144)",
         "tool_cost_per_ft_now": TOOL_COST_PER_FT, "rows_in_file": int(len(d)), "rows_with_cost_and_length": int(have.sum()),
         "groups": {k: stats(g.per_lf_2025) for k, g in groups.items()},
         "estimate_projects": [{"id": r.id, "project": r.project, "year": int(r.year), "length_lf": float(r.length),
                                "cost_2025": round(float(r.cost_2025)), "per_lf_2025": round(float(r.per_lf_2025))}
                               for r in main_.sort_values("per_lf_2025").itertuples()]}
    h = main_.copy()
    h["new_top"] = pd.to_numeric(h.new_top_ft_navd88, errors="coerce")
    h["raised"] = h.new_top - pd.to_numeric(h.existing_top_ft_navd88, errors="coerce")
    for col in ("new_top", "raised"):
        k = h[[col, "per_lf_2025"]].dropna()
        if len(k) >= MIN_N_HEIGHT:
            from scipy.stats import spearmanr
            rho, p = spearmanr(k[col], k.per_lf_2025)
            R[f"height_test_{col}"] = {"n": int(len(k)), "spearman_rho": round(float(rho), 3), "p_value": round(float(p), 4)}
        else:
            R[f"height_test_{col}"] = {"n": int(len(k)), "run": False,
                                       "reason": f"only {len(k)} estimate project(s) state this; the rule needs at least {MIN_N_HEIGHT}"}
    s = R["groups"]["seawall_only_replacement_new (the estimate)"]
    R["proposal"] = {"default_per_ft": s.get("median"), "low_per_ft": s.get("p25"), "high_per_ft": s.get("p75"),
                     "status": "proposal only, tool unchanged until the user confirms"}
    OUT.write_text(json.dumps(R, indent=1))
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main()
