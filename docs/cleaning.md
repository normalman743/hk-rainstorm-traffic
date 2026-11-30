# Cleaning record

L1 (`data/interim/l1/`) keeps every raw file as written. L2 (`data/interim/l2/`) is where the
data gets cleaned: `src.clean.l2_s1`, `l2_s3` and `l2_ref` for the main sources;
the optional-source implementations added on 2026-11-16 are indexed below.
This file records what has been decided for L2 and what is still open.
Each entry gives the fields, the evidence, and who decided it and when. The findings behind
the entries are in [`raw_data.md`](raw_data.md). Months: 2024-05, 2025-07, 2025-08.

Initial scope (user, 2026-10-01): the main sources (S1–S6, S8) first; the optional sources (S7, S9,
S11–S14) are set aside, and their open questions (O5–O14 and the S9 parts of O2, O4, O18)
wait. On 2026-11-16 the user authorized completing the remaining source-level cleaning
with parallel implementations and independent cross-review. See the dated update below;
the historical open entries remain evidence, not a claim that every semantic question is resolved.

## S1 restart: current L2 (2026-11-17)

The restarted `src.clean.l2_s1` supersedes the historical S1 implementation below.
Three months: 332,877,671 L1 rows -> 322,732,600 L2 rows. Exclusions, counted
without overlap: 9,815,748 offline rows, 72,231 outside-month rows after offline
filtering, 5,564 lane-anomaly rows after the preceding filters, and 251,528
TDS90023 rows dated May 2024 after all preceding filters. Fill directions
only for the four agreed detector IDs (257,524 retained rows); replace
occupancy -1 with 0 (7,175 retained rows). No speed or sd threshold is applied.
Raw dates are retained without midnight correction; dates outside each file's
requested month are excluded. No lane imputation or duplicate-lane averaging.

Output columns: `date`, `period_from`, `period_to`, `detector_id`, `direction`,
`lane_position`, `lane_id`, `speed`, `occupancy`, `volume`, `sd` (11 columns).
`bundle` and `index` remain in L1 for provenance. `valid` is used to filter offline
rows, then omitted from L2 as redundant. Audit information stays in separate
`checks/l2_s1_<YYYYMM>_valid_counts.csv` files. Original field types are retained.
Current profile: `checks/profiles/l2_s1_profile.csv`.

### TDS90023 station-month exclusion and follow-up (2026-11-17)

User decision: exclude **all TDS90023 observations dated 2024-05-01 through
2024-05-31**, not only rows exceeding a numeric threshold. Its retained May
records had occupancy=100 in 99.14% of rows and volume>30 in 52.90%, with
positive-volume speed median 0; nearby same-direction TDS90022/TDS90024 did
not share this sustained pattern. Exact hardware/processing cause is unconfirmed.
The rule is implemented in both `data/cleaning/l2_s1.py` (standalone) and
`src/clean/l2_s1.py`. May output rebuilt: 114,696,690 rows. July/August files
unchanged. Profile refreshed; raw/L1 retained.

July/August TDS90023 were examined, not skipped: speed medians 65/64 km/h,
no volume>30 observations, and matched five-minute flow correlations with
TDS90022 0.898/0.912. Their sd is still always zero, including volume>=2;
this is unresolved reporting semantics, not evidence of genuinely zero variation.
No sd substitution or additional exclusion has been approved.

#### Occupancy follow-up

TDS90023 in May 2024 accounted for 249,377 of the 450,179 rows with
`occupancy = 100` before the station-month exclusion (55.4%). The S1
baseline retains 200,802 such rows (0.062% of all 322,732,600 rows), including
137,426 with both speed and volume zero. A stopped vehicle can occupy the
detection zone throughout a 30-second interval without a vehicle passing.
At TDS90048, median occupancy rose from 41% in May to 91% and 94% in July and
August even within the same speed (20–30 km/h) and volume (10–15 vehicles)
ranges. Two nearby detectors showed no comparable rise in those ranges.
The cause remains unresolved, so the remaining rows are retained. Sampled
lane readings are in `data/interim/checks/occupancy_three_devices_context.csv`.

#### Speed standard deviation follow-up

Further checks of TDS90073/TDSMOSB20006: each retains Fast/Middle/Slow lane
order throughout all observed periods in the three months. Available S2
snapshots from February 2024, October 2025 and April 2026 have unchanged
location, direction, rotation and road description. Eighteen sampled lane
records across three original XML files exactly match L1 and have the same
XML field structure/schema URL. These checks do not expose firmware,
calibration or maintenance changes.

TDS90073 has persistently high sd across all three months (fast-lane high-sd
rate 13.25/14.13/12.83%). TDSMOSB20006 changes between observed periods:
positive-volume fast-lane speed median 83 -> 155/155 km/h and slow-lane
63 -> 126/126; middle/slow sd=0 rates among volume>=2 rise from 4.76/14.30%
to roughly 59/64%. Both 2025 months already show this regime from July 1.
The unobserved June 2024–June 2025 interval prevents dating the change or
attributing it to a configuration change. Neither device is newly excluded;
no rescaling or global sd filter is applied. Diagnostic high sd uses >44.04
with volume>=2, not a confirmed physical error boundary. Detailed working
results/figures are under `.tmp/device_consistency/`.

### S1 strict variant

Both variants apply the same common rules to L1. The baseline replaces the
undefined `occupancy=-1` with zero. The strict variant instead excludes those
original rows, then excludes `speed > 160 km/h` as a sensitivity rule. The
strict audit counts the two exclusions in that order. No filter is applied
solely because `volume=0` or because of a particular `sd` value.

The three L1 months contain 7,687 rows with `occupancy=-1` (0.00231%),
all with `volume=0`. The current baseline audits record 6,603 such rows
after the common filters. The baseline retains 65,229,418 zero-volume rows
(20.21%). The occupancy rule still applies to those rows.

For future analysis, consider using only positive-volume readings when
aggregating speed, since zero-volume speed is usually a placeholder. This
is an analysis option outside the current S1 cleaning rules.

The three strict outputs contain 322,432,961 rows. Compared with the baseline,
6,603 original `occupancy=-1` rows and 293,036 additional `speed > 160` rows
were excluded. The strict data retains 65,222,812 zero-volume rows (20.23%).
The column profile is in `data/interim/checks/profiles/l2_s1_hard_profile.csv`.

## 方向交叉验证与加权一致率（2026-11-18）

目的：比较各方向参考与每台设备的众数方向是否一致，作为优先使用 S2
`Rotation` 的依据；这不是方向正确率，也不是新增删除或覆盖 S1 方向的规则。

范围：S1 三个研究月份的 784 台设备，S2 使用 2025-10 快照，S12 使用
2025-08-29 路网快照。此处是跨来源核查，不代表这些快照在所有观测时刻均生效。
每台设备一行，完整结果见
[方向对比 CSV](../data/interim/checks/s1_s2_s12_direction_comparison.csv)。

五项参考及表达方式：

- S1 `direction`：同设备的非空值均唯一，去首尾空格后作为一项参考；空值不单独投票。
- S2 `Direction`：去首尾空格后的文字方向。
- S2 `Rotation`：保留原始角度；比较时按北 0°、顺时针递增，以最近的 45°
  中心方向映射到八方位，即 `floor(((angle + 22.5) % 360) / 45)`；边界归入顺时针一档。
