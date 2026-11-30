# Proposal Data Section — Four-slide Draft

Existing Canva proposal presentation, pages 5–8. Approximately four minutes.

Page 7 update: 41 Amber / 18 Red / 5 Black warning intervals in the selected three months, including all five Black warnings issued in 2025. Verified from `data/interim/l2/s4/rainstorm.parquet` and HKO's annual summary: https://www.hko.gov.hk/en/wxinfo/pastwx/2025/ywx2025.htm . These are warning intervals, not rain days or independent storm counts. Earlier wording claiming four for the whole year was incorrect.

Suggested spoken addition: “我们先选择了暴雨事件比较多的几个月。这三个月包含四十一次黄雨、十八次红雨和五次黑雨警告，也覆盖了二〇二五年全部五次黑雨警告。”

English: “We start with months rich in heavy-rain events. The sample contains forty-one Amber, eighteen Red and five Black warning intervals, including all five Black warnings issued in 2025.”

Status: the source-diversity revision is saved. A new draft simplifies pages 6–7, adds verified traffic and rainfall examples, and focuses page 8 on observed issues and proposed cross-source checks; it has been previewed and awaits approval. Notes below reflect this draft.

- Original presentation: https://www.canva.com/design/DAHXyAxySl0/HSSkjJNIQ6uGvsCXZOCn0A/edit
- Previous approved transaction: `1469818864760000698` (committed).
- Latest approved transaction: `5905864502243255718` (committed).
- Current draft: https://www.canva.com/d/WpsM6fM6AC_IMoP
- Current transaction: `4684263104740527183` (pending approval).

## 四页之间的逻辑

第一页先展示可用于研究的数据多样性：交通与天气之外，还有路网、事件、地形和水浸地点；区分已整理和拟补充来源。第二页才因数据规模而收束到三个月的初步实验，并用两套交通数据说明记录的规模和含义：原始车道读数和处理后的路段车速并不是同一种记录。第三页说明整合的价值——区内雨量与全港预警提供不同信息，连接到交通记录后，才能按地点、时间和天气条件进行比较。第四页呈现整合过程中实际发现的问题：官方字段也会互相矛盾，这促使我们考虑用额外来源继续核验。

页面展示来源、数值和具体例子；“为什么先做三个月”等解释放在讲稿。数据规模本身不是“有趣”的结论；发现不一致、追查依据、寻找核验办法，才是值得讲的探索过程。

## Scope and presentation approach

