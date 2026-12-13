# Residents per building from 2020 Census blocks (D-236): implementation report

Date 2026-12-06/07 · Claude Code · branch `block-population-2020` (worktree `.claude/worktrees/block-pop`, based on `whatif-grid` `2576e5f`) · **local only: nothing committed, pushed, uploaded or deployed; production tiles not regenerated.**

Core method approved by Prof. Praharaj on 2026-12-06: 2020 Census block populations, used as published (no scaling to 2025 or 2026), distributed over each block's residential buildings; residents only. Everything else below is an implementation refinement (marked in the decision record D-236).

Every countywide population figure in this report is given with its allocated / unallocated / coverage split. County total (P1): **2,701,767 = 2,695,852 allocated to buildings + 5,915 unallocated (99.78% coverage)**.

---

## A. Plain-language summary

The What-If tool used to copy each building's "residents" from the Army Corps' National Structure Inventory (NSI 2026). NSI spreads 2025-level tract populations evenly over homes and rounds to whole people, does not publish its formula, and puts some institutional populations on odd records (1,858 people on a 16-unit building).

Now the tool starts from the 2020 Census count for each city block (31,622 blocks in Miami-Dade). It splits each block's population in two: people in ordinary homes (households), and people in group living quarters such as jails, nursing homes and dormitories. Household residents are shared among the block's homes in proportion to their number of dwelling units, so a 20-unit building gets 20 times the share of a house. Group-quarters residents go to buildings of a matching type in the same block (a nursing home, a jail, a dorm). If there is none, they go to the block's homes, and the tool flags it. Nobody is moved from one block to another. Buildings built after the 2020 Census get 0, because nobody lived in them in 2020. People the method cannot place (5,915, 0.22%) are listed separately and never counted in "residents protected".

Each building now has one combined population, even when the inventory splits it into several records (shops below flats), and a project counts it once. Numbers keep their decimals and are rounded only on screen. The old NSI number is kept in the data for comparison.

The figures are 2020 residents. The county grew about 3.7% from April 2020 to July 2025 (Census estimates, below), and this growth is deliberately not added.

## B. Sources

| Dataset | Publisher | Product and version | Data year | Release year | Download URL | Download date | Table ID / filename |
|---|---|---|---|---|---|---|---|
| 2020 Census Redistricting Data, Florida | U.S. Census Bureau | P.L. 94-171 Summary File, legacy format | 2020 (Census Day 1 Apr 2020) | 2021 (file last-modified 12 Aug 2021) | https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/Florida/fl2020.pl.zip | 2026-12-07 02:39 UTC | P1 (P0010001), H1 (H0010001-3), P5 (P0050001-10); block summary level 750, county 086; `fl2020.pl.zip`, sha256 `fdcc9818…` |
| 2020 tabulation blocks, Florida | U.S. Census Bureau | TIGER/Line 2020, TABBLOCK20 | 2020 | file last-modified 6 Jan 2023 | https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_12_tabblock20.zip | 2026-12-07 02:39 UTC | `tl_2020_12_tabblock20.zip`, sha256 `ce5d7a02…` (identical to the copy already in `data/raw/boundaries/`), `COUNTYFP20='086'` |
| National Structure Inventory | USACE HEC | NSI 2026 Base (API) | pop. April 2025; units reconciled to 2020 | not stated | `https://nsi.sec.usace.army.mil/nsiapi/structures?fips=12086&fmt=fc` | 2026-11-11 (existing, D-130) | `nsi_2026_api_12086.geojson`: `fd_id`, point, `occtype`, `resunits`, `sqft`, `ftprntsqft`, `cbfips`, `pop2amu65+pop2amo65` (kept as `residents_nsi`) |
| Tax roll (NAL) 2026 final | Florida DOR | NAL 2026 final, Miami-Dade | 2026 roll | 2026 | existing (D-121) | existing | `NAL23F202601.csv`: `ACT_YR_BLT`, `EFF_YR_BLT` (checked, not used), `NO_RES_UNTS`, `DEL_VAL`, `NCONST_VAL`, `DOR_UC`; owner fields never read |
| Parcels and condo points 2026 | Florida DOR | 2026 parcel shapefile | 2026 | 2026 | existing (D-122) | existing | via `buildings.parquet` (`parcel_geo_id`, `parcel_match`, `dor_uc_mode`, `no_res_unts_parcel`) |
| NAL user guide | Florida DOR | 2026 NAL/SDF/NAP Users Guide | 2026 | 2026 | existing | existing | field definitions `ACT_YR_BLT`, `EFF_YR_BLT`, `NO_RES_UNTS`, `DEL_VAL`, `NCONST_VAL`, land use codes |
| Vintage 2025 county estimates (limitation only) | U.S. Census Bureau | co-est2025-alldata | 2020–2025 | 2026 (file 26 Mar 2026) | https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/counties/totals/co-est2025-alldata.csv | read 2026-12-06 (not stored) | Miami-Dade ESTIMATESBASE2020 2,701,762; POPESTIMATE2025 2,802,029 |
| Invariants (method) | U.S. Census Bureau | "Invariants Set for 2020 Census Data Products", 25 Nov 2020 | | 2020 | https://www.census.gov/programs-surveys/decennial-census/decade/2020/planning-management/process/disclosure-avoidance/2020-das-updates/2020-11-25.html | read 2026-12-06 | |
| Fact sheet (method) | U.S. Census Bureau | "Protecting the Confidentiality of the 2020 Census Redistricting Data", D-FS-GP-EN-049, Aug 2021 | | 2021 | https://www.census.gov/content/dam/Census/library/factsheets/2021/protecting-the-confidentiality-of-the-2020-census-redistricting-data.pdf | read 2026-12-06 | |