- S2 `Road_EN`：提取明确写出的 Northbound、Eastbound 等方向；无法唯一提取时不投票。
- S12：使用 S2 经纬度转换到 EPSG:2326 后的位置，在 100 米内按同名道路优先、
  再按距离排序候选；单向路段按最近位置前后各约 15 米的局部切线计算八方位。
  不使用 S1 方向或 Rotation 来决定候选排名；双向路段不强制选定单一方向。

S12 候选即使存在匹配疑点，也按用户要求的五项参考口径暂时参与计数，疑点保留在
`s12_reference_status`；这不等于确认路段匹配正确。本表有 2 台缺少单一 S12
投票方向，9 台没有可唯一提取的道路描述方向。空项不参与该设备众数计算。

计算方法（按设备计分，不按交通记录条数加权）：

1. 对每台设备的可用参考方向计数，出现次数最多的方向为众数；并列时全部保留。
2. 某参考命中唯一众数记 1；命中两个并列众数之一记 0.5；不命中或该参考为空记 0。
3. 对 784 台设备求和得到加权得分，一致率 = 加权得分 / 784。
4. 实际有 760 台唯一众数、24 台两个方向并列；唯一众数不一定超过半数。

| 参考项 | 命中唯一众数 | 命中两个并列众数之一 | 加权得分 | 一致率 |
|---|---:|---:|---:|---:|
| S2 Rotation 转八方位 | 752 | 24 | 764 | 97.45% |
| S2 Direction | 736 | 22 | 747 | 95.28% |
| S1 direction | 629 | 20 | 639 | 81.51% |
| S12 候选路段方向 | 424 | 12 | 430 | 54.85% |
| S2 道路描述方向 | 333 | 18 | 342 | 43.62% |

结论：在本次计分口径下，Rotation 转八方位的一致率最高；保留 Rotation 原始角度，
需要类别时再派生八方位。限制：各参考本身参与众数形成，且 S2 三项来自同一来源，
不能当作独立证据；道路描述可能表示路线总体方向，S12 候选可能落在对向车道、匝道
或其他层级道路。因此 97.45% 仅为内部参考一致率，不能解释为真实方向准确率。

## S2 direction decision (2026-11-17)

User decision during the source-by-source restart:

- For **S2**, use `Rotation` as the primary orientation information in analysis.
  Latest user decision: omit `Direction` from the new L2 main table; retain its
  original values in L1 for reference. This supersedes the earlier proposal to
  keep `Direction` in the main table. Do not overwrite it with inferred values.
- Keep `Latitude`/`Longitude` for location; omit `Easting`/`Northing` from the
  new L2 main table. Keep only `Road_EN` among the three road-name languages,
  normalizing surrounding and repeated internal spaces. Omit `file`/`row` as
  main-table provenance fields; their original values remain available in L1.
- AID09116's two coordinate representations are 1,106.8 m apart. The original
  Hong Kong Grid point is 1.73 m from the named road in S12, while the original
  latitude/longitude point is roughly 739 m away. The S2 script replaces the
  known bad pair (22.38042, 114.19509) when the source grid is (838143, 827908),
  using the EPSG:2326 → EPSG:4326 result (22.39041535, 114.19508230).
  The pair occurs in the October 2025 and April 2026 source versions.
  Both field edits are recorded in the change audit.
- English road inspection across all eight versions: 1,008 raw distinct names,
  890 after trimming; 4,948 rows have surrounding spaces. Three distinct names
  (nine rows) have repeated internal spaces. No blank-after-trimming names,
  checked placeholder strings, control whitespace, non-ASCII characters, HTML
  markup or case-only name variants were found. Shared names across detector
  IDs are not sufficient grounds to merge or delete detectors.
- Standardize `District` names using the previously discussed detector/version
  evidence and common canonical district values. Defer reconciling the 862 raw
  S2 identifiers with S1's 784 identifiers; historical and future versions may
  account for differences. No identifier filtering or matching rule is added.
- If an eight-direction category is needed later, derive it explicitly from
  `Rotation` and identify it as derived. No derived column is added at this stage.
- Evidence: a reproducible random sample of 19 version records matched a conventional
  nearest-eight-compass-direction rule in 17 cases. Across all 5,058 S2 version
  records, 4,757 matched and 301 differed (94.05% agreement after trimming).
  The same angle can have different reported directions: 70 degrees appears as
  North East (125 rows) and East (44); 280 degrees as West (112) and North West (23).
  Counts include repeated detector records across versions.
- This is a choice of analysis input, not proof that `Rotation` is more accurate
  or that the disagreements are errors. It does not change S1 `direction` or the
  historical S1 direction choice recorded in D1 below.
- Implementation: standalone `data/cleaning/l2_s2.py`, with no `src` imports.
  Run `python data/cleaning/l2_s2.py` to write one six-column Parquet per L1
  version and separate `checks/l2_s2_counts.csv` / `checks/l2_s2_changed.csv` audits.
  Only nonstandard district values are resolved from the same detector's
  canonical values across versions; existing canonical districts are retained.
  Removing slashes is solely an internal district-evidence lookup, not an
  output identifier change. Unresolved or tied district evidence raises.
- Status: verified against all 5,058 L1 rows using temporary output:
  27 district changes, 4,948 road-name changes and two AID09116 coordinate
  pairs corrected. IDs, Rotation, source types and per-version row counts retained.

## S13 message-level L2 restart

`data/cleaning/l2_s13.py` produces `data/interim/l2/s13/messages_clean.parquet`.
The event cohort is the 2,243 identifiers found in the original three English
research-month archives. Evidence for those identifiers includes all available
2024–2025 English snapshots and the supplemental TC/SC snapshots.
Only English attributes are projected into the main table. Announcement dates
are parsed as local HKT timestamps. HTML entities and whitespace are normalized.

The accepted model review changes 1,698 distinct UPDATED messages to CLOSED.
Identical English output rows are merged after that change. This converts
17,732 source observations into 5,556 rows with 11 fields. Different contents
or statuses are retained even when identifiers repeat. The output contains
no null values or exact duplicate rows. One message has empty English content
(IN-25-04302, ID 118838); it remains traceable for subsequent event screening.

`checks/l2_s13_clean_audit.csv` links each source observation to its 1-based
output row, original and output status, language, archive position, and model
reason/evidence. The output retains all cohort identifiers. Status completeness
is 1,972 events with NEW/CLOSED, 144 NEW-only, 121 CLOSED-only and 6 UPDATED-only.
Event interval extraction, road matching and suitability labels belong to
subsequent integration, and have not filtered this message-level table.
Existing older monthly S13 L2 files are separate legacy outputs.

## S3 cleaning draft

The standalone script `data/cleaning/l2_s3.py` joins the S3 L1 tables on
`bundle` and `index` and dates the rainfall periods from `pubDate` converted
to HKT. All 2,231 `title` and `guid` timestamps match `pubDate`; the original
bulletin text remains in L1. The main output keeps `period_start`,
`period_end`, `district`, `low`, and `high`, with rule flags in a separate
audit. For 218 single-value entries the script sets `high = low` to represent
the number printed in the bulletin.

The draft retains historical D8–D10 behavior and reproduces all 40,176
period/district rows in the previous output. A proposed strict mode would
leave the three hours with no bulletin absent, while the relaxed mode would
keep the existing interpolation. This mode switch has not been implemented.
The standalone script has been verified using temporary output only.