- Initial experimental sample: May 2024, July 2025 and August 2025, 93 calendar days.
- The full 2024–2025 period is a possible later extension, after the initial study, depending on progress and time.
- ~53 GB describes historical monthly ZIP archives, not the experimental sample or current disk usage. Some historical bundles were deleted locally; their download plans and size manifest remain.
- Main analysis: S1–S6; S8 supports rainfall checks. S7 and S9–S14 remain available for extensions and checks.
- TD uses warm brown; HKO uses blue-grey; S6 public holidays use distinct green (#18813F). Lands Department uses muted purple and Drainage Services Department uses teal. Candidate inputs carry an asterisk, not an invented S-number.
- Preserve source hyperlinks. Do not read every source ID or every number aloud.
- No new research questions, model descriptions or preliminary model results are added to these four pages. The following methodology section covers the processing procedure.

## Page 5 — Data Overview · about 45 seconds

### English slide copy

**Data Overview**

**Existing archive: 14 datasets · ~53 GB ZIP (2024–2025)**

**Transport Department**
- S1 Raw traffic speed, volume and occupancy
- S2 Detector locations and road attributes

**Impact** — connector from weather toward traffic

**Hong Kong Observatory**
- S3 Hourly district rainfall ranges
- S4 Rainstorm signal intervals

S5 Cyclone signals · S6 Public holidays · S8 Daily rainfall checks

**Other data sources**
- **HKO** — Gridded rainfall · S7
- **TD** — Smart-lamppost data & segment speeds · S9–S11
- **TD** — Road network & route mapping · S12 / S14
- **TD** — Traffic incidents & closures · S13
- **Lands Department** — Terrain / elevation*
- **Drainage Services Department** — Flood-prone locations*

Sources: TD · HKO · Lands Department* · Drainage Services Department* · public holiday calendar.  
*Potential additions, not yet collected; the archive total above covers existing datasets only.*

### 中文讲稿

我们的数据不仅包括交通和天气，也包括道路与事件信息。目前已整理十四项数据，二〇二四至二〇二五年的历史压缩包约有五十三 GB。运输署的车速、车流量和位置数据，与天文台的雨量和预警构成主线。除此之外，雷达雨量、路网和交通消息可以提供更具体的空间和事件信息。我们也考虑补充地政总署的地形数据，了解道路周围的高程背景，以及渠务署的水浸易发地点资料，作为检查异常路段的额外依据。这两类标了星号，目前属于候选来源。不同来源能提供不同角度的信息，而下一页介绍我们初步实验所采用的范围。

### English speaker notes

Our data cover traffic and weather, as well as road and event information. We have collected fourteen datasets, with roughly fifty-three gigabytes of historical ZIP archives for 2024 and 2025. Transport Department readings and Observatory rainfall and warnings form the core. Radar rainfall, road networks and traffic news provide further spatial and event information. We could also add Lands Department terrain data to describe elevation around roads, and Drainage Services Department flood-prone locations as further evidence when investigating unusual traffic conditions. These starred sources are candidates, not yet collected. The next slide narrows this wider range of data to our initial experimental scope.

### Visual description

Keep the traffic photograph on the left, weather illustration on the right, and the Impact connector between their source groups. A single summary line describes only the existing archive. The lower band shows six kinds of additional data, with provider names and consistent provider colours. Group existing S9–S11 and S12/S14 to make room for two meaningful candidate providers. Preserve all existing source IDs through the groups; do not give uncollected candidates S15/S16 identifiers. The two-line footnote identifies sources and marks candidates. Do not put the three-month scope on this page; introduce it on the next page.

### Weather illustration provenance

- File: `docs/assets/proposal-weather-illustration.png`
- Generated with the built-in image generation tool; illustrative, not an observed research event or dataset evidence.
- Canva asset: `MAHYePvVqwg`. The traffic image reuses the original Canva asset `MAHYdrVM6c0`.
- Prompt:

> Use case: photorealistic-natural. Asset type: a standalone vertical editorial weather photograph used at the right side of an existing university research proposal slide. Primary request: Hong Kong city weather during heavy rain, muted blue-grey monsoon clouds and rain curtains over Victoria Harbour, city high-rises fading in wet atmospheric haze. Composition: portrait 3:4 aspect ratio, broad sky in upper half and recognizable Hong Kong harbour skyline low in frame; focus on rainfall and cloud cover, no foreground traffic, no people. Mood: daytime storm, realistic restrained contrast, sophisticated cool grey and blue palette to pair with a cream and terracotta slide and a wet Hong Kong highway photograph. Natural photo texture, plausible architecture, no lightning spectacle, no disaster scene, no flooding. No words, text, logos, captions, charts, diagrams, borders or watermark. Output only this one weather photograph, not a slide or presentation layout.

## Page 6 — Traffic: Raw and Processed · about 50 seconds

### English slide copy

**Traffic: Raw and Processed**

Initial experiments: **3 of 24 months · 93 days**  
May 2024 · July–August 2025

**S1 Raw detector readings**
- **332.9 million** lane readings
- **3.08 GB ZIP**
- 30 s · 784 detectors
- Speed · Volume · Occupancy
- **Main input**

**S11 Processed segment speeds**
- **253.7 million** segment records
- **1.69 GB ZIP**
- ~2 min · ~4,400 segments
- Processed average speed
- **Potential cross-check**

**One S1 record · AID01101 · Middle Lane**  
5 Aug 2025 · 07:53:00–07:53:30 HKT  
**Speed 43 km/h · Volume 2 vehicles · Occupancy 1%**

Three-month figures; compressed ZIP sizes. Full 2024–2025: possible later extension.

### 中文讲稿

考虑到数据量，我们先从二十四个月中的三个月开始，共九十三天。主要的交通数据有两种：S1 是三十秒粒度的原始车道读数，三个月约三点三三亿条，压缩包三点零八 GB；S11 是处理后的路段车速，大约每两分钟更新，约二点五四亿条，压缩包一点六九 GB。我们目前主要用 S1，它保留车速、车流量和占有率，能够自己检查和聚合；S11 可以作为后续对照。下面就是一条真实记录：一个车道的三十秒里，速度四十三公里每小时，经过两辆车，占有率百分之一。完整两年仍然只是后续可能扩展的范围。

### English speaker notes

Given the volume, we start with three of the twenty-four months, covering ninety-three days. S1 contains raw thirty-second lane readings: about three hundred and thirty-three million records and three point zero eight gigabytes of ZIP files. S11 contains processed segment speeds, roughly every two minutes: about two hundred and fifty-four million records and one point six nine gigabytes. We mainly use S1 because it preserves speed, vehicle count and occupancy for our own checks and aggregation. S11 is a potential comparison. The example below shows one lane over thirty seconds: forty-three kilometres per hour, two vehicles, and one-percent occupancy. The full two years remain a possible extension.

### Visual description

Keep two open columns with counts and ZIP sizes dominant. Compress frequency and coverage into one line per source. Retain a short field-description line and a clear current role. Use the lower whitespace for one verified S1 record, with its detector, lane, observation period and three values. The source roles move beneath their source headings. Field definitions and zero-volume speed placeholders remain in the backup notes, not on the slide.

## Page 7 — Rainfall and Warnings · about 45 seconds

### English slide copy

**Rainfall and Warnings**

**S3 Local rainfall**
- Hourly · 18 districts
- Range across district gauges

**27 mm ├────────┤ 60 mm**  
Southern District · minimum to maximum  
5 Aug 2025 · 06:45–07:45 HKT

**S4 Public warning**
- One signal for all of Hong Kong
- Issue and cancellation times
- Amber · Red · Black

**Traffic detector → district rainfall + warning at that time**

### 中文讲稿

天气数据主要是区级雨量和全港预警。S3 每小时提供十八个区的雨量范围。比如这里，南区这一小时是二十七至六十毫米，表示区内不同测站的范围，并不是每条路都精确测得这个雨量。S4 是全港统一的黄、红、黑预警，记录了发出和取消时间。所以，同一信号下，各区的雨量仍然可能不同。我们通过检测器所在区和观测时间，把交通记录与这两种天气信息对应起来。

### English speaker notes

Our main weather inputs are district rainfall and territory-wide warnings. S3 gives hourly ranges for eighteen districts. In this example, Southern District recorded twenty-seven to sixty millimetres during one hour. The range comes from different gauges, not exact measurements on every road. S4 records Amber, Red and Black warnings and their issue and cancellation times. The same warning can therefore accompany different local rainfall. Using each detector's district and observation time, we match its traffic readings to both weather inputs.

### Visual description

Show the local rainfall example as a minimum–maximum range: native editable 27 mm and 60 mm labels aligned above the endpoints of a blue range connector. It represents differences across district gauges in one hour, not a time series or two named station readings. Keep the three warning colours on the right. Remove the cleaned-record count and the longer analytical-purpose sentence. Retain only the difference between local rainfall and territory-wide warnings, plus one short matching line. Supporting detail remains in the notes and evidence section.

## Page 8 — Data Issues and Further Checks · about 90 seconds

### English slide copy

**Data Issues and Further Checks**

**Direction mismatch · AID10120, Shenzhen Bay Bridge**

**139–142** detectors with direction-field mismatches per month

**S1** — Traffic readings: **North East**  
**S2** — Location table: **South West**  
Road name in S2: **Northbound**

**Current handling**  
Keep both values; use S1 provisionally.

**Next check (proposed)**  
Cross-check with S12 road geometry and travel direction.

**S1: a 30-second anomaly**  
AID02215 · 30 May 2024  
2 rows → 4 rows → 2 rows  
08:24:30 → 08:25:00 → 08:25:30  
Fast + Fast / Slow + Slow  
Average each pair; flag as corrected.

### 中文讲稿

把数据接起来之后，我们发现官方来源之间也会有矛盾。比如深圳湾大桥的 AID10120，S1 交通读数写东北，S2 位置表写西南，而 S2 的路名又写着北行。路名只是 S2 里的另一个字段，所以还不能把它当成独立证据，直接判断哪边正确。目前我们保留两个方向，分析先用 S1。接下来可以结合检测器位置和 S12 路网，用道路走向与通行方向继续核验，这项工作还没有完成。

S1 内部也有一个很直观的异常：同一个检测器，前后都只有两条车道记录，中间一个三十秒时段却出现四条。检查后发现，快线和慢线各出现了两次，而且读数不同，并不是道路真的增加了两条车道。我们目前对同名车道的两条读数取平均，并标记这次修正。这说明既要检查同一来源前后是否一致，也要核对不同来源是否一致。

### English speaker notes

Linking these sources revealed disagreements even within official data. For detector AID10120 on Shenzhen Bay Bridge, S1 says North East, while S2 says South West and its road name says Northbound. The road name is another S2 field, so it is not independent confirmation. We preserve both directions and currently use S1. A next step is to match the detector location to S12 road geometry and travel direction for further evidence. This check is not completed.

Within S1, one detector briefly has four lane records instead of two, then returns to two thirty seconds later. Fast and Slow are each listed twice, with different readings. This does not mean the road gained two lanes. Our current cleaning rule averages each same-lane pair and flags the correction. So we check consistency over time within a source, as well as consistency between sources.

### Visual description

Keep the direction conflict as the dominant example and S12 as a proposed check. The bottom strip shows the verified 2 → 4 → 2 row anomaly, with the middle period highlighted. Evidence: cleaning.md D5; AID02215, 2024-05-30 08:25:00. Same-name lane readings differ; these are not identical duplicate rows. The existing rule averages each pair and flags it.

Saved to Canva: pages 6–8 use the approved generated visuals, with data-checks-annotated-slide-v2.png on page 8. Transaction 4347619073130695635 committed successfully. Page 8's S13 example remains a backup discussion rather than slide content.

## Backup explanations (not default spoken script)

- Volume counts vehicles per 30 seconds; occupancy is the percentage of the observation period when the detector is occupied. Zero-volume speed can be a speed-limit placeholder rather than a measured vehicle speed.
- S3 has 40,176 cleaned district-hour records in the sample. This is a cleaned observation count, not a raw-file count.
- Archive gaps remain a documented issue: 27.0%, 46.6% and 41.0% of possible 30-second periods are absent in the three study months. They are not zero-traffic periods. This example is retained for questions but removed from page 8 to leave room for the S13 investigation.

## Evidence and accuracy notes (not slide content)

- Historical inventory: README.zh.md, current progress; docs/raw_data.md, inventory and download plans. Approximately 53 GB is the repository's historical monthly-archive summary, not the current on-disk size or a claim that experiments use two years.
- Initial three-month scope: docs/PROPOSAL.md §3; src/l3.py MONTHS.
- Conditional later extension: user clarification in this conversation; completing the initial study comes first. No commitment to a two-year experiment.
- Current source roles: docs/PROPOSAL.md §3, docs/processing.zh.md, docs/cleaning.md scope.
- S1 rows: 332,877,671 L1 lane readings (data/interim/checks/s1_rows_summary.csv). S1 L2 has 332,874,105; both round to 332.9 M. Reporting detectors: 784 in the study sample, not 790 metadata rows.
- S11 rows: 94,800,152 + 76,831,529 + 82,040,440 = 253,672,121 (data/interim/checks/s11_summary.csv). Records are segment × snapshot observations, not distinct roads or vehicles.
- S11 resolution: observed files are approximately every 2 minutes, despite older high-level inventory entries saying ~1 minute. See docs/raw_data.md S11, Times.
- Current original ZIP sizes, measured from the three retained monthly bundles: S1 3,084,780,694 bytes = 3.08 GB; S11 1,693,657,697 bytes = 1.69 GB. GB = 10^9 bytes. These are compressed file sizes, not decoded XML or Parquet sizes.
- Verified S1 slide example: queried data/interim/l1/s1/202508.parquet for date 2025-08-05, period_from 07:53:00, AID01101, Middle Lane; result speed 43, volume 2, occupancy 1, valid Y, period_to 07:53:30. This matches docs/raw_data.md S1 structure example.
- S1 zero-volume speed placeholders: docs/raw_data.md S1, docs/cleaning.md P4. Do not treat them as measured speeds.
- S3 records: 40,176 after cleaning = 2,232 hourly periods × 18 districts, including explicit zero rows and interpolated missing bulletins. It is not a raw-bulletin count.
- Rainfall range connector asset: docs/assets/rainfall-range.svg; Canva asset MAHYectSrA4. Labels remain native Canva text.
- Rainfall example: verified against data/interim/l2/s3/rain.parquet; Southern District, 2025-08-05 06:45–07:45 HKT, low 27, high 60. It is a range among gauges within the district over one hour, not a 15-minute reading.
- Matching: docs/cleaning.md D11; src/l3.py. District names are mapped from S2; station-level rainfall is not being claimed.
- Direction mismatch counts include six spacing-only cases; 139–142 is a count of field mismatches, not all opposite directions. Source: docs/raw_data.md S1 quirks.
- Direction conflict: docs/cleaning.md D1; docs/findings_and_next.md §3. The road name is another S2 field, not an independent third dataset. S12 validation remains proposed.
- Sensor anomaly and proposed S13 check: docs/findings_and_next.md §3 and H7 describe occupancy 100%, speed/volume 0 lasting at least 30 minutes; sensor failure versus disruption is unresolved, and the S13 validation is proposed.
- Archive gaps: report/main.tex Data; docs/PROPOSAL.md §3. Months have 27.0%, 46.6%, 41.0% of possible 30-second periods absent. These are unrecorded archive periods, not an equal percentage of detector rows deleted during cleaning.
- Size rankings depend on period and representation. Do not label S1 and S11 the two largest three-month sources: S7's three retained ZIP bundles total 1.795 GB, slightly above S11's 1.694 GB.

## Candidate source rationale and limits (not slide content)

- **Lands Department, 5 m Digital Terrain Model:** verified as a publicly available download. Proposed use: broad elevation and terrain context around roads, as a possible explanatory feature. Do not claim it establishes a flooding mechanism or precisely measures each road surface. The official description includes non-ground features such as elevated roads, bridges and vegetation; the published specification cites aerial imagery from 2014–2015 and ±5 m vertical accuracy. Its 5 m grid is not 5 m vertical accuracy and does not imply a recent bare-earth survey. The dataset has not been collected or integrated in this project.
- **Drainage Services Department, flood-prone areas:** verified departmental information, proposed as contextual evidence when investigating affected roads. This is not a timestamped record of flooding on each road, and absence from the list does not establish absence of flooding. The current flood-prone-area scheme replaces the earlier blackspot list. For historical 2024–2025 analysis, check a period-appropriate publication/version before treating locations as contemporaneous features. The current page and the 2023–24 sustainability report provide sources to investigate; no alignment or correction has been performed.
- These uses are proposed analytical ideas, not findings or validated predictors. Neither candidate is included in the 14-dataset / ~53 GB archive total.

## Official source links

- S1/S2/S11/S14 — TD traffic: https://data.gov.hk/en-data/dataset/hk-td-sm_4-traffic-data-strategic-major-roads
- S3 — HKO Current Weather Report: https://data.gov.hk/en-data/dataset/hk-hko-rss-current-weather-report
- S4 — HKO rainstorm history: https://www.hko.gov.hk/en/wxinfo/climat/warndb/warndb3.shtml
- S5 — HKO cyclone history: https://www.hko.gov.hk/en/wxinfo/climat/warndb/warndb1.shtml
- S6 — Public holidays: https://data.gov.hk/en-data/dataset/hk-dpo-statistic-cal
- S7 — Gridded rainfall nowcast: https://data.weather.gov.hk/weatherAPI/hko_data/F3/Gridded_rainfall_nowcast.csv
- S8 — Daily rainfall: https://data.gov.hk/en-data/dataset/hk-hko-rss-daily-total-rainfall
- S9/S10 — Smart-lamppost detectors: https://data.gov.hk/en-data/dataset/hk-td-tis_33-traffic-data-traffic-detectors-installed-at-smart-lampposts
- S12 — Road network: https://data.gov.hk/en-data/dataset/hk-td-tis_15-road-network-v2
- S13 — Traffic news: https://data.gov.hk/en-data/dataset/hk-td-tis_19-special-traffic-news-v2

### Newly considered providers

- Lands Department — Digital Terrain Model resource: https://data.gov.hk/en-data/dataset/hk-landsd-openmap-5m-grid-dtm/resource/620c4f4f-eac4-472f-9074-dffa2ad596fd
- Lands Department — DTM specification: https://www.landsd.gov.hk/en/spatial-data/open-data/kf_dtm.html
- Drainage Services Department — Flood-prone areas: https://www.dsd.gov.hk/EN/Flood_Prevention/Our_Flooding_Situation/Flood_Prone_Areas/index.html
- Drainage Services Department — 2023–24 report for historical context: https://www.dsd.gov.hk/EN/Files/publication/DSD-SR2023-24_Full-Report_English.pdf