The Census Data API (`api.census.gov/data/2020/dec/pl`) now refuses keyless requests (HTTP 302 to `missing_key.html`). I did not request a key (that means creating an account). The same P.L. 94-171 product came from the official summary file. Full log: `Modelling Data from Web/data/raw/census2020/download_log.json`. No other dataset was downloaded.

## C. Methodology

The steps run in exactly the order the amendment asked for, in `build_block_population.py`.

**1. Physical buildings.** I reused the existing D-218 rule (M11): NSI records at an identical point are one building. `physical_building_id` = the smallest `fd_id` in the group, which stays stable while NSI is unchanged. 627,252 records form 570,111 buildings; 91,808 records belong to 34,667 multi-record buildings. NSI's `bid` was not used, because 47,994 records have it blank (M11). Original `fd_id` values are kept. Each building's total is put on one **carrier** record: the one with the largest housing-unit weight, then the most group-quarters residents, then the largest floor area, then the smallest `fd_id`. Its other records hold 0, so any sum over records counts the building once. A `bldg_*` copy of the total sits on every record, for the card and for "residents protected".

**2. Census block.** No footprint polygons are on disk; NSI gives only a point. So the representative point is the NSI point (NSI places it on the footprint). I ran a point-in-polygon join (`intersects`, so points on an edge are caught) against the TIGER 2020 blocks in UTM 17N (EPSG:26917); the TIGER geometries were checked and 0 were invalid. Results: 0 records unmatched, 0 on an edge, 0 buildings split across blocks. 116 records (111 houses) differ from NSI's own `cbfips`; mine is used and the difference is reported. There is no nearest-block fallback. GEOIDs are 15-character strings.

**3. Census controls.** `household_pop = P1 - P5_001`. Checks, all passed:
- P1 sums to **2,701,767**;
- P1 equals the geoheader POP100 and H1 equals HU100;
- H1 occupied + vacant = total;
- the P5 categories add to P5 total, institutional + non-institutional = total;
- no negative counts, group quarters never above P1.

Totals: household 2,663,050; group quarters 38,717; housing units 1,074,685 (967,414 occupied, 107,271 vacant). 492 blocks have household population but no occupied units, and 12 have the reverse. The Census fact sheet says the separate person and housing universes cause this ("more households than people", Aug 2021).

**4. Eligibility.**
- *Residential components:* NSI RES1, RES2 and RES3A–F, plus any record with NSI `resunits > 0`. That covers the residential part of mixed-use records, plus some RES4 and RES6 records that NSI gives housing units. Other records get no household population.
- *Group-quarters candidates* by P5 category: see the mapping table in D.
- *Construction year (amendment rule 3):* the field is the tax roll `ACT_YR_BLT`, which the DOR guide defines as the actual year the parcel's primary structure was built (p. 18). `EFF_YR_BLT` is never used: it is renovation-adjusted, later than `ACT_YR_BLT` on 135,463 records and never earlier. Field checks: 70,700 of 939,447 records are blank, none after 2026 and none before 1800. Per parcel I take the earliest and latest `ACT_YR_BLT` over its NAL records, which covers condo units. Rules:
  - 2021 or later: **0 historical residents**, but only where that is reliable, meaning the building is the only physical building on a parcel it lies inside. That is 10,510 buildings.
  - 2021 or later on a multi-building parcel: kept eligible and flagged (1,129 buildings). The year describes only the parcel's primary structure.
  - 2020: eligible, flagged `built_2020` (3,536).
  - Unknown: eligible, flagged `unknown` (17,111).
  - A parcel with an older primary structure and a newer record is flagged as possible redevelopment (1,981 records).
  - The same rules apply to group quarters.