## Optional sources: executed update (2026-11-16)

The existing three study months of S7/S9/S11/S13, both S10 versions, the four S12
versions present in L1, and all six S14 versions now have source-level L2 products.
Raw files, L1, the main-source L2 products, and the existing L3 were not changed.
This is not a claim that spatial/temporal integration or model feature selection is complete.

- S7: 518,408,528 input = 518,377,679 retained + 30,841 forecasts above the user-selected
  158 mm half-hour limit + 8 known damaged rows quarantined (2026-11-16 rebuild).
  Exactly 158.00 mm is retained; excluded original values/provenance are in the anomaly audit,
  not capped or replaced with zero. The equivalent `21.60` coordinate is retained.
  The 58 files not parsed into L1 remain separately documented.
  Rules: [cleaning_s7.md](cleaning_s7.md). Independent review: [review_l2_s7.md](review_l2_s7.md).
- S9: 5,524,329 input = 5,523,700 retained + 615 identical redundant copies + 14 conflicting
  rows quarantined. A remaining lane from an affected block is explicitly marked partial;
  observed lane count is not physical road configuration. S10 keeps both versions (13/20 rows)
  and flags the old version's direction conflicts without overriding them.
- S11: 253,672,121 input = 247,747,594 online rows + 5,924,527 offline rows in audit quarantine.
  Online integer speeds and 121.0 values are retained with suspect flags, not declared erroneous.
  S9/S10/S11 rules: [cleaning_optional_traffic.md](cleaning_optional_traffic.md).
  Independent review: [review_l2_optional_traffic.md](review_l2_optional_traffic.md).
- S12: all 717,151 features/records are retained, with 566,458 geometry values byte-identical.
  Core rows plus 5,901,248 non-NULL attribute facts preserve 4,126,960 source NULL cells as
  auditable absent attributes. This representation does not resolve whether a source NULL
  is unknown or inapplicable. S14 retains all 18,687 records across six versions.
  Rules: [cleaning_network.md](cleaning_network.md). Review: [review_l2_network.md](review_l2_network.md).
- S13: 5,908 message versions = 5,906 retained + 2 test versions quarantined;
  all 9,329 archive captures are retained separately. Announcement/fetch time conflicts and
  status reversions are flagged; no unobserved incident or closure interval is invented.
  Rules: [cleaning_s13.md](cleaning_s13.md). Review: [review_l2_s13.md](review_l2_s13.md).

Reproduce with `.venv/bin/python -m src.clean.l2_s7`, `src.clean.l2_optional_traffic`,
`src.clean.l2_network`, and `src.clean.l2_s13` (each module is a separate command).
Exact per-rule/month counts and excluded records are in `data/interim/checks/l2_*`.
Project tests: `.venv/bin/python -m pytest tests -q` — 68 passed; two warnings are
intentional duplicate-ZIP-name fixtures. An unscoped pytest run also discovers the
separate ignored `hkgovdata/` checkout and hits duplicate test-module names, so the
verification command explicitly targets this project's `tests/` directory.
Cross-review found missing zero counts in early S9 and July S11 audit CSVs. These were
independently recomputed from the retained/quarantine/duplicate products; existing
nonempty counts matched, and the empty actual-zero cells were corrected. The output
traffic data did not need rebuilding. Current aggregation code emits explicit zeros.
Each heavy process uses an independent DuckDB temporary directory after a parallel-run
collision was detected and resolved; no dependency versions were changed to mask it.

The earlier no-NA convention is not permission to invent values. Empty optional S13 text
means not provided, and S12 sparse attributes retain missingness explicitly. Quarantine
preserves ambiguous or unusable source records rather than physically deleting them.
Existing main-source decisions were not silently approved by the optional-source work.
D22 was subsequently verified in the separate review below; D13/D21 and L3 options require their own assessment.


## Main-source re-audit (2026-11-16)

- D22: verified against the official HKO S-marker definition and all 1,262 L2 rows;
  451 conversions are correct. No data rewrite needed. Evidence count corrected from
  three mixed S/X records to two. See [review_d21_d22.md](review_d21_d22.md).
- D21: the existing implementation exactly applies its rule to 7,687 rows, but
  the rule's physical assumption is not validated. There are 1,933,608 online source
  counterexamples to volume 0 implying occupancy 0. Of 3,009 affected detector-period
  blocks, 3,008 have no genuinely observed occupancy after separating D13 estimates.
  Do not describe the replacement zero as an observed value. Main L2/L3 remain unchanged.
- D13: [review_d13.md](review_d13.md) independently reproduces all 2,022 generated rows,
  then uses five-fold date-grouped masking on 162,503 complete blocks. The speed-ratio
  training includes 92,966 blocks with zero Slow Lane volume (unobserved placeholder speed).
  On a common support set with observed vehicles, lane-speed MAE is about 19–22 km/h;
  all 2,022 current sd estimates are zero. Reproducibility is not evidence of accuracy,
  and D13 remains unapproved for high-confidence lane reconstruction.
  Original date labels span 21 days, but D6-corrected measurement dates span 20.
  Detailed results are in `checks/audit_d13_*`; main L2/L3 remain unchanged.
- A conservative alternative is staged for review only: move D13 synthetic rows to a
  separate imputation audit and D21 invalid-occupancy rows to quarantine, retaining all
  raw/L1 records and the unaffected observed lanes. `checks/l2_s1_proposed_changes.csv`
  gives per-month counts; `l2_s1_proposed_review_rows.parquet` contains all 9,709 proposed
  rows. This proposal changes the existing imputation strategy and has NOT been applied.
  Partial blocks, true lane configuration and downstream L3 treatment must be tracked
  if the proposal is adopted; no whole-road deletion is proposed.

The existing `Open` section is historical evidence. Several optional-source questions
now have a conservative disposition: preserve conflicting versions, quarantine known
bad rows, or retain a suspect flag. These do not require inventing the physical truth.
O14 version-to-observation selection, road matching and model-time information
availability are integration/analysis questions, rather than missing L2 parser work.
The 58 S7 files outside L1 remain an explicit input-coverage limit, not a claim of
complete raw-file recovery.

After adding the D13 formula/metric audit tests, `.venv/bin/python -m pytest tests -q`
passes 70 tests. Passing code tests does not approve the D13/D21 statistical or physical assumptions.

Principles:
- Nothing is removed from L1.
- When two sources disagree, both values are kept.
- L2 leaves no NA behind: each problem is either estimated or dropped, with the method chosen
  by the kind of problem (user, after talking with the course teacher, 2026-10-01):
  - a few values missing, with trustworthy data around them: estimate (interpolation, or a
    ratio to the other lanes of the same block);
  - the same value given twice: the mean;
  - bad or mostly missing data, few of it in a large source: drop.
  Estimated and averaged values are flagged. Before dropping, check that the rows do not
  cluster in rain periods. S1 periods the archive did not fetch are absent rows, not NA, and
  are not filled.
- A rule that changes or drops values gets its counts (values and rows touched) here once L2 runs.

## Decided

| # | Sources | Decision | Evidence | Decided |
|---|---------|----------|----------|---------|
| D1 | S1, S2 | Keep both directions. S1 and S2 are joined on `detector_id` = `AID_ID_Number`. Every field is named `<source>_<field>`, with the field name as written: `s1_direction`, `s2_Direction`, `s2_Rotation`, … The join is a view, not a new file. **The analysis uses `s1_direction`** (user, 2026-10-01); `s2_Direction` and `s2_Rotation` stay in the view for reference only | S1 `direction` ≠ S2 `Direction` for 139 / 142 / 142 detectors. S1 is consistent: one direction per detector in each month, and the same in all three months. S2 changed for 22 detectors across its versions, none after 2024-02 | user, 2026-09-30; S1 chosen 2026-10-01 |
| D2 | S2 | Join S2 version 2025-10 for all three months | 2024-02 → 2025-10 only adds 4 detectors (AID09115, AID09116, AID90008, AID90009) and changes no field of any other detector, so the version date makes no difference | user, 2026-09-30 |
| D3 | S1, S2 | Trim leading and trailing spaces; L1 keeps them | S1 `North ` / `South ` (6 detectors); S2 `Road_EN` and `South ` (2021-11 .. 2022-03) | user, 2026-09-30 |
| D4 (was O1) | S1 | Rename in L2: in a detector block where `Middle Lane` occurs more than once, the `Middle Lane`s are numbered in file order, `Middle Lane 1` first (next to Fast). A block that repeats any other lane name, or mixes a repeated `Middle Lane` with numbered ones, raises (the one known case is dropped first, D5). Widest roads for reference: 6 lanes one way (AID04212 Island Eastern Corridor, AID07114 Kwun Tong Road: Fast, Middle Lane 1–4, Slow). L1 keeps `Middle Lane` and gains `lane_position` (the lane's place in the file) so the two can be told apart | Only TDS90026 writes two `Middle Lane`, in 2025-07/08 (3 lanes in 2024-05). Every other detector with more than one middle lane writes them as `Fast Lane, Middle Lane 1, Middle Lane 2, …, Slow Lane` in the file (every 200th file, all three months, no other order), so `Middle Lane 1` is next to Fast. TDS90026's order is always Fast, Middle, Middle, Slow (every 50th file: 926 + 1,037 blocks); the two middle lanes cannot be told apart by their values (median speed 67 / 68). TDS90026 also has a few 3-lane blocks in 2025 (`Fast, Middle, Slow`; 36 in the sample, speed ≈ 70 and volume ≈ 0); they are dropped (D12) | user, 2026-09-30 |
| D5 (was O2, S1 part) | S1 | AID02215, 2024-05-30 08:25:00: the two `Fast Lane` rows become one, and the two `Slow Lane` rows one, each field the mean of the two (speed, volume, occupancy, sd); flagged as averaged. `valid` is `Y` in all four | The only S1 block with a lane listed twice. Fast: speed 97 / 92, volume 5 / 4, occupancy 2 / 2; Slow: speed 105 / 86, volume 1 / 7, occupancy 0 / 4; sd 0. Not the block written twice (the order is Fast, Fast, Slow, Slow); the detector has 2 lanes in every other period, and 08:24:30 / 08:25:30 read Fast 79 / 90, Slow 81 / 83. Not a neighbouring period merged in: 08:24:30 and 08:25:30 are both present in their own files with other values, and no detector is missing at 08:25:00 that is present at 08:24:30 and 08:25:30 (646 detectors in all three). Periods the archive did not fetch (e.g. 08:23:00, 08:23:30) cannot be compared. 1 of 122,617,560 detector blocks | user, 2026-10-01 (first: drop; changed to mean the same day) |
| D6 | S1 | Re-date the 00:00:00 and 00:00:30 periods: their `date` is the previous day's, so L2 adds one day. No row is dropped | All 83 files holding 00:00 in the three months carry the day before (fetched 00:06–00:10) | user, 2026-10-01 |
| D7 | S1 | The 3 truncated files stay out (they do not parse); nothing to do in L2 | Fetched 2025-07-17 14:18, 2025-07-29 10:28, 2025-08-11 02:00; each is cut at 384 / 192 KiB and is a byte-for-byte prefix of a complete file fetched 1–3 min away, so no reading is lost | user, 2026-10-01 |
| D8 | S3 | The 3 rain periods with no bulletin are interpolated: per district, `low` and `high` each the mean of the hour before and the hour after; flagged as interpolated. Applied after D9 (a district not listed = 0 mm) | Periods 2025-07-18 16:45–17:45 (before: 1 district, 1 mm; after: no rain), 2025-08-18 21:45–22:45 (before: 18 districts, up to 33 mm; after: 16, up to 3 mm), 2025-08-23 10:45–11:45 (no rain before or after). No rainstorm signal (S4) in force in any of them. 3 of 2,232 hours. Interpolated rather than dropped so that the hourly rain series has no gaps for the analysis; S1 has many missing periods and is not interpolated | user, 2026-10-01 |
| D9 | S3 | A district not listed in a bulletin has 0 mm (`low` = `high` = 0) for that period, flagged as not listed. This includes the bulletins with no rainfall sentence (all 18 districts) | Of 2,231 bulletins, 1,419 have no rainfall sentence; of the 812 with one, 117 list 1 district and 129 all 18. No listed district is ever 0 mm: single values are ≥ 1 and ranges have `high` ≥ 1, so HKO lists a district only when at least one of its stations rounds to ≥ 1 mm. Against S8 (HKO HQ, in Yau Tsim Mong), 93 days: Yau Tsim Mong never listed all day → S8 0 or Trace on 38 days, 0.1–0.9 mm on 4, ≥ 1 mm on 2; listed at least once → 0.1–0.9 on 5, ≥ 1 on 44. The two exceptions: 2025-07-09 (15.2 mm) fell 22:45–00:45, in bulletins dated the next day (Yau Tsim Mong 5–8 and 20–25 mm); 2024-05-02 (1.1 mm) was spread over hours each below 1 mm. Cost: rain below about 0.5 mm an hour counts as 0 | user, 2026-10-01 |
| D10 | S3 | The rain table keeps one row per (rain period, district). Where two files give the same period, their values must be equal and one is kept; unequal values raise | Two cases, both equal in all 18 districts: the 22:02 bulletin of 2025-08-18 (period 20:45–21:45) is in two files that differ only in the weather icon (`pic63.png` → `pic64.png`); the 17:00 bulletin of 2025-07-18 repeats the 16:02 bulletin's period 14:45–15:45 (the 17:11 bulletin then gives 15:45–16:45) | user, 2026-10-01 |
| D11 | S2, S3 | A detector's rain district is its S2 `District`, through a fixed name map to the S3 names: `Eastern` → `Eastern District`, `Southern` → `Southern District`, `Islands` → `Islands District`, `North` → `North District`, `Central & Western` and `Central and Western` → `Central & Western District`; the other 13 names are the same. A name not in the map raises. The district is not re-derived from coordinates. `low` and `high` are both kept; which one the analysis uses is an analysis choice | Every S1 detector of the three months is in S2 2025-10. S2 covers all 18 S3 districts (9 to 131 detectors each). `Central and Western` is written for one detector only (TDSIEC10001, Harcourt Road near Tim Mei Avenue - Eastbound); `Central & Western` for 13. No district boundary data is on disk | user, 2026-10-01 |
| D12 (was O18, part) | S1 | TDS90026: drop the 3-lane blocks of 2025 (1,846 blocks: 1,143 in 2025-07, 703 in 2025-08). Its 4-lane blocks are kept (D4). Its 3-lane blocks of 2024-05 are normal and kept | Tuen Mun Road near Sham Tseng - Westbound (2). In the 2025 3-lane blocks, Middle Lane volume is 0 in 97–98 % of rows (mean 0.06 / 0.11) and median speed is 70 in every lane of 2025-07, while `valid` is `Y` in 99.7–99.9 %. Its 4-lane blocks in the same months read Middle mean volume 5.8, median speeds 77 / 67 / 42; its 3-lane blocks of 2024-05 read median speeds 76 / 69 / 62, mean volumes 8.0 / 7.1 / 3.7. Neighbours TDS90025 and TDS90027 are on the same road | user, 2026-10-01 |
| D13 (was O18, part) | S1 | TDS90036: in the 2,022 blocks without `Slow Lane`, the Slow Lane is estimated from the other three lanes of the same block and the detector's own ratios by hour of day, taken from its complete blocks of the same month: volume and occupancy = the other lanes' total × (Slow total / other total); speed = the other lanes' mean speed × the median of (Slow speed / other lanes' mean speed). Flagged as estimated. `sd` = the other lanes' mean sd × the median of (Slow sd / other lanes' mean sd); `valid` = true only if all three other lanes are valid; a block whose other lanes have volume 0 gets Slow volume 0 (the ratio is by hour over the month, so it exists; an hour without one raises) (Claude, 2026-10-01, pending review) | Tuen Mun Road near Tuen Mun Road Bus-Bus Interchange - Westbound (1); lanes Fast, Middle Lane 1, Middle Lane 2, Slow. 2,022 blocks without Slow (170 in 2024-05, 1,852 in 2025-07, on 21 days, spread over the hours of the day), 162,503 complete. In the complete blocks (all three months together) Slow carries 1.2–5.9 % of the volume by hour (about 3 % by day); its speed is 0.59–0.85 of the other lanes' mean by hour (median), with a wide spread (10th–90th percentile 0.42–0.97). Estimated rather than dropped because the other three lanes are real readings and Slow carries little of the volume | user, 2026-10-01 |
| D14 (was O18, part) | S1 | Drop the 40 blocks (38 detectors) in which lanes are missing for a single block | 36 of the 38 detectors on 2024-05-01/02, AID07104 on 05-11, AID04218 on 05-17; AID02120 and AID07203 twice. Many keep 1 lane of 3–4 (e.g. AID02120: Fast only of 4), and in most the detector is also absent at ±30 s (both neighbours present only for AID02215, D5), so there is nothing to interpolate from | user, 2026-10-01 |
| D15 (was O18, part) | S1 | The 24 detectors whose lanes change once (between 2024-05 and 2025-07) are kept as they are | More lanes (e.g. TDS91016 3 → 4, TDS90070 4 → 5), fewer (TDSTCKR10001 Middle+Slow → Slow) or other names for the same count (AID02116 `Fast, Middle` → `Fast, Slow`); read as a change on the road or in the equipment, not an error | user, 2026-10-01 |
| D16 (was O3) | S1 | AID09115, AID09116, AID90008, AID90009: before 2025-07-25 10:36:00, `direction` is taken from their own later S1 readings (`East`, `East`, `West`, `West`); flagged as filled | 268,072 readings without `direction`. Each S1 detector has one direction in every month and the same in all three months (D1); S2 2025-10 gives the same four | user, 2026-10-01 |
| D17 (was O4, S5 part) | S5 | Trim leading and trailing spaces from the fields after they are split, before typing | 10 values in 6 lines (1695, 1696, 1698, 1700, 1702, 1775): `915 `, `3 `, … | user, 2026-10-01 |
| D18 (was O15) | S5 | `MSN` rows are left out of the signal table; count recorded | 1,250 rows with `cyclone` and `signal` `0` and a compass direction; not tropical cyclone signals; HKO's own warning database leaves them out [ext] | user, 2026-10-01 |
| D19 (was O16) | S8 | `Trace` = 0 mm, flagged as trace (as D9: under 1 mm an hour is 0 in S3). The 1900-02-29 row (`***`) is left out | `Trace` on 6,926 days (238 in 2022–2025); 1900-02-29 does not exist and is outside the study period | user, 2026-10-01 |
| D20 (was O17) | S4 | End time `24:00` = 00:00 of the next day; any other `24:xx` raises | Line 56: 2000-04-02 22:15 → 24:00, 105 min; line 596: 2019-05-20 22:05 → 24:00, 115 min; both equal end − start with that reading [ext, checked]. Both outside the study period | user, 2026-10-01 |
| D21 | S1 | `occupancy = -1` becomes 0, flagged; `-1` with a volume other than 0, or any other negative occupancy, raises | 7,687 rows in L1 (three months), every one with `volume = 0`, but volume 0 does not imply occupancy 0; the 2026-11-16 audit found no official -1 definition and source counterexamples. The zero remains a flagged historical estimate, not verified physical truth; see [review_d21_d22.md](review_d21_d22.md) | Claude, 2026-10-01, pending review |
| D22 | S5 | A time flagged `S` is Summer Time (HKT + 1 h); subtract 1 h per flagged endpoint to obtain HKT | Official HKO database remark `remarks3` explicitly defines S. Independent audit: 449 S/S + 2 S/X + 811 X/X signals; 451 touched, all 1,262 timestamps and durations match L2, 0 affected in the study months. Earlier evidence incorrectly said 3 mixed rows; the actual rows are line 86 BETTY and line 605 CARMEN. See [review_d21_d22.md](review_d21_d22.md) | Implemented 2026-10-01; independently verified against official definition and all rows, 2026-11-16 |