**5. Housing-unit-equivalent (HUE) weights**, recorded per record in `population_weight_method`:
1. `nsi_resunits`: the record's unit count in NSI. Chosen as the direct count because it is per record and matches H1 best (see 9).
2. `dor_parcel_units`: tax roll `NO_RES_UNTS`, only when the record is the parcel's only residential component.
3. `floor_area_calibrated`: floor area / area-per-unit.
4. `footprint_calibrated`: same rule on footprint area.

Missing values are never treated as 0 units. No occupancy-type default is used. Calibration (amendment rule 1): comparables are records with NSI units, the same NSI type and the same county size quintile of floor area. The search widens step by step: same tract (if at least **10** comparables), then within **3 km**, then county in the same size class, then county all sizes. The ratio is the median of floor area per unit. Weights stay fractional. Raw unit counts and raw square feet are never mixed: estimated units are in unit-equivalents.

**6. Household allocation.** `building = block_household × weight / Σ eligible weights in block`, in float64. A block with 0 household population gives 0.

**7. Group quarters**, per P5 category, block by block:
- (i) **primary** compatible records;
- else (ii) **secondary** compatible records, both shared by NSI floor area (a size proxy; no capacity data exists);
- else (iii) the block's residential buildings by HUE, flagged `residential_fallback`;
- else (iv) unallocated.

Group-quarters residents are kept in `residents_gq_2020` (the fallback part also in `residents_gq_fallback_2020`), separate from household residents.

**8. Unallocated population** stays in the block audit (`block_population_audit.parquet`). It is never put on a building, moved to another block or counted as protected. Check, per block: `P1 = allocated household + allocated GQ + unallocated household + unallocated GQ`, with a tolerance of 1e-6 persons. The largest error is 2.3e-13.

**9. H1 validation.** The primary check is H1 total housing units, which is published without noise. The Census Bureau's invariants page (25 Nov 2020) lists "Total housing units (at the census block level)" among statistics "published without noise infusion". The Aug 2021 fact sheet gives the same list (state population, block group-quarters facilities by type, block housing units). Occupied/vacant counts and block population are not invariants, so they are secondary diagnostics only; the fact sheet says "Block-level data are noisy and should be aggregated before use." H1 is used only for diagnostics: nothing is rescaled, and no single building is assumed vacant.

**10. Scenario aggregation.** "Estimated residents protected" adds each protected physical building's total once, the first time any of its records has damage avoided (D-218 rule). It uses only allocated residents. A building with no estimate is counted apart ("N buildings without data") and never as NSI or as 0. The NSI value is no longer exported, so there is no silent fallback.

## D. Results and validation

### Countywide reconciliation
| | Persons | Note |
|---|---|---|
| 2020 P1 total | 2,701,767 | matches the published figure exactly |
| Allocated to buildings | **2,695,852 (99.78%)** | household 2,657,601 + GQ 38,251 (of which 6,945 by residential fallback) |
| Unallocated | **5,915 (0.22%)** | household 5,449 + GQ 466, in 199 blocks |
| Household: allocated + unallocated | 2,657,601 + 5,449 = 2,663,050 | = P1 − P5 |
| GQ: allocated + unallocated | 38,251 + 466 = 38,717 | = P5 |
| Old NSI total (all records) | 2,881,572 | +6.7% vs P1 (2025 level, tract pools) |
| In flooding records (wet in ≥ 1 storm) | new 1,735,024 (allocated only) vs NSI 1,851,081 | |

Block conservation: all 31,622 blocks pass (largest error 2.3e-13 persons). In 199 blocks the building sum is below P1; the difference is exactly the unallocated population (5,915 in total).

### Unallocated population, by cause (proposed resolutions, not implemented)
| Cause | Blocks | Household | GQ | H1 units there | Likely reason / proposal |
|---|---|---|---|---|---|
| No NSI record in the block | 102 | 3,204 | 133 | 1,055 | NSI missing the building, or its point lies in a neighbouring block. In 62 of 102 blocks, the rest of the block group has at least as many building units as the whole block group's H1, which fits "point in the neighbour". Proposal (needs your OK): move a block's population to buildings in the same **block group** only when the block group's surplus units cover the block's H1. |
| Only non-residential records | 81 | 1,564 | 324 | 466 | Homes coded as commercial or other in NSI (live-work, mobile home parks under COM/AGR). Proposal: let tax roll residential units (`NO_RES_UNTS > 0`) make a non-RES record eligible. Needs your OK. |
| Only post-2020 residential | 16 | 681 | 9 | 306 | **Redevelopment**: the 2020 homes were replaced. Kept unallocated as the amendment says (rule 4). |

Edge cases: 159 populated blocks have no eligible residential building. 1,021 residential buildings sit in 271 zero-population blocks (0, flagged `zero_block_no_population`). 0 residential records lack a weight. 447 block-category pairs used the GQ residential fallback.

Redevelopment evidence, flagged per block: **2,278** populated blocks (262,989 residents) contain a reliably post-2020 building or a parcel with old and new structures. Separately, 5,844 populated blocks hold a parcel with a 2026 deletion value (`DEL_VAL > 0`). That value covers any removal, even a shed, so it is weak evidence and is reported apart. Where eligible buildings remain, the block's residents go to them as normal; the method cannot tell how many lived in the demolished buildings.

### Weighting methods
| Method | Records | Household residents | Share |
|---|---|---|---|
| `nsi_resunits` (direct count) | 524,445 | 2,657,351.6 | 99.991% |
| `dor_parcel_units` | 1 | 8.25 | 0.0003% |
| `floor_area_calibrated` (estimated) | 38 (all RES3A with 0 NSI units) | 241.2 | 0.009% |
| `footprint_calibrated` | 0 | 0 | 0 |
| no weight | 0 | n/a | |

So 99.99% of allocated household population rests on directly available unit counts and 0.009% on estimates.

Calibration samples: tract level 7 records (13 comparables each); within 3 km 30 records (median 92, minimum 19); county size class 1 record (7,540). Median area per unit was 2,825 / 2,372 / 1,332 sq ft respectively. Per-record table: `outputs/block_population/calibration.csv`.

### H1 validation (H1 total = primary; occupied/vacant = secondary)
| | Value |
|---|---|
| H1 total housing units (invariant) | 1,074,685 |
| Building units, eligible: observed / estimated | 1,118,907 / 113.3 (+4.1% vs H1) |
| All building units, including post-2020 | 1,134,551 |
| Blocks with an exact match | 21,814 of 31,622 (69%) |
| Blocks within ±2 units | 28,225 (89%) |
| Mean / median / 95th pct absolute difference | 2.78 / 0 / 6 units |
| Large discrepancy (≥ 10 units and ≥ 25% of H1) | 791 blocks |
| Blocks with H1 occupied > 0 but no eligible residential (secondary) | 130 |
| County household population per occupied unit (secondary) | 2.75; blocks with ≥ 10 occupied units: median 3.07, IQR 2.57–3.59 |

By dominant residential type, the mean absolute difference per block is RES1 0.87, RES3A 2.6, RES3C 5.5, RES3D 10.5, RES3E 11.9, RES3F 36.0 (`h1_by_type.csv`). Discrepancies grow with building size: one high-rise placed in a neighbouring block, or counted with units built after 2020, moves dozens of units.

**Caution:** NSI units match H1 exactly in 69% of blocks. That suggests USACE built `resunits` from 2020 block housing counts, so H1 is not a fully independent check of NSI units. Tax roll units (an independent count) fit H1 worse: median relative error 3.2% vs 0 for NSI, in blocks with ≥ 20 units. They are used in the sensitivity test below.

### Group quarters: mapping (from inspected records) and results
Checked by listing every record in the 720 blocks with group quarters. RES5 and RES6 are not one-to-one with P5: jails and juvenile halls are RES5 on government land (DOR 080, 086, 087); FIU and UM dorms are RES3 and EDU2 on 072 and 087; the military block has only COM records on federal land (088); "other non-institutional" (group homes) is mostly in ordinary houses.

| P5 category | Primary compatible | Secondary | Pop | Primary | Secondary | Res. fallback | Unalloc. |
|---|---|---|---|---|---|---|---|
| Adult correctional | RES5 on government land (080, 081, 086–089) | any record on government land, 073, 075, 085 | 11,692 | 10,334 | 561 | 797 | 0 |
| Juvenile | RES5 on government or 075 land | government, 071, 073, 075, 085 | 125 | 68 | 39 | 18 | 0 |
| Nursing | RES6; residential on 006, 074, 078 | COM6, COM7; 006, 073, 074, 078, 085 | 7,898 | 7,209 | 106 | 583 | 0 |
| Other institutional | COM6; RES6 on 073, 078, 085 | 073, 078, 085; COM7 | 465 | 440 | 0 | 25 | 0 |
| College housing | RES3, RES4, RES5 on 072, 084, 087 | EDU2; 072, 084 | 10,741 | 8,632 | 1,048 | 1,061 | 0 |
| Military | RES1–RES5 on 081, 088 | any record on 081, 088 | 29 | 0 | 29 | 0 | 0 |
| Other non-institutional | RES5, RES6; residential on 007, 071, 075 | RES4; 007, 071, 075 | 7,767 | 2,523 | 317 | 4,461 | 466 |
| **Total** | | | **38,717** | **29,206** | **2,100** | **6,945** | **466** |