## Applied (L2, 2026-10-01)

Counts from `data/interim/checks/l2_s1_counts.csv`, `l2_s3_counts.csv`, `l2_ref_counts.csv`;
the dropped S1 blocks are listed in `l2_s1_dropped.csv`.

| Rule | What | 2024-05 | 2025-07 | 2025-08 |
|------|------|--------:|--------:|--------:|
| – | S1 L1 rows in | 123,072,815 | 99,901,116 | 109,903,740 |
| D3 | S1 rows whose `direction` lost a space | 1,048,442 | 857,783 | 948,206 |
| D4 | S1 blocks with `Middle Lane` numbered | 0 | 46,384 | 51,709 |
| D5 | S1 rows averaged (4 in → 2 out) | 4 → 2 | 0 | 0 |
| D6 | S1 rows re-dated | 98,142 | 109,729 | 121,594 |
| D12 | S1 blocks (rows) dropped | 0 | 1,143 (3,429) | 703 (2,109) |
| D13 | S1 blocks with Slow Lane estimated (1 row each) | 170 | 1,852 | 0 |
| D14 | S1 blocks (rows) dropped | 40 (48) | 0 | 0 |
| D16 | S1 rows with `direction` filled | 0 | 268,072 | 0 |
| D21 | S1 rows with occupancy −1 set to 0 | 3,085 | 2,322 | 2,280 |
| – | S1 L2 rows out | 123,072,935 | 99,899,539 | 109,901,631 |

S1 rows out = in − D5 (2) − D12 − D14 + D13. S3 (all months on disk): 2,231 bulletins; 1,419
without a rainfall sentence (period by the lag rule; the one bulletin with a sentence that
differs from the rule is the 2025-07-18 17:00 repeat, D10); D10 2 periods; D9 33,340 rows; D8
3 periods; 40,176 rows out (2,232 periods × 18 districts). S2: 790 detectors, 128 renamed by
D11. S4: 974 signals, D20 2. S5: 1,262 signals, D18 1,250 rows out, D17 10 values, `2400` 2,
D22 451 signals. S6: 170 holiday dates (2018–2027). S8: 49,491 days, D19 6,926 Trace, 1 row out.

**Drop check against rain** (principle above). D12 blocks in a rainstorm warning: 10 of 1,143
(0.9 %) in 2025-07, when warnings cover 4.3 % of the month; 66 of 703 (9.4 %) in 2025-08
(8.9 %). In an hour with rain in the detector's district (S3 `high` > 0): 19.9 % (the district,
Tuen Mun, has rain in 18.4 % of the hours) and 14.5 % (20.9 %). Not clustered in rain. D14:
5 of 40 blocks in a warning (the month: 3.8 %), 12 of 40 in rain (14.2 % of district-hours);
36 of the 40 are on 2024-05-01/02; 48 rows in all, so the drop cannot move a result.

## L3 analysis table (Claude, 2026-10-01, pending review)

`src/l3.py` builds one row per detector and 15-min slot from the L2 tables
(`data/interim/l3/default.parquet`, 6,430,886 rows, 75 s); the options are PROPOSAL.md P1–P10
and the RQ3 ablation rebuilds the table with one option changed. Defaults and why:

| Step | Default | Why / evidence | Rows (default) |
|------|---------|----------------|---------------:|
| P1 | Lane readings with `valid = N` left out | The flag is the only sign of an offline detector (N rows look normal) | with P2: 12,163,933 of 332,874,105 readings |
| P2 | A reading with volume > 0 and speed 0 or > 130 km/h left out. Per-lane robust z is **not** the default | Speed 0 with volume > 0 has mean volume 16.6 per 30 s and occupancy 53 % (2024-05): vehicles counted cannot pass at 0 km/h (H1). A per-lane z-score would remove the rainstorm slow-downs the project studies, so it is an RQ3 alternative only | (in P1) |
| P3 | A lane slot whose readings are all identical (with volume or occupancy > 0) for ≥ 2 slots in a row left out | e.g. occupancy 100 with speed = volume = 0 for hours | 1,122 lane slots |
| P4 | Speed = Σ(speed × volume) / Σ volume over the lane readings; flow = vehicles per hour, all lanes; occupancy = mean | With volume 0 the speed is the speed limit (70 / 80 / 100 / 50 / 110 in 99.9 %), not a measurement, so it gets weight 0. A slot with no vehicle in any lane has no speed and is left out | 34,691 slots left out |
| P5 | 15 min | Rain is hourly (HH:45); 15-min slots fit the hour exactly | – |
| P6 | 1–2 missing slots between two present ones: linear interpolation, flagged; not used for the baseline | S1 has up to 47 % of the 30-s periods unfetched, but at most 35 min in a row | 25,787 slots added |
| P7 | Rain of the detector's district (D11), midpoint of `low`–`high` | – | 7,273 slots after 22:45 on a month's last day left out: that bulletin is in the next month's files |
| P8 | The hour (HH:45–HH:45) the slot starts in; `rain_lag1` the hour before | – | – |
| P9 | Warning level: the highest signal in force at any time in the slot; minutes since the episode (signals that follow on without a break) began | – | – |
| P10 | Speed ratio = speed / median speed of the detector's dry slots of the same season (2024-05; 2025-07 + 08), day type (weekday; Saturday; Sunday or S6 holiday) and slot of day; at least 3 dry slots. Dry = no rain in the district this hour and the hour before, no rainstorm warning, TC signal < 8 | By month, 2025-07 Saturdays lost 91 % of their baseline (4 Saturdays, 2 with a TC signal; slots with signal 1 or 3 were not dry at first); seasons pool July and August, both school summer holidays | 109,646 slots left out |
| P11 | TC signal ≥ 8 slots are left out by the analysis; holidays are a day type | Signal 8–10: median flow ratio 0.49 / 0.31 / 0.16 | – |

Also left out: 1,469 slots outside the three months (the first files of a month hold the
last minutes of the day before). Counts: `data/interim/checks/l3_default_counts.csv`.

## Open

"Proposal" marks a suggestion that has not been decided. "[ext]" marks evidence from the external review of O1–O17 (GPT, 2026-09-30); "[ext, checked]" means Claude re-ran it on L1 the same day with the same result (script kept outside the repo).

**S1 / S9 detector readings**

| # | Question | Evidence |
|---|----------|----------|
| O2 | A lane listed twice inside one detector block. S1 part decided (D5); the S9 part waits with the optional sources | S1: only AID02215, 2024-05-30 08:25:00 (20240501.zip:31022, `20240530-0832-rawSpeedVol-all.xml`). Order in the file: Fast 97 / Fast 92 / Slow 105 / Slow 86 (speed; all `valid = Y`), so not the block written twice (that would be Fast, Slow, Fast, Slow). The detector has 2 lanes in every other period of the ten files around it; 08:24:30 (Fast 79, Slow 81) does not match the extra readings. Looks like a system fault: the period reported twice. S9: 622 keys in 49 files (615 identical, 7 differ, all 7 in 2024-05); lane order not yet looked at. Each period is in one file only, so there is no other copy to compare with. Proposal: keep both, told apart by `lane_position`, flagged; identical S9 duplicates kept once (count recorded). Next check: every detector's lane lists per month (all changes of lanes, not only repeats) |
| O18 | A detector's lanes change over time. What does a lane mean across months? S1 part decided (D12–D15); the S9 part waits with the optional sources | Blocks in time order, consecutive blocks with the same lane list = one run (`checks/lanes_runs.csv`, `lanes_classes.csv`, 2026-09-30). **S1, 784 detectors:** 719 always the same. 24 change once, all between 2024-05 and 2025-07 (the date is not in the data): more lanes (e.g. TDS91016 3 → 4, TDS90070 4 → 5), fewer (TDSTCKR10001 Middle+Slow → Slow) or other names for the same count (AID02116 `Fast, Middle` → `Fast, Slow`; TDS91005 `Fast, ML1, ML2` → `Fast, Middle, Slow`). 38 have one block (30 s) with lanes missing, 36 of them on 2024-05-01/02 (the other two: AID07104 05-11, AID04218 05-17) (4 at 2024-05-02 07:44:00, just before a gap to 09:10); AID02215 is the one block with lanes added (O2). TDS90026 flips between 4 and 3 lanes through 2025 (1,846 runs; the 3-lane blocks read speed ≈ 70, volume ≈ 0). TDS90036 loses its Slow Lane for about 20–30 min at a time (143 runs). **S9, 20 detectors:** the lane order in the file is not fixed (e.g. `Slow, Fast` in 12 % of blocks), so `lane_position` is not a place on the road in S9 and D4 is S1 only. 4 detectors (AID20022, AID20023, AID20032, AID20059) have two lane sets, about 58k blocks each, likely 2024-05 vs 2025 (not checked). Blocks with a name twice: a few hundred, see O2 |
| O4 | Trim spaces (D3) in S9 and the other text sources too? S5 part decided (D17); S9 and S13 wait with the optional sources | S5: 10 values in 6 lines have a trailing space: lines 1695, 1696, 1698, 1700, 1702 and 1775 (`915 `, `3 `, …) [ext, checked]. S13 `CONTENT_EN` has leading / trailing white space in 5,907 of 5,908 rows [ext, checked]; S3 `description` also [ext]. Proposal: trim identifiers, codes, dates, times and numbers before typing and joining, after the fields are split; free text (S13 content, S3 description) stays as written |