### Building-level checks (all passed)
- No resident value is negative or non-finite (population weights are 0, not NaN, for non-residential records).
- Total = household + GQ on every record (error ≤ 3e-14).
- Commercial-only buildings: 45,834, with 0 household residents. 497 carry group-quarters residents only (prisons, hospitals, campus buildings), through the documented mapping.
- Post-2020 excluded buildings with residents: 0.
- Exactly one carrier per building; the record sum equals the building total (error 0); the building total is the same on all its records.
- NSI population kept unchanged as `residents_nsi` (equal to `pop2amu65 + pop2amo65` on all 627,252 records).
- Group-quarters residents are never added to household residents (separate pools; tests).
- No intermediate rounding: float64 in Python; float32 only in tiles (relative error ≤ 5.5e-8 measured on 5,000 records); `Math.round` only at display.

### Example buildings (the same records as the audit)
| | House | House (dry) | 23-unit apartment | Shop | 16-unit record with 1,858 |
|---|---|---|---|---|---|
| fd_id / physical id | 100165143 / 100165143 | 99857851 / 99857851 | 100117553 / 100117553 (+ IND5, COM1, COM2, AGR1 records) | 99773062 / 99773062 | 100012699 / 100012699 (+ EDU2, EDU1, COM4, COM8, COM1) |
| Type | RES1 | RES1 | RES3E, 4 stories | COM4 | RES3D on DOR 087 (FIU campus) |
| Block | 120860065012014 | 120860001152013 | 120860034004001 | 120860024031017 | 120860089041007 |
| Block P1 / GQ / H1 | 63 / 0 / 22 | 132 / 0 / 48 | 112 / 0 / 64 | 25 / 0 / 4 | 2,702 / 2,656 / 16 |
| Units (weight), method | 1, nsi_resunits | 1, nsi_resunits | 23, nsi_resunits | 0, not residential | 16, nsi_resunits |
| Block eligible weights | 23 | 44 | 240 | 6 | 16 |
| NSI (record / building) | 3 / 3 | 1 / 1 | 29 / 30 | 0 / 0 | 1,858 / 2,103 |
| New household | 2.74 | 3.00 | 10.73 | 0 | 46 |
| New GQ | 0 | 0 | 0 | 0 | 2,656 (2,272 college housing, primary match; 384 other non-institutional, residential fallback) |
| **New total** | **2.74** | **3.00** | **10.73** | **0** | **2,702** |
| Why it differs | 63 people / 23 units, block level instead of the NSI tract rate rounded up | the block averages 3.0 people per unit vs the NSI tract rate 1.17 | NSI puts 240 units in the block vs 64 in H1 (a 175-unit 1989 RES3F and 63 RES3E units; a second 175-unit RES3F built 2021 is excluded). 112 people over 240 units = 0.47 per unit; a large-discrepancy block (flagged) | not residential | the only residential building on FIU's campus block: all 2,656 group-quarters residents land on it. The method works as specified, but the placement is coarse; FIU has several halls that NSI codes EDU2 |

### What-If scenario comparison (same walls, homes, heights, floods and thresholds; only population changes)
"NSI tool" is what the tool showed (NSI summed over protected records). "NSI per building" uses the new counting rule with old numbers, so it shows how much of the change comes from the counting rule: all residents of every protected building, instead of only the residents on records whose own damage fell (corrected 2026-12-13; the earlier wording "counting each mixed-use building once" suggested removing double counting, which is not what happens).

| Scenario | Buildings protected | NSI tool | NSI per building | **New 2020** | Diff vs tool | % | Alt: tax roll units | Alt: floor area | GQ in new |
|---|---|---|---|---|---|---|---|---|---|
| B1 seawall, Miami Beach bayfront (+7 ft) | 67 | 790 | 1,006 | **1,063** | +273 | +34.6% | 1,058 | 1,042 | 0 |
| E4 raise 1 home, Miami Shores (+3 ft) | 1 | 2 | 2 | **2.3** | +0.3 | +14% | 2.3 | 3.7 | 0 |
| E8 raise 1 home, Brownsville (+3 ft) | 1 | 4 | 4 | **1.9** | −2.1 | −54% | 1.9 | 1.6 | 0 |
| Single-family square 561_2823 (all 433 flooding, +3 ft) | 433 | 1,518 | 1,518 | **1,519** | +1 | +0.1% | 1,531 | 1,551 | 0 |
| Raise 50 most damaged homes, same square (tool mode) | 50 | 169 | 169 | **153** | −16 | −9.6% | 155 | 165 | 0 |
| Dense multifamily 581_2852 (89 records, +3 ft) | 37 | 2,426 | 4,509 | **3,101** | +675 | +27.8% | 3,213 | 4,397 | 5 |
| Commercial district 573_2852 (135 records) | 66 | 605 | 605 | **454** | −151 | −25.0% | 535 | 456 | 0 |
| Mixed-use 562_2850 (1,905 records) | 1,121 | 6,742 | 6,848 | **7,116** | +374 | +5.6% | 7,110 | 7,040 | 0 |
| Group quarters 572_2844 (251 records) | 97 | 4,757 | 5,057 | **3,856** | −901 | −18.9% | 3,857 | 3,847 | 3,476 |