**S13 traffic news**

| # | Question | Evidence |
|---|----------|----------|
| O5 | Bare `&` (5 files in 2024-05) is escaped before parsing; the value stays as written. OK? | Files listed in `checks/s13_bare_ampersands.csv`; all five in `Kowloonbay International Trade & Exhibition Centre` [ext]. Proposal: accept; any other XML error still raises |
| O6 | Every file holds one message, so the archive cannot give "all incidents in force at time t". Enough for the project? | Longest gap between fetches within a day 536 / 460 / 514 min; latitude / longitude always empty [ext]. 194 (ID, INCIDENT_NUMBER) keys are fetched as NEW / UPDATED after their first CLOSED [ext, checked]. ID 119648: U 08:43, C 08:48, U 08:49, C 08:50, U 08:51, C 08:52 (2025-08-02) — two versions served in turn, so not a road closed again; the first CLOSED is not a safe end time. Proposal: S13 explains events it saw; "no message" means "not seen", not "no incident"; keep every fetch in order |
| O7 | IDs 118305 / 118306 reused on 2025-07-12/13 ("DR Testing"): key by (ID, INCIDENT_NUMBER)? Drop the test message? ID 96671 was fetched before its ANNOUNCEMENT_DATE: leave it? | 5,908 rows, 4,761 (ID, INCIDENT_NUMBER) keys, 4,759 IDs [ext, checked]. `DR Testing` in two rows: ID 118306 IN-25-04137 NEW, and ID 116872 IN-25-03541 CLOSED (text added to an older message) [ext, checked]. ID 96671: announced 2024-05-11 23:19, first fetched 12:14 (12:17 is the copy kept in L1); ID 120705: announced 22:00, first fetched 21:56 [ext, checked]. Proposal: keep (bundle, index) as the identity of a message version; leave out the two test rows from incident analysis; keep both times and flag, change neither |

**S11 segment speeds**

| # | Question | Evidence |
|---|----------|----------|
| O8 | `valid = N`: treat the speed as missing? | The speed is then always 50 / 70 / 80 / 100 / 110, one value per segment. 16 / 11 / 12 segments have such integer speeds with `valid = Y`. N rows 4,239,192 / 914,518 / 770,817; segments with N 947 / 723 / 788, of which 297 / 144 / 193 have a same-month S12 `SPEED_LIMIT` (joined on `ROAD_ROUTE_ID`), and the N speed is one of their limits for 296 / 144 / 192 [ext, checked]. The data specification defines N as offline [ext]. Proposal: speed for analysis = missing when N (no filling with the limit); integer speeds with Y kept, flagged |
| O9 | 121.0: a cap? | 2,843 times (798 / 1,115 / 930), all `valid = Y`, the maximum in every month; far more than each of 120.1 .. 120.9 (94–220) [ext]. Proposal: keep, flag as a likely cap |

**S7 rainfall nowcast**

| # | Question | Evidence |
|---|----------|----------|
| O10 | 58 malformed files are not in L1: salvage the rows before the fault, or keep them out? | 44 have only leftover text after the last row, but 20250715-1030 shows that such a file can differ from another file with the same `updated` (515 values, ≤ 0.05 mm). Listed in `checks/s7_files.csv`. The external review found 44 files whose full grid can be recovered (one, 20240523-0915, only after removing a stray `202`) and partial rows in 14 more [ext]. Proposal (Claude): the 58 are 0.65 % of 8,910 files and overlap with the files around them; if anything, take in only files whose full grid parses as written with only trailing leftover (an L1 change, to be done with the other L1 changes); no file is edited to parse |
| O11 | 3 parsed files have corrupted rows: drop the file, drop the rows, or keep them with a flag? | Found by format and grid-cell-set checks. 9 rows (6, 2, 1); one is latitude `21.60`, the grid value 21.600 written short [ext]. Proposal: keep the rest of the three files; the 8 rows that are not a grid cell are left out of analysis, flagged |
| O12 | Rainfall ≥ 1,000 mm per half hour in 2025 (max 5,407; 2024-05 max 583): radar artefacts? Cap? | 649 rows in 58 files (2025-07), 1,493 in 77 (2025-08); none inside lat 22.15–22.57, lon 113.83–114.45 (a rough box, not the border); maximum inside the box 206.19 / 148.53 / 252.81 [ext, checked]. Decision (user, 2026-11-16): exclude half-hour forecasts >158 mm from S7 analysis L2; retain 158.00 mm. Keep original values and provenance in `l2_s7_anomalies.csv`; raw/L1 remain unchanged. This is a project screening threshold, not an official physical maximum. No IQR deletion or further artefact-cause analysis |

**S14 / S12 road network**

| # | Question | Evidence |
|---|----------|----------|
| O13 | S14 has three headers (`Road Name,Segment ID`, `route,irn_id`, `irn_id,ucase(route)`): rename to one pair? 135–161 S11 segments have no S14 route: take S12 CENTERLINE `ROUTE_NUM`? | `ROUTE_NUM` is a route number, not a road name; it has a value for only 2 / 4 / 4 of the missing segments, `STREET_ENAME` for 130 / 149 / 143 (some `-99`) [ext]. Proposal: map the headers by name (the column order changes), not position; keep S14 route, S12 `STREET_ENAME` and `ROUTE_NUM` as separate fields |
| O14 | Which S12 version gives the geometry for a month? | 10 S11 segments of 2025-08 are only in older S12 versions; S12 L1 holds only the 4 versions of the three months. 4 layers changed field types from 2024-05 to 2025. Geometry of shared S11 segments changed for 65 / 79 (2025-07 versions) and 92 (2025-08) against 2024-05 [ext]. Proposal (Claude): the month's own version; the 10 missing segments from the latest older version that has them (needs versions not in L1 yet) |
# S11 / S12 linked data

<a id="s11-s12-linked-data"></a>

2026-11-19: the user requested S11 speeds linked to S12 road names and complete
SHAPE geometry. `data/cleaning/s11_s12.py` reads L1 without changing existing
raw, L1, or older L2 files. The output is one self-contained DuckDB database at
`data/interim/l2/s11_s12/traffic.duckdb`.

- `speeds`: HKT `time`, string `segment_id`, DOUBLE `speed`; keep only `valid=Y`
  and timestamps inside the source file's study month. No speed threshold,
  interpolation, resampling or duplicate removal is added.
- `roads`: one road reference per study month and segment. The three reference
  snapshots are 20240528-1049, 20250730-1031, and 20250829-1051. They are monthly
  reference maps, not proven effective-at-time geometries for every observation.
- The original full ISO WKB is retained, including curves; EPSG:2326 coordinates
  are not converted to longitude/latitude or reduced to a midpoint. NULL road
  names become empty strings; source `-99` name placeholders remain unchanged.