How to read the table:
- **Counting:** the old tool missed a building's residents when only another record of the building (commercial, or a ground-floor record NSI codes AGR1) was protected. That accounts for most of B1 and the dense multifamily square (NSI 2,426 → 4,509 with the new counting). Nothing was counted twice before: NSI splits a building's people across its records, it does not repeat them.

#### B1, E4, E8: population vs counting (added 2026-12-13, read-only rerun of the same projects)

| Example | (a) NSI, per record (old tool) | (b) NSI, per building | (c) 2020, per record | (d) 2020, per building (new tool) |
|---|---|---|---|---|
| B1 seawall, 7 ft | 790 | 1,006 | 813.7 | **1,063.1** |
| E4 raise 1 home | 2 | 2 | 2.29 | **2.29** |
| E8 raise 1 home | 4 | 4 | 1.86 | **1.86** |

(c) gives each record its own 2020 share (household residents by the record's housing-unit-equivalent weight), not the building total stored on one carrier record. The order matters, so both splits are given. B1 +273: counting +216 (a→b) or +249 (c→d), population +57 (b→d) or +24 (a→c); counting is 79% to 91% of the change. E4 and E8 are single-record homes: counting changes nothing, population changes everything (2 → 2.29; 4 → 1.86).

Why counting goes up in B1: 134 records belong to the 67 protected buildings, but only 119 have their own damage reduced. The other 15 are all apartment records (RES3B to RES3E) in 15 buildings whose other record (14 coded AGR1, 1 COM1, 1 COM3, 1 COM8) sits at a lower estimated floor. In 11 of them the flats flood only in storms the wall does not stop; in 4 they never flood in the model. Example: building 100207293, a 4-storey RES3E record (floor 9.57 ft NAVD88; 40 NSI residents, 47.8 in 2020) with an AGR1 record at 6.45 ft that floods in the 100- and 500-year storms; the wall cuts that record's damage from $65 to $55 a year. Old rule: 0 residents; new rule: 47.8. Whether residents whose own flats are not protected should count as "protected" is a definition choice left to the user.

Why population goes up in B1: on the same buildings the 2020 block counts give more people than NSI (+57 at building level), mostly in the apartment buildings.
- **Method:** the 2020 block method lowers dense multifamily (4,509 → 3,101: NSI units exceed H1 there) and the group-quarters square (NSI put large institutional pools on some records).
- **Sensitivity:** tax-roll weights change totals by under 4% except in the commercial square (+18%). Floor-area weights move dense multifamily up by 42%, because big units are counted as more units.
- **Limitations in the touched blocks:** none of these scenarios touches a block with unallocated population. Large-discrepancy blocks touched: B1 3, dense multifamily 1, mixed-use 5, GQ 2. Unavailable buildings: 0 everywhere; post-2020 buildings: 1 (mixed-use).

County totals under the alternative weights are unchanged by construction (same block totals).

### Automated tests
- Python `test_block_population.py` (unittest, synthetic data): **20 passed**. Covers shares and conservation, no rounding, mixed use counted once on the carrier, commercial-only = 0, post-2020 = 0 with population going to others, populated block with only post-2020 homes → unallocated, zero-population block, populated block without buildings (no cross-block movement), missing weight → flagged and excluded, GQ matched without double counting, GQ split by size, unmatched GQ → residential fallback (flagged), GQ with nothing eligible → unallocated, secondary tier, post-2020 GQ building excluded, year rules, nearest-parcel match not reliable for exclusion, physical ids, HUE hierarchy and calibration level, P.L. checks raising on inconsistency.
- JS `whatIfResidents.test.js`: **8 passed** (mixed use counted once with its whole population, unavailable kept apart, no NSI fallback on old tiles, no rounding before display, wording for 0 / post-2020 / unavailable, group-quarters display, flag lookup, dry popup).
- Full frontend suite: **223 passed, 0 failed**; ESLint clean; `vite build` OK.
- Pipeline: `build_block_population.py` conservation checks passed; `module_a_depth.py --population-only` asserts that every existing Module A column is unchanged; the export helpers were checked on the real Module A data (wet/dry consistent for every physical building; pack/unpack round trip).
- **Not done:** a browser check of the new card, popup and results panel. The tiles are not regenerated (awaiting approval), so the browser would only show "Population data unavailable" from the old tiles.

## E. Known limitations
- **2020 counts, no growth.** Miami-Dade grew from 2,701,762 (April 1, 2020 estimates base) to 2,802,029 (July 1, 2025), **+3.71%**, by the Census Bureau's Vintage 2025 estimates (`co-est2025-alldata.csv`). Measured from the 2020 Census count of 2,701,767 it is also +3.71%. This growth is not added.
- **Post-2020 buildings get 0**, including buildings that replaced 2020 homes. The residents of demolished buildings stay in their block: they go to the remaining buildings, or stay unallocated if none remain. Block totals cannot say how many lived in the demolished buildings.
- **Construction year** comes from the parcel's primary structure. On multi-building parcels a post-2020 year is not used for exclusion (1,129 buildings are kept and flagged); 17,111 buildings have no year; 3,536 are from 2020 (may postdate April 1).
- **Differential privacy.** Block populations (P1, P5) are noise-infused; only block housing units and group-quarters facility counts are exact. Small blocks can be off by several people. 492 blocks have household population but no occupied units.
- **Modelled, not observed.** Each building's residents are an estimate; homes in a block share one average per unit.
- **Unit counts are imperfect.** NSI units exceed H1 by 4.1% countywide, and 791 blocks have large discrepancies (mostly high-rise blocks), which dilutes or concentrates people per unit. NSI's unit derivation is unpublished and probably uses H1 itself.
- **Vacancy unknown.** Block occupancy does not say which units are vacant; seasonal condos get the same share per unit.
- **Group-quarters placement is approximate.** It relies on land-use and NSI type codes and uses floor area as the size proxy (there is no capacity data). For example, all FIU group-quarters residents go to one building. 6,945 group-quarters residents went to houses by fallback.
- **5,915 residents (0.22%) are unallocated** and never appear in residents protected.
- **Point, not footprint.** A building whose NSI point lies in the neighbouring block takes that block's population (one likely cause of the 102 empty blocks).
- **Residents only.** Not daytime, worker, tourist or hotel population.

## F. Implementation diff (local, uncommitted)

Worktree `.claude/worktrees/block-pop`, branch `block-population-2020` (based on `whatif-grid` `2576e5f`, so it needs `whatif-grid` merged first, or a rebase). 10 files changed (+120 / −19), 6 new files:

| File | Change |
|---|---|
| `scripts/benefit/census_blocks_2020.py` (new) | P.L. 94-171 reader (geoheader + segments, county 086, block level), consistency checks, TIGER block loader with geometry validation |
| `scripts/benefit/build_block_population.py` (new) | steps 1–6, H1 validation, block diagnostics, outputs |
| `scripts/benefit/test_block_population.py` (new) | 20 tests |
| `scripts/benefit/compare_population_scenarios.py` (new) | old vs new residents protected, plus sensitivity |
| `scripts/common/paths.py` | Census inputs, the two new parquet files, `OUT_BLOCK_POP` |
| `scripts/benefit/build_buildings.py` | adds `residents_nsi` (= `residents_night`, unchanged NSI); comment |
| `scripts/benefit/module_a_depth.py` | `add_population()` joins 17 columns by `fd_id` and fails if they are missing; `--population-only` mode checks every other column is unchanged |
| `scripts/benefit/export_what_if.py` | tiles and dry tiles: `residents` (carrier share), `bldg_residents`, `bldg_res_gq`, `res_flag` from the 2020 columns; NSI no longer exported; wet/dry check per building; manifest `population` block |
| `scripts/benefit/what_if_grid.py` | grid residents from `residents_block2020` (carrier, each building once) |
| `src/admin/viz/whatif/whatIfEngine.js` | residents protected = each protected physical building's total, once; `residentsUnavailable` count; no fallback |
| `src/admin/viz/whatif/whatIfExplain.js` | "Estimated residents (2020 Census)" card row; post-2020 note; "Population data unavailable"; group-quarters part; tooltip text; dry popup wording |
| `src/admin/viz/whatif/whatIfMap.js` | "estimated residents protected" with the tooltip and an "N buildings without data" note; dry popup passes building total and flag |
| `src/admin/viz/whatif/whatIfGrid.js` | skips non-finite residents |
| `src/admin/viz/whatif/whatIfResidents.test.js` (new), `whatIfExplain.test.js` | tests and the updated dry-popup wording |
| `data/raw/census2020/` (new) | downloads (git-ignored) and `download_log.json` |

**Schema.** `block_population_buildings.parquet` holds one row per NSI record:
- identifiers and block: `fd_id`, `physical_building_id`, `census_block_geoid_2020`, `block_assign_method`, `block_hits`;
- type and eligibility: `occtype`, `hh_component`, `gq_candidate`, `eligible`;
- population: `residents_nsi`, and per record (carrier) `residents_household_2020`, `residents_gq_2020`, `residents_gq_fallback_2020`, `residents_block2020`; building totals on every record as `bldg_residents_*`; `population_carrier`; `gq_category`, `gq_match`;
- weights: `housing_units` (observed count only), `population_weight`, `hue`, `population_weight_method`;
- construction year: `year_built`, `year_built_flag`, `post2020_excluded`, `parcel_mixed_years`, `parcel_del_val`;
- `population_allocation_flag`. Values: `allocated`, `allocated_incl_gq_fallback`, `zero_not_residential`, `zero_built_after_2020`, `zero_block_no_population`, `zero_block_population_elsewhere`, `unavailable_no_weight`, `unavailable_no_block`. The `unavailable_*` values carry NaN residents (0 buildings today).

`block_population_audit.parquet` has one row per block: P1/H1/P5 controls, `household_pop`, allocated and unallocated by type and by P5 category with the tier used, the conservation error, unit comparisons (observed and estimated vs H1), large-discrepancy flag, people per occupied unit, dominant type, unallocated cause, redevelopment flags and the block group check.

**Generated local data:** `data/processed/benefit/block_population_buildings.parquet`, `block_population_audit.parquet`, `module_a_depth.parquet` (local copy, 17 columns added, every other column identical), and `outputs/block_population/` (summary, calibration, GQ, H1-by-type and scenario files). The shared files in other worktrees were not touched. Tiles were not regenerated or uploaded.

**Rerun:**
```
.venv/bin/python -I "Modelling Data from Web/scripts/benefit/build_block_population.py"        # ~90 s
.venv/bin/python -I "Modelling Data from Web/scripts/benefit/module_a_depth.py" --population-only
.venv/bin/python -I "Modelling Data from Web/scripts/benefit/test_block_population.py"
.venv/bin/python -I "Modelling Data from Web/scripts/benefit/compare_population_scenarios.py"
```
After approval: `export_what_if.py` (tiles), `what_if_grid.py` (grid), refresh the parity fixture, check in the browser, upload, then commit.

**Outstanding issues:**
1. The two unallocated causes above: block-group reassignment, and tax roll units making non-RES records eligible. These need your decision.
2. FIU-type campuses: decide whether EDU2 on college land should be a primary college-housing match, which would spread students over campus buildings.
3. The 791 large-discrepancy blocks: no rescaling is done (as instructed). A later option is to cap NSI units at H1 per block.
4. This branch is based on unmerged `whatif-grid`.
5. The other analyses that read `residents_night` (baseline risk, typical projects, closed system, inland gap, bay scan) still use NSI on purpose. Switching them changes published results and needs a separate decision.


## G. Tiles and grid regenerated locally (2026-12-06, after approval)

Approved by Amey on 2026-12-06 ("Yes, regenerate tiles"). Written only to this worktree's `Modelling Data from Web/outputs/admin_data/what_if/`; the NSI version is kept in `what_if_nsi_baseline/`. Nothing uploaded to the `admin-data` bucket, nothing committed or deployed.

- `export_what_if.py`: 386,929 wet records in tiles, 240,323 dry records; manifest `population.decision` D-236 with the 8 flags. Damage unchanged (largest total relative difference 3.5e-9, as before).
- Residents in tiles: 1,735,024.25 (wet) + 960,827.62 (dry) = 2,695,852, exactly Module A's allocated total; no NaN; every flag count equals Module A's (allocated 535,693; with group-quarters fallback 13,403; not residential 66,263; built after 2020 10,049; block with no population 1,591; block population elsewhere 253). No record is "unavailable" because every Module A record has a 2020 block.
- `what_if_grid.py --size 1000`: grid.json rebuilt (0.46 MB, decision now lists D-236); flooding counts and dollars unchanged.
- The parity fixture covers damage only, so it was not rebuilt; both parity tests pass on the new tiles (damage, reasons, physical buildings, grid squares incl. residents).
- The tool's engine run in Node on the new tiles gives exactly the Python figures: B1 seawall 1,063.13 residents protected in 67 buildings; E4 2.29; E8 1.86; 0 buildings without data.
- JavaScript: 223 tests pass; one test file (`scenario/scenarioModel.test.js`, the ML Scenario screen) fails to load because this worktree has no `outputs/admin_data/scenario` folder; unrelated to D-236. Lint and build clean.
- Browser: checked in the browser on 2026-12-13 (local dev server, signed in as admin): B1 shows 1,063 estimated residents protected with the 2020 tooltip; E4 shows 2; cards show "Estimated residents (2020 Census)" (e.g. 2.5 for a 1941 home) and, for a 2023 home, "0 (Constructed after 2020; not represented in the 2020 Census population baseline.)"; no console errors from the tool. The results panel rounds residents to whole numbers (E4 2.29 shows as 2); building cards show one decimal below 10.