- `traffic` joins the two tables by segment ID and observation month, exposing
  only `time, segment_id, speed, road_name, SHAPE`. It avoids physically copying
  a road's geometry into every speed record. All data live inside the database;
  the view does not depend on external Parquet paths.
- `checks/s11_s12_road_sources.csv` records the selected version, raw bundle and
  index for each road/month, including whether historical fallback was used.

The ten IDs absent from one or more current reference maps were located in raw
archives; their full geometries are read directly with GDAL without linearizing
curves:

- 20240605-1035: 8797 (NORTH LANTAU HIGHWAY); 56821 (source name `-99`);
  60813, 62346, 63794, 63796, 63797 (SHA TIN RURAL COMMITTEE ROAD).
- 20250428-1041: 261807 (CHEK LAP KOK ROAD).
- 20250626-1050: 105473 (NGO CHEUNG ROAD).
- 20250730-1031: 59042 (CHE KUNG MIU ROAD), for the August reference.

These are historical references for still-reported S11 IDs, not evidence that
the historical alignment stayed physically unchanged until 2025. No replacement
geometry or road name is inferred from a nearby road. The script rejects an
unresolved segment ID, a duplicate road key, missing geometry, or a join that
changes the speed-row count.

Completed run: 202405 has 90,548,019 speed records / 4,349 online segment IDs /
0 historical fallbacks; 202507 has 75,899,503 / 4,384 / 8; 202508 has
81,256,533 / 4,378 / 9. Total speed rows and joined view rows both equal
247,704,055. Offline-only IDs do not enter the road references, explaining why
the fallback counts are lower than the original all-status 9 / 10 missing IDs.
The speed input has 253,672,121 rows: 5,924,527 offline rows are excluded first,
then 43,539 online observations outside the corresponding study month. No other
speed rows are removed.

# S8 / S9 / S10 simple cleaning

<a id="s8-s9-s10-simple-cleaning"></a>

2026-11-19: user requested simple cleaning for S8/S9/S10 and excluded S14 from
further work. Standalone implementation: `data/cleaning/l2_s8_s9_s10.py`.
Existing raw/L1 and older L2 files remain intact. The outputs below use
`*_clean.parquet` names; do not glob their directories together with legacy L2
files that have different schemas.

S8: keep all 731 dates in 2024-2025, with `date, rain_mm, trace`. Completeness is
`C` for every scoped row and is omitted. There are 126 Trace days; the source
defines Trace as less than 0.05 mm. The numerical approximation is 0, with the
original distinction retained by `trace=True`. No unavailable or invalid date
occurs within these two years; the historical 1900-02-29 placeholder is outside
scope. Output: `l2/s8/daily_clean.parquet`.

S9: remove offline rows, then online rows whose original date lies outside the
input study month, following the current S1 date policy. Do not infer a midnight
date correction from archive time. Combine original date and period_from as
HKT `time`; every source interval is 30 seconds. Keep `time, detector_id,
direction, lane_id, speed, volume, occupancy, sd`; measurements become DOUBLE.
Reject unexpected NULL/nonfinite/negative measurements and occupancy outside
0-100 rather than adding new automatic fixes. No speed outlier threshold,
interpolation, volume-zero filtering or SD filtering is added.

The natural S9 key is detector/time/lane. Identical complete readings are
deduplicated. When the remaining distinct records disagree on direction or
measurements for one key, all its variants are excluded from the main table;
other lanes at that time remain, so observed lane sets can be incomplete.
The 14 conflicting source readings are saved separately at
`checks/l2_s9_simple_202405_conflicts.parquet`.

- 202405: 2,157,166 input - 9,162 offline - 275 online outside month -
  561 duplicate copies - 14 conflicting readings = 2,147,154 output.
- 202507: 1,688,926 - 84 - 432 - 26 - 0 = 1,688,384.
- 202508: 1,678,237 - 36 - 408 - 28 - 0 = 1,677,765.
- Total: 5,513,303 output rows in `l2/s9/<YYYYMM>_clean.parquet`.

S10: keep both source versions, 13 and 20 rows, in
`l2/s10/<YYYYMMDD>_clean.parquet`. Keep the six S2-style fields:
`AID_ID_Number, District, Road_EN, Latitude, Longitude, Rotation`. Trim text,
collapse repeated spaces in English descriptions, remove the redundant trailing
`[AID...]` label, and cast coordinates and rotation to DOUBLE. Preserve the
remaining English description, including bounds and landmarks. Remove Chinese
names, source fields, HK Grid coordinates and Direction; do not replace old
Rotation values with newer ones. January 2024 is the study reference; every
retained S9 detector has a matching ID in that version.

All outputs pass no-NULL checks. S8 dates, S9 detector/time/lane keys, and S10
detector IDs within each version are unique. Rule counts are in
`checks/l2_s8_s9_s10_simple_counts.csv`; final profiles use the existing
`data/cleaning/profile_columns.py` under `checks/profiles/`.


## S13 README 详细过程归档（2026-11-19）

<a id="s13-readme-detail"></a>

以下保留原速查中的详细统计和审计入口，当前主表以 events_clean.parquet 为准。


- 中英文及来源字段重复 → `l2_s13.py` 只保留英文消息字段，发布时间转为香港时间；来源另存审计。
- 三语言存档有重叠 → 修订状态后按全部清洗字段去重，输出 `s13/messages_clean.parquet`（5,556 行、11 列、2,243 个事件）。
- 已接受的模型结束建议 → 将 1,698 条不同 UPDATED 消息修订为 CLOSED；原状态、原因和证据写入审计。
- 消息多次更新 → 按相邻公告时间拆成道路区间，输出 `s13/events_clean.parquet`（3,955 行、8 列，时间为香港时间）。
- 原因粗细或地点版本不同 → 优先明确、具体的原因；地点版本分别保留；词表外的明确原因归 `OTHER`，不增加严重程度字段。
- 226 项待复核 → 199 项补录、18 项信息不足排除、9 项仅保留原有备注；[逐项处理](../data/interim/checks/s13_update_review/review_resolution/manual_items.json)另存，L2 不放审计列。
- 道路字典匹配 → 留待后续集成处理。

- UPDATED 有时正文已说明全部恢复 → 三个小模型分批判读 3,020 条不同消息，各输出一份建议 CSV；部分恢复、车龙未散保留 UPDATED，含糊内容标为不确定。

[模型判读 CSV 1](../data/interim/checks/s13_update_review/review_1.csv) · [CSV 2](../data/interim/checks/s13_update_review/review_2.csv) · [CSV 3](../data/interim/checks/s13_update_review/review_3.csv)；工具 `classify_s13_updates.py` 负责准备输入和校验结果。

- 三个研究月的英文存档中，2,243 个事件仅 1,267 个有 NEW 和 CLOSED（56.49%）→ 扩查 2024–2025 全年英文后为 1,281 个（57.11%）。
- 再补全年繁体、简体官方存档 → NEW 和 CLOSED 齐全的事件增至 1,775 个（79.14%），比原三个月增加 508 个。
- 补全前缺 NEW 的 396 个、缺 CLOSED 的 688 个（含两端都缺的 108 个）→ 补全后分别剩 127 个、365 个（含两端都缺的 24 个），共 468 个事件仍不完整。

[逐事件补全对照](../data/interim/checks/s13_research_events_multilanguage_coverage.csv)；完整指状态齐全，实际事件起止仍需结合正文判断。

