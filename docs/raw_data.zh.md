# 原始数据字典

> 本文是 [`raw_data.md`](raw_data.md) 的中文版，两者内容一致。字段名、文件名和代码保留英文原文。

本文档说明每个**原始**数据来源在发布时的样子：来自哪里、怎样获取、格式和结构、每个字段的含义、
实际出现哪些取值，以及检查真实数据时发现的问题。处理后的表格见
[`processing.zh.md`](processing.zh.md) 和 [`database_description.md`](database_description.md)。

文中标为"实测"的数字，来自 2026 年 9 月对真实数据的只读审计。除特别说明外，交通数据用的是 2025 年 8 月 5 日（黑雨当天）。

除特别说明外，所有时间均为**香港时间（HKT，UTC+8）**。

## 数据清单（硬盘上，2026-09-29）

以下都在 `data/raw/` 下。**主要** = 核心分析要用；**可选** = 扩展分析（路段车速、智能灯柱、交通事故、雷达预报）。

| 编号 | 数据 | 提供者 | 时间粒度 | 空间单位 | 硬盘上有 | 大小 | 级别 |
|----|------|--------|----------|----------|----------|------|------|
| S1 | 交通探测器读数（车速、车流、占用率） | 运输署 | 30 秒时段 | 车道 × 探测器（约 790 个） | 2024-01 至 2025-12，月度打包 | 23 GB | 主要 |
| S2 | 交通探测器位置 | 运输署 | 按版本 | 探测器 | 2021-08 至 2026-04，8 个版本 | 0.3 MB | 主要 |
| S3 | 现时天气报告（分区雨量） | 天文台 | 每小时 | 18 区（最小–最大毫米） | 2024-01 至 2025-12，月度打包 | 28 MB | 主要 |
| S4 | 暴雨警告信号 | 天文台 | 每个信号 | 全港 | 1998-04 至 2026-08 | 37 kB | 主要 |
| S5 | 热带气旋警告信号 | 天文台 | 每个信号 | 全港 | 1946 至 2026-09 | 136 kB | 主要 |
| S6 | 公众假期 | 1823 | 每天 | 全港 | 10 个版本，2019-07 至 2026-05（覆盖 2018 至 2027） | 31 kB | 主要 |
| S8 | 逐日总雨量 | 天文台 | 每天 | 1 个站（天文台总部） | 1884-03 至 2026-08 | 0.8 MB | 主要 |
| S9 | 智能灯柱探测器读数 | 运输署 | 30 秒时段 | 车道 × 探测器（17 个有数据） | 2024-01 至 2025-12，月度打包 | 0.9 GB | 可选 |
| S10 | 智能灯柱探测器位置 | 运输署 | 按版本 | 探测器 | 2023-12、2024-01 | 8 kB | 可选 |
| S11 | 路段车速（运输署处理后） | 运输署 | 约 1 分钟一份 | 路段（约 4,400 个） | 2024-01 至 2025-12，月度打包 | 13 GB | 可选 |
| S14 | 路段 → 路线编号 | 运输署 | 按版本 | 路段 | 2021-08 至 2023-09，6 个版本 | 0.2 MB | 可选 |
| S12 | 路网几何（FGDB） | 运输署 | 按版本（2024–25 年共 34 个） | 道路中心线（35,837 条） | 2024-01 至 2025-12，月度打包 | 0.6 GB | 可选 |
| S13 | 特别交通消息（事故、封路） | 运输署 | 每条消息的每次更新 | 位置文字；部分有区和经纬度 | 2024-01 至 2025-12，月度打包 | 61 MB | 可选 |
| S7 | 格点雨量临近预报（雷达**预报**） | 天文台 | 每 15 分钟，预报 +30 至 +120 分钟 | 约 2 公里网格，121 × 121 | 2024-01 至 2025-12，月度打包 | 12 GB | 可选 |

编号：**S** = 使用的来源；**N** = 拿不到或不使用的来源。（S14 在 2026-09-29 之前叫 N1，因为 S11 要用它而改名。）

2026-09-30 起，S1、S7、S9、S11 在硬盘上只保留三个月：2024-05、2025-07、2025-08，也就是先处理的这三个月
（分别为 3.1、1.8、0.1、1.7 GB）。其余 21 个月的打包文件（共 46.5 GB）已删除，可以用下面的 plan 重新下载；
删除清单在 `data/interim/deleted_bundles.txt`。

拿不到历史数据的：N2 自动气象站逐小时雨量，以及天文台 JSON 版的现时天气报告（`weather.php?dataType=rhrread`），两者都不在历史存档中。

### 文件放在哪里、由谁下载

按数据来源分两个下载工具：

**`hkgovdata.download`（DATA.GOV.HK 历史存档）**：S1、S2（3 个版本）、S3、S6（10 个版本）、S7、S9–S14（S14：1 个版本）。
按 `plans/` 里的 plan 下载；目录结构为 `data/raw/<网址主机>/<网址路径>/`：

| Plan | 内容 | 大小 |
|------|------|------|
| `2024_2025_main.json` | S1、S3、S13、S2（2022-03、2024-02、2025-10）、S14（2023-09）、S6（10 个版本，2019-07 至 2026-05） | 25.2 GB |
| `2024_2025_optional.json` | S11、S9、S7、S10 | 28.1 GB |
| `road_network_2024_2025.json` | S12 | 0.6 GB |

```bash
python -m hkgovdata.download run plans/2024_2025_main.json --out data/raw
```

S6 这一项是 2026-09-30 加进 plan 的，下载时每个版本单独建一个 plan 来跑：如果作为一个 plan 一起跑，
它的 10 个大小查询会同时发出，存档服务器断开了其中一部分连接（SSL EOF）。

```
<网址主机>/<网址路径>/bundle/<YYYYMMDD>.zip          存档的月度打包文件，原样保存
<网址主机>/<网址路径>/data-dictionary/<日期>/<文件名>  存档的数据字典各版本
<网址主机>/<网址路径>/schema/<日期>/<文件名>           存档的结构定义各版本（只有 S13 有）
```

打包文件里每个成员的名字是 `<URL 编码的目录>/<YYYYMMDD-HHMM>-<文件名>`，即一份快照的存档时间。
每个打包文件还附带一个约 3 kB 的 `<日期>-0000-data-dictionary.pdf`，里面只有一句"请用 get-data-dictionary 获取"；
真正的数据字典在 `data-dictionary/` 里。

**`src.download`（旧的下载工具）**：历史存档里没有的数据，或 plan 没有包含的版本：

| 命令 | 写入 | 数据 |
|------|------|------|
| `warnings` | `hko/rstorm.dat`、`hko/tc.dat`（及解析后的 `rainstorm_warnings.csv`、`tc_signals.csv`） | S4、S5（不在 DATA.GOV.HK 上）。下载后先解码再写回，文件开头的 BOM 因此被去掉；其他内容不变 |
| `static` | `hko/daily_HKO_RF_ALL.csv`、`td/traffic_speed_volume_occ_info.csv` | S8；S2 实时副本（与其 2026-04 版本相同） |
| `static-history` | `td/traffic_speed_volume_occ_info/<YYYYMMDD>.csv`、`td/speed_segments_info/<YYYYMMDD>.csv` | S2 的 2021-08 至 2021-12 和 2026-04 版本；S14 的 2021-08 至 2022-10 版本 |
| `holidays` | `calendar/public_holidays.csv` | S6，所有存档版本合并（较新的版本覆盖较旧的）。这是加工过的结果，不是原始数据：L1 读的是存档的各个版本 |

两边都有的版本已逐字节核对，`src.download` 的副本已删除。
这些数据的数据字典是手动存进 `hko/data-dictionary/` 和 `td/data-dictionary/` 的（见"数据字典"一节）。
S6 的数据字典原来放在 `calendar/data-dictionary/`，与现在 plan 下载的逐字节相同，已于 2026-09-30 删除。

---

## 历史文件怎样获取

S1 和 S3 的实时网址永远只返回**最新**的文件。过去的版本要从
[DATA.GOV.HK 历史存档 API](https://data.gov.hk/en/help/api-spec) 获取：

| 接口 | 参数 | 返回 |
|----------|------------|---------|
| `https://app.data.gov.hk/v1/historical-archive/list-file-versions` | `url`（实时网址）、`start`、`end`（`YYYYMMDD`） | JSON：`timestamps`（每个存档版本一个，格式 `YYYYMMDD-HHMM`）、`data-files`（ZIP 打包文件，通常每月一个）、`data-dictionary-dates` |
| `https://app.data.gov.hk/v1/historical-archive/get-file` | `url`、`time` | HTTP 302 跳转到文件。`time=YYYYMMDD-HHMM` 取一份快照；`time=YYYYMMDD`（打包文件的时间戳）取整个打包 ZIP |
| `https://app.data.gov.hk/v1/historical-archive/get-data-dictionary` | `url`、`date` | HTTP 302 跳转到 `date` 当天生效的数据字典（该日或之前最新的版本） |
| `https://app.data.gov.hk/v1/historical-archive/get-schema` | `url`、`date` | 同上，取结构定义（例如 XSD） |

交通数据的打包文件每月约 1 GB。包内文件名为
`<URL 编码后的实时网址>/<YYYYMMDD-HHMM>-rawSpeedVol-all.xml`。`hkgovdata.download` 保存整个月度打包文件
（见"数据清单"一节），也可以用 HTTP 分段请求只取打包文件中某几天的文件。各接口在测试中的实际回应记录在它的模块说明里。

**存档时间 ≠ 测量时间。** 版本的时间戳是存档系统抓取文件的时间，不是数据的测量时间（见 S1 和 S3）。

---

## 数据字典

每个数据来源旁边都有官方数据字典，放在 `data-dictionary/` 文件夹里（文件名保留存档的 `<日期>-` 前缀）。
2024–2025 年间字典有改动的，保留了多个版本。很多版本提取文字后完全相同，下表列出内容不同的版本。

| 来源 | 数据字典（在 `data/raw/` 下） | 不同的内容 |
|------|------------------------------|------------|
| S1、S2、S11、S14 | 各资源文件夹及 `td/data-dictionary/` 里的 `dataspec-traffic-data-strategic-major-roads.pdf`（20210812、20211118、20240418） | 20211118 → 20240418（最后更新 2022 年 11 月 30 日）：只改了措辞（`valid`、占用率定义），结构不变 |
| S9、S10 | `dataspec-traffic-data-slp.pdf`（20231228、20240418） | 一种：XML 结构与 S1 相同 |
| S3 | `HKO_Open_Data_API_Documentation.pdf`（11 个版本） | 三种；它说明的是 JSON API，**不是我们用的 RSS 文件** |
| S4、S5 | `hko/data-dictionary/hko-webpage-warndb3.shtml.html`、`…warndb1.shtml.html` | **没有官方数据字典**：保存的是天文台数据库网页（2026-09-29），里面有临时记录、信号编号沿革等说明 |
| S6 | `www.1823.gov.hk/common/ical/en.json/data-dictionary/…-1823_cal_dictionary.pdf`（4 个版本） | – |
| S7 | `HKO_gridded_rainfall_nowcast_documentation.pdf`（6 个版本） | 一种 |
| S8 | `hko/data-dictionary/20250227-data_dictionary_daily_total_rainfall.pdf` | – |
| S12 | `rdnet_dataspec.zip`（5 个版本）：FGDB、GML、KML 各一份 PDF | – |
| S13 | `Data_Specification_for_STN_Eng_v4.0.pdf`（2 个版本）+ `schema/20210608/20210608-trafficnews.xsd` | 一种 |

阅读时发现：

| 发现 | 详情 |
|------|------|
| `valid` = 探测器在线 / 离线 | S1/S9：2022 年的字典把 `Y` 定义为 "Detector Online"、`N` 为 "Detector Offline"（2021 年写的是 "valid / non-valid"） |
| 字典里的列名 ≠ 文件 | S2 字典写 `Device_ID`，文件里是 `AID_ID_Number`；S14 字典写 `segment_id`、`road name`，文件里是 `irn_id`、`ucase(route)`。以文件为准 |
| S3 格式没有文档 | RSS 公告是自由文字；我们的解析器遇到任何意外都会直接报错（见 S3） |
| 存档里有截断的字典文件 | 6 个版本缺少 PDF 结尾标记 `%%EOF`（天文台 API 文档 20240921、20241022、20241116、20250311；格点临近预报 20240921、20241010）；第二天的版本是完整的 |
| 存档链接损坏 | 字典版本 20221214（运输署主要道路）和 20240229（天文台 API）跳转到存储服务器上不存在的文件（404），所以硬盘上没有；S14 改为保存 20211118 和 20240418 |

---

## S1. 交通探测器读数（`rawSpeedVol-all.xml`）

| | |
|---|---|
| 数据集 | [主要干道及道路交通数据](https://data.gov.hk/en-data/dataset/hk-td-sm_4-traffic-data-strategic-major-roads)，资源 "Traffic Speed, Volume and Road Occupancy (Raw Data)" |
| 实时网址 | `https://resource.data.one.gov.hk/td/traffic-detectors/rawSpeedVol-all.xml` |
| 结构定义 | [`SpeedVolOcc-BR.xsd`](https://static.data.gov.hk/td/traffic-data-strategic-major-roads/info/SpeedVolOcc-BR.xsd) |
| 发布频率 | 每分钟一次；每个文件含**两个 30 秒时段** |
| 存档 | **2021 年 6 月**起。每天的快照数随月份变化，约 530–1,430 份（例如 2025 年 8 月 5 日有 946 份） |
| 大小 | 每个文件约 710 kB；每天解压后约 670 MB，压缩后约 31 MB |
| 探测器数量 | 42（2021 年 7 月）、554（2021 年 12 月）、约 680（2023 年）、770（2025 年） |

### 结构

```xml
<raw_speed_volume_list>
  <date>2025-08-05</date>
  <periods>
    <period>
      <period_from>07:53:00</period_from><period_to>07:53:30</period_to>
      <detectors>
        <detector>
          <detector_id>AID01101</detector_id>
          <direction>South East</direction>
          <lanes>
            <lane>
              <lane_id>Middle Lane</lane_id>
              <speed>43</speed><occupancy>1</occupancy><volume>2</volume>
              <s.d.>5.7</s.d.><valid>Y</valid>
            </lane>
            ... 每条车道一个 <lane> ...
          </lanes>
        </detector>
        ... 约 770 个探测器 ...
      </detectors>
    </period>
    <period> ... 下一个 30 秒 ... </period>
  </periods>
</raw_speed_volume_list>
```

一条读数 = 一个探测器的一条车道在一个 30 秒时段内的数据。每个文件约 4,200 条读数。

### 字段

| 层级 | 字段 | 类型 | 单位 | 官方说明（XSD 原文） | 含义与实测取值 |
|-------|-------|------|------|----------------------------|-----------------------------|
| 文件 | `date` | 日期 | – | Date of the data | 测量日期。**00:00 那个时段的日期是错的**（见下方数据问题） |
| 时段 | `period_from` | 时间 | – | Timestamp of data period starts | 30 秒时段的开始时间，`HH:MM:00` 或 `HH:MM:30` |
| 时段 | `period_to` | 时间 | – | Timestamp of data period ends | 永远是 `period_from` + 30 秒（冗余字段） |
| 探测器 | `detector_id` | 字符串 | – | Reference ID for AID | 例如 `AID01101`、`TDS90070`、`TDSIEC10001`。对应 S2 的 `AID_ID_Number` |
| 探测器 | `direction` | 字符串 | – | Direction of AID | 例如 `South East`；取值是 S2 `Direction` 的 8 种，另有带尾部空格的 `North ` / `South `（各 3 个探测器）。同一探测器在一个月内方向不变。**不一定等于 S2 的 `Direction`**（见数据问题） |
| 车道 | `lane_id` | 字符串 | – | Reference ID for Lane of AID | 7 种：`Fast Lane` 快线（37%）、`Slow Lane` 慢线（35%）、`Middle Lane` 中线（20%），以及宽路上的 `Middle Lane 1`–`4` |
| 车道 | `speed` | 整数 | km/h | Average speed of lane | 平均车速。0–300，中位数 70。**`volume = 0` 时是填充值**（见下方数据问题） |
| 车道 | `occupancy` | 整数 | % | Occupancy of lane | 占用率：时段内有车压在探测器上的时间比例。0–100；37% 的读数是 0；另有 `-1` |
| 车道 | `volume` | 整数 | 辆/30 秒 | – | 车流量。0–61；27.7% 的读数是 0 |
| 车道 | `s.d.` | 小数 | km/h | – | 车速标准差；55% 是 0（没有车或只有一辆车）。**约 2021 年 11 月 18 日之前没有这个字段** |
| 车道 | `valid` | `Y`/`N` | – | Data validity：Detector Online `Y`，Detector Offline `N`（数据字典，2022 年） | 探测器在线 / 离线；0.5% 的读数为 `N`。`N` 的读数数值看起来都正常，只能靠这个标记识别 |

### 数据问题（实测）

| 问题 | 证据 | 影响 |
|-------|----------|-------------|
| 存档时间 ≠ 测量时间 | 08:01 存档的文件里是 07:53:00–07:54:00 的数据（延迟约 5–10 分钟） | 用 `period_from` 定时间，不能用文件名 |
| 时段缺失 | 2025 年 8 月 5 日每天 2,880 个时段只有 1,730 个（约 40% 缺失）。检查过的三个月里，缺失比例为 27.0%（2024-05）、46.6%（2025-07）、41.0%（2025-08）；最长的连续缺失是 35 分钟（2024-05-30），2025 年最多 10 分钟。每个不同的文件都正好有两个时段，所以缺的时段就是存档没有抓取的那些分钟 | 缺失表现为**这一行不存在**，而不是 NA |
| 相同副本 | 存档经常在两个或更多抓取时间存下同一个文件（例如 2025 年 8 月 5 日的 00:07 和 00:10）：2024-05 在 32,718 个成员中有 113 个多余副本，2025-07 为 26,101 个中 2,261 个，2025-08 为 28,445 个中 2,096 个。同一个成员名也会出现两次（三个月分别 30 / 6 / 43 个名字），内容总是完全相同 | 每组相同文件只读一份（`src.clean.manifest`）；文件名保留全部抓取时间 |
| 不同文件之间没有重叠 | 把相同副本归组后，每个 30 秒时段只出现在一个文件里（三个月都是如此），下面的截断文件除外。2025 年 8 月 5 日看到的约 9% 重复行来自相同副本，而不是文件互相重叠 | 不需要按（时间，探测器，车道）去重 |
| 午夜日期错误 | 00:00 那个时段带的是**前一天**的 `<date>`：三个月里含 00:00:00 和 00:00:30 的 83 个文件（抓取时间 00:06–00:10）全部写的是前一天 | 用存档时间修正日期 |
| 截断文件 | 少数文件在中途被截断：三个月里有 3 个（抓取于 2025-07-17 14:18、2025-07-29 10:28、2025-08-11 02:00）。每个都正好断在 393,216 或 196,608 字节（384 / 192 KiB），并且和相隔 1–3 分钟抓取的一个完整文件的开头逐字节相同 | 跳过这些文件 |
| 同一车道出现两次 | TDS90026 在 2025-07 和 2025-08 几乎每个文件里（49,590 个）都列出两条叫 `Middle Lane` 的车道（方向 `West`），数值不同。AID02215 在一个时段（2024-05-30 08:25:00）把 `Fast Lane` 和 `Slow Lane` 各列了两次 | 靠 `lane_id` 分不开这两条车道；L1 用 `lane_position` 记下每条车道在文件里的位置。TDS90026 已决定，见 [cleaning.md](cleaning.md) D4；AID02215 同一车道的两次读数取平均，见 D5 |
| 方向缺失 | AID09115、AID09116、AID90008、AID90009（沙田大埔公路上的四个新探测器）在 2025-07-25 10:34:30 之前的每个文件里都没有 `<direction>`（268,072 条读数；AID09115 从 2025-07 打包文件一开始就这样，另外三个从 07-03 起）。从 10:36:00 起有了：`East`、`East`、`West`、`West`。S2 从 2025-10 版本才列出这四个探测器，方向相同。S1 其他字段从来没有缺失或为空，所有数字、日期和时间格式都正确 | 取自之后的 S1 文件，见 [cleaning.md](cleaning.md) D16 |
| 方向与 S2 不同 | 对照 S2 2024-02 和 2025-10 两个版本（结果相同），`direction` 与 `Direction` 不同的探测器：2024-05 有 139 个，2025-07 / 2025-08 各 142 个。其中 123–126 个差 45°（例如 AID04107 `North East`，S2 为 `East`），8 个差 90°，1 个差 135°，1 个差 180°（AID10120 `North East`，S2 为 `South West`，"Shenzhen Bay Bridge - Northbound"）；6 个只差尾部空格（AID05114/5115/5117 `North `，AID05210/5221/5222 `South `）。见 `data/interim/checks/versions_directions.csv` | 分析用 S1，见 [cleaning.md](cleaning.md) D1 |
| 结构变化 | `<s.d.>` 从约 2021 年 11 月 18 日起才出现（数据字典版本 `20211118`） | 更早的数据没有 `sd` |
| 车速填充值 | `volume = 0` 时，`speed` 是 70 / 80 / 100 / 50 / 110（即限速），且 99.9% 的情况下 `s.d.` = 0 | 不是测量值 |
| 自相矛盾 | `speed = 0` 但 `volume > 0`：5,991 条；`occupancy = -1`：60 条 | 需要清洗规则 |
| 超出范围 | `speed > 130`：15,711 条（0.4%），大多是快线上的 131–136；最大值 300 | 需要清洗规则 |
| 探测器卡住，还是车真的停了？ | `occupancy = 100`：1,533 条，其中 1,415 条车速和车流都是 0。TDSLTR20004 在 2025 年 8 月 5 日 06:34 到 15:26 一直是 100%，正值黑雨 | 需要判断：探测器故障，还是道路水浸 |
| 只报告了部分时间 | AID01133 在 2025 年 8 月 5 日 20:45 之后才有数据（219 个时段） | 要看每个探测器各自的覆盖率 |

三个月（2024-05、2025-07、2025-08；3.329 亿条读数）的数字来自 `python -m src.clean.manifest`、
`src.clean.s1_periods` 和 `src.clean.s1_rows`，结果表在 `data/interim/checks/`。

---

## S2. 交通探测器位置（`traffic_speed_volume_occ_info.csv`）

| | |
|---|---|
| 网址 | `https://static.data.gov.hk/td/traffic-data-strategic-major-roads/info/traffic_speed_volume_occ_info.csv` |
| 格式 | CSV，带 BOM 的 UTF-8，807 行 × 11 列（2026-04 版本），一行一个探测器 |
| 历史 | 硬盘上有 8 个存档版本：2021-08、2021-09、2021-11、2021-12、2022-03（700 行）、2024-02（786 行）、2025-10（790 行）、2026-04（807 行）。分析哪个时间，就用当时生效的版本 |

| 字段 | 类型 | 说明 | 实测 |
|-------|------|-------------|----------|
| `AID_ID_Number` | 字符串 | 探测器编号；对应 S1 的 `detector_id` | 807 个，互不重复，没有 NA。S1 中出现的探测器全部能在这里找到；有 35 个列出的探测器在 2025 年 8 月 5 日没有数据 |
| `District` | 字符串 | 所在区（共 18 区） | 有 19 种写法：`Central & Western`（13 个）**和** `Central and Western`（1 个）。最多的是元朗 131 个、沙田 105 个 |
| `Road_EN`、`Road_TC`、`Road_SC` | 字符串 | 位置描述（英文、繁体、简体）：道路、地标、方向 | 97% 末尾有**多余的空格**。有两个名字各被两个探测器共用（AID04108/AID04121、AID04109/AID04122，相距约 30 米），所以关联时必须用编号，不能用名字 |
| `Easting`、`Northing` | 整数 | 香港 1980 方格网坐标 | 单位：米 |
| `Latitude`、`Longitude` | 小数 | WGS84 经纬度 | 北纬 22.25–22.51，东经 113.94–114.27 |
| `Direction` | 字符串 | "Direction of the detector"（数据字典原文；S1 `direction` 的说明相同） | 8 种：`West` 127、`North West` 117、`South East` 114、`East` 108、`North East` 105、`South` 85、`South West` 79、`North` 72 |
| `Rotation` | 整数 | "Direction of the detector in degree"（数据字典原文；字典写的类型是 string） | 0–355 |

**已检查全部 8 个版本**（`src.clean.versions_parse` → `data/interim/l1/s2/<版本>.parquet`，
`src.clean.versions_checks` → `data/interim/checks/versions_*.csv`）：

| 检查 | 结果 |
|-------|--------|
| 文件 | 每个版本都是带 BOM 的 UTF-8、逗号分隔、CRLF，11 列相同；每行 11 个字段；没有空值。实时副本（`data/raw/td/traffic_speed_volume_occ_info.csv`）与 2026-04 版本逐字节相同 |
| 取值 | `AID_ID_Number` 在每个版本内互不重复。`Easting`、`Northing`、`Rotation` 都是整数，`Latitude`、`Longitude` 都是小数 |
| 空格 | `Road_EN` 末尾有空格（开头从来没有）：2021-08 至 2021-11 和 2024-02 每一行都有；2021-12 为 614 行中 582 行，2022-03 为 700 行中 647 行，2025-10 为 790 行中 786 行，2026-04 为 807 行中 786 行——后来新增的探测器没有。`Road_TC`、`Road_SC` 首尾有空格的行少 4–7 行。`Direction` 在 2021-11 至 2022-03 有带尾部空格的 `South `（TDS30004、TDS30005；2022-03 还有 TDS30002） |
| 拼写 | 只在 2022-03 出现的 `District`：`Yeun Long`（21 行）、`Island`（2 行）、`Kwai Chung`（1 行）。从 2024-02 起 `Central and Western`（TDSIEC10001）与 `Central & Western` 并存 |
| 带斜杠的编号 | 只在 2022-03：54 个编号带斜杠（`TDS/IEC/20001`）；2024-02 里是同样 54 个去掉斜杠的编号（`TDSIEC20001`），除尾部空格外道路名相同，53 个坐标相同。三个月的 S1 里没有带斜杠的编号 |
| 变化 | 2021-08 → 2021-09 → 2021-11 → 2021-12 → 2022-03：只有新增（79、147、36、86 个）以及 2、13 行改动。2022-03 → 2024-02：新增 141 个（其中 54 个是上面改名的编号），删除 55 个，改动 231 行（`Road_EN` 177 行，其中 100 行只差尾部空格；`Rotation` 26；`Direction` 20；`Latitude`/`Longitude` 17；`District` 16）。2024-02 → 2025-10：新增 4 个（AID09115、AID09116、AID90008、AID90009）。2025-10 → 2026-04：新增 17 个（AID09301 .. AID09409）。没有其他改动 |
| 对照 S1 | S1 2024-05 的探测器都在 2024-02 里；2025-10 新增的 4 个探测器在 S1 2025-07 / 2025-08 已有数据，所以对这两个月 2024-02 缺这 4 个。没有哪个 S1 探测器在所有版本里都找不到。`Direction` 与 S1 `direction` 不同的探测器有 139–142 个（见 S1 数据问题） |

---

## S3. 现时天气报告（`CurrentWeather.xml`）

| | |
|---|---|
| 数据集 | [现时天气报告](https://data.gov.hk/en-data/dataset/hk-hko-rss-current-weather-report) |
| 实时网址 | `https://rss.weather.gov.hk/rss/CurrentWeather.xml` |
| 格式 | RSS 2.0；内容是 `<description><![CDATA[ ... ]]>` 里的一段 **HTML 自由文字** |
| 发布频率 | 每小时一份公告；2021 年 6 月起每天存档约 24 份 |
| 大小 | 每个文件约 2 kB |

### 结构

| 元素 | 内容 | 例子 |
|---------|---------|---------|
| `item/title` | 公告发布时间（香港时间） | `Bulletin updated at 08:02 HKT 05/08/2025` |
| `item/pubDate` | 同一时刻，但用 **GMT（格林尼治时间）** | `Tue, 05 Aug 2025 00:02:00 GMT` |
| `item/category` | 天气类别代码 | `R` |
| `description` | 观测时刻、天文台气温和湿度 | `At 8 a.m. at the Hong Kong Observatory: Air temperature: 25 degrees Celsius; Relative Humidity: 95 per cent` |
| `description` | 正在生效的警告 | `The Black Rainstorm Warning Signal has been issued.` |
| `description` | 约 25 个气象站的气温 | `King's Park 24 degrees; ...` |
| **`description`** | **各区过去一小时雨量** | `Between 6:45 and 7:45 a.m., lightning was detected over all regions. The rainfall recorded in various regions were: Southern District 27 to 60 mm; Wan Chai 24 to 38 mm; Kwun Tong 1 mm; ...` |

我们用的是雨量那一句，它的格式在 2021 到 2025 年的样本中完全一致。
- 每一项的格式是 `<区名> <最小值> to <最大值> mm`；区内所有雨量站读数相同时，写成 `<区名> <数值> mm`。
  最小值和最大值是该区各雨量站读数的最小和最大。
- **没下雨的区不会列出。** 如果所有区都没下雨，**整句都不会出现**。
  这一点已用 S8 核对过：没有这句话的那些天，天文台逐日雨量都是 0.0 毫米。
- 统计时段写在句子里，在 HH:45 结束，**不是**报告开头 "At 8 a.m." 的那个整点。
  时段可能跨越午夜或中午，例如 `Between 11:45 p.m. and 0:45 a.m.`、`Between 11:45 a.m. and 12:45 p.m.`。
- 区名用的是天文台的写法：`Southern District`、`Eastern District`、`Islands District`、
  `North District`、`Central & Western District`。其余 13 个区的写法和 S2 相同。
- 公告通常在时段结束后约 17 分钟发布，偶尔更晚（例如 01:46）。
  存档可能在公告发布后最多一小时才抓到它：20:02 存档的文件里是 19:02 的公告。

文件里这句话后面其实是一个 HTML 表格，每个区一行：

```html
Between 6:45 and 7:45 a.m., lightning was detected over all regions. The rainfall recorded in various regions were:<br/><br/>
<table border="0" cellspacing="0" cellpadding="0">
  <tr><td>Islands District</td><td width="100" align="right">7 to 50&nbsp;mm;</td></tr>
  ...
  <tr><td>Tuen Mun</td><td width="100" align="right">1 to 13&nbsp;mm.</td></tr>
</table>
```

没有闪电时，句子写作 `Between 6:45 and 7:45 a.m., the rainfall recorded in various regions were:`。
闪电部分写的是地区（`over all regions`、`within Lantau, New Territories East, Hong Kong and Kowloon` 等）。

**在 2024-05、2025-07、2025-08 上的检查**（`src.clean.s3_parse`、`src.clean.s3_checks`；2,231 份公告，6,818 行雨量）：

| 检查 | 结果 |
|-------|--------|
| 结构 | 每个文件都只有一个 `<item>`，包含 `author`、`guid`、`pubDate`、`title`、`category`、`link`、`description`；没有缺失或为空的。`category` 总是 `R`。每个雨量句子都是上面两种写法之一，每行都是 `<区名> <数> to <数> mm` 或 `<区名> <数> mm` |
| 时间 | `title`、`pubDate`（+8 小时）和 `guid` 里的时间总是一致。2,215 份在 HH:02 更新；另有 HH:06（12 份）、:04（2 份）、:00 和 :11（各 1 份，都在 2025-07-18）。抓取时间在更新后 0–63 分钟，中位数 4–5 分钟 |
| 小时 | 每个小时都有公告，除了 2025-07-18 18 时（18:06 抓到的仍是 17:11 的公告）、2025-08-18 23 时（23:05 抓到的文件又是 22:02 的公告，见下）和 2025-08-23 12 时（11:05 到 13:05 之间没有抓取任何文件） |
| 同一份公告出现两次 | 2025-08-18 22:02 的公告在两个文件里；两份 description 只有天气图标不同（`pic63.png` → `pic64.png`） |
| 雨量时段 | 总是 HH:45 到 HH:45，60 分钟，在更新前 10–29 分钟结束（有一份是 75 分钟：2025-07-18 17:00 的公告沿用了 16:02 公告的时段，数值也相同） |
| 区 | 18 个区名，天文台写法（见上）；同一份公告里没有重复的区；`low` ≤ `high`；只有一个数值（没有 `high`）的有 218 行。812 份公告有雨量，其中 129 份 18 个区都有雨 |

---

## S4. 暴雨警告信号（`rstorm.dat`）

| | |
|---|---|
| 网页 | [暴雨警告信号数据库](https://www.hko.gov.hk/en/wxinfo/climat/warndb/warndb3.shtml) |
| 数据文件 | `https://www.hko.gov.hk/dps/wxinfo/climat/warndb/rstorm.dat`（网页背后实际读取的文件） |
| 格式 | 制表符分隔，**没有表头**，一行一个信号；1998 年 4 月 12 日至今共 974 个信号 |

例子：`R	2026	8	27	5	5	2026	8	27	9	20	04	15`，表示红雨，2026 年 8 月 27 日 05:05 至 09:20，持续 4 小时 15 分钟。

| 列 | 说明 | 实测 |
|--------|-------------|----------|
| 1 | 颜色：`A` 黄、`R` 红、`B` 黑 | 黄 778、红 161、黑 35 |
| 2–6 | 开始时间：年、月、日、时、分 | – |
| 7–11 | 结束时间：年、月、日、时、分 | 午夜可能写成 **`24:00`**（2 例） |
| 12–13 | 持续时间：时、分 | 10 分钟至 17 小时 25 分钟 |

`UUUU` 这一行标记"之后的记录是临时数据"。它目前在文件最后一行，所以没有临时记录。
警告升级（黄 → 红 → 黑）时，前一个信号结束的那一分钟正是下一个开始的时间；
我们把这样连在一起的信号合并成一次**暴雨事件**。2022–2025 年按事件最高级别统计：

| 年份 | 黄 | 红 | 黑 |
|------|-------|-----|-------|
| 2022 | 19 | 2 | 0 |
| 2023 | 23 | 5 | 2 |
| 2024 | 37 | 4 | 0 |
| 2025 | 24 | 6 | 4 |

**L1**（`src.clean.signals_parse`）：`data/interim/l1/s4/rstorm.parquet`，一行对应文件的一行：`line`（行号）、
上表的 13 列（列名 `colour`、`start_year` … `duration_minutes`）、`trailing_tabs`（行末多出的制表符个数）；值是原文字符串。

| 检查（`src.clean.structure`） | 结果 |
|-------|--------|
| 行 | 975 行：974 个信号，然后是 `UUUU`（第 975 行）。所有值都符合预设格式：颜色 `A` / `R` / `B`，年份 4 位数字，其他字段 1–2 位数字 |
| 行末制表符 | 第 1–28 行（1998 年）末尾多一个制表符，即多出一个空的第 14 个字段 |

---

## S5. 热带气旋警告信号（`tc.dat`）

| | |
|---|---|
| 网页 | [热带气旋警告信号数据库](https://www.hko.gov.hk/en/wxinfo/climat/warndb/warndb1.shtml) |
| 数据文件 | `https://www.hko.gov.hk/dps/wxinfo/climat/warndb/tc.dat` |
| 格式 | 制表符分隔，**没有表头**；1946 年至今共 2,512 行（1,262 个热带气旋信号 + 1,250 行其他记录），最后一行是 `UUUU`。网站提供的是带 BOM 的 UTF-8；`src.download warnings` 保存时去掉了 BOM |

例子：`202603	SuperT	SAUDEL	1	X	1810	31	8	2026	X	010	4	9	2026	X	7800`。

| 列 | 说明 | 实测 |
|--------|-------------|----------|
| 1 | 热带气旋编号（年份 + 序号） | 483 个热带气旋 |
| 2 | 强度：`TD` 热带低气压、`TS` 热带风暴、`STS` 强烈热带风暴、`T` 台风、`ST` 强台风、`SuperT` 超强台风；也有 `TST`、`TSupT`、`TD/TD` 这类组合代码（官方没有说明）。**`MSN` 行不是热带气旋信号**（1,250 行，已跳过） | `T` 394、`STS` 231、`TSupT` 178、`TS` 177、`TST` 113、`SuperT` 71、`TD` 56、`ST` 41 |
| 3 | 名字；`NIL` 表示没有名字 | 109 个没有名字 |
| 4 | 信号：1、3、8、9、10 号 | 1 号 538、3 号 428、8 号 242、9 号 35、10 号 19 |
| 5 | 8 号信号的方向（`NE`/`NW`/`SE`/`SW`）；其他信号为 `X`；部分旧记录为 `*`；`MSN` 行是罗盘方位 | 见下面的检查 |
| 6 | 开始时间 `HHMM`（省略了开头的 0：`10` = 00:10；`2400` = 午夜） | – |
| 7–9 | 开始日、月、年 | – |
| 10 | 标记 `X` / `S`；天文台数据库网页明确说明 `S` 表示夏令时间 HKT + 1 小时，转为 HKT 时该端点减 1 小时 | `S` 只出现在旧记录；已核对本地官方网页 `hko/data-dictionary/hko-webpage-warndb1.shtml.html` 的 `remarks3` |
| 11 | 结束时间 `HHMM` | – |
| 12–14 | 结束日、月、年 | – |
| 15 | 标记，同第 10 列 | – |
| 16 | 持续时间 `HHHMM`（`7800` = 78 小时 00 分钟） | – |

**L1**（`src.clean.signals_parse`）：`data/interim/l1/s5/tc.parquet`，一行对应文件的一行：`line`、上表的 16 列
（列名 `cyclone`、`intensity`、`name`、`signal`、`direction`、`start_time` … `duration`）、`trailing_tabs`；值是原文字符串，没有去空格。

| 检查（`src.clean.structure`） | 结果 |
|-------|--------|
| `MSN` 行 | 1,250 行，`cyclone` 和 `signal` 都是 `0`。其中 1,116 行的 `direction` 是罗盘方位：`E` 659、`N` 426、`ENE` 14、`S` 10、`NNE` 5、`SSW` 1、`SSE` 1；其余 134 行是 `NE` / `NW` / `SE` / `SW` / `X` 之一 |
| 方向 `*` | 24 个，全部在热带气旋行里（`TS` 10、`TD` 7、`TSupT` 3、`T` 2、`TST` 2） |
| 名字 | 20 个带连字符（例如 `KAI-TAK`、`MA-ON`、`NOCK-TEN`）。第 2290 行：强度 `TD/TD`，名字 `no name(E)(5-6Jul2021)/ no name(W)(5-8Jul2021)`，两个无名热带低气压写在同一条记录里 |
| 值末尾的空格 | 第 1695–1702 行（2005 年，`MSN` 行）：日 `3 `、`4 `；时间 `915 `、`445 `；持续时间 `900 `、`550 `、`200 ` |
| 行末制表符 | 第 1681、1732 行末尾多一个制表符，第 1733 行多两个 |
| 其他 | 所有值都符合预设格式：时间 1–4 位数字，日、月 1–2 位，年 4 位，标记 `X` / `S`，持续时间 1–5 位数字 |

---

## S6. 公众假期（`en.json`）

| | |
|---|---|
| 数据集 | [香港公众假期](https://data.gov.hk/en-data/dataset/hk-dpo-statistic-cal) |
| 实时网址 | `https://www.1823.gov.hk/common/ical/en.json`（另有 `tc.json`、`sc.json`） |
| 格式 | iCalendar 风格的 JSON，带 BOM 的 UTF-8 |
| 覆盖 | **每个文件只覆盖三年**（当前的实时文件是 2025–2027）。2019 年以来存档的 10 个版本合起来覆盖 2018–2027 |
| 硬盘上 | 存档的 10 个版本：`www.1823.gov.hk/common/ical/en.json/bundle/<YYYYMMDD>.zip`，2019-07 至 2026-05，每个里面一个 `<YYYYMMDD-HHMM>-en.json`。`calendar/public_holidays.csv` 是把它们合并后的结果（加工过的） |

结构：`vcalendar[0].vevent[]`，每个假期一个对象：

| 字段 | 说明 | 例子 |
|-------|-------------|---------|
| `dtstart` | `[日期, {"value": "DATE"}]`，假期日期 | `["20250101", {"value": "DATE"}]` |
| `dtend` | 下一天（不包含） | `["20250102", ...]` |
| `summary` | 假期名称 | `The first day of January` |
| `uid` | `YYYYMMDD@1823.gov.hk` | – |
| `dtstamp`、`transp` | 日历元数据 | 不使用 |

实测：2018–2027 每年都是 17 个假期；170 个中有 29 个落在周末。
同一个假期在不同版本中写法不同（例如 "Lunar New Year’s Day" 的撇号有弯、直两种），所以一共有 30 种名称。**使用时只看日期，不看名称。**

**L1**（`src.clean.s6_parse`）：`data/interim/l1/s6/en.parquet`，所有版本的每个假期一行（510 = 10 × 51）：
`bundle`、`member`、`position`、日历的 6 个属性、假期的各属性（原文）；`dtstart` 和 `dtend` 拆成值和
`dtstart_params` / `dtend_params`（JSON 文本）。其他属性如果不是纯文本，程序会报错。

| 检查（`src.clean.structure`） | 结果 |
|-------|--------|
| 每个版本 | 一个日历（`prodid`、`version` `2.0`、`calscale` `GREGORIAN`、`x-wr-timezone` `Asia/Hong_Kong`、`x-wr-calname`、`x-wr-caldesc`），51 个假期。`dtstart` / `dtend` 都是 `[8 位数字, {"value": "DATE"}]`；`transp` 都是 `TRANSPARENT`；`uid` 都是 `<日期>@1823.gov.hk`；`summary` 两端都没有空格 |
| 版本之间的差别 | `dtstamp`：只有 2025-05 和 2026-05 有（例如 `20250506T032740Z`）。`prodid` 有 4 种写法：`-//1823, Efficiency Office, HKSARG//…`（2019-07、2019-10）、`-//1823 Call Centre, Efficiency Office, HKSARG//…`（2020-06 至 2024-05）、`-//1823 Call Centre, HKSARG//…`（2025-03）、`-//1823 Contact Centre, HKSARG//…`（2025-05、2026-05） |

---

## S8. 逐日总雨量（`daily_HKO_RF_ALL.csv`）

| | |
|---|---|
| 数据集 | [逐日总雨量](https://data.gov.hk/en-data/dataset/hk-hko-rss-daily-total-rainfall) |
| 网址 | `https://data.weather.gov.hk/cis/csvfile/HKO/ALL/daily_HKO_RF_ALL.csv`（`src.download static` 用的） |
| 数据集网址 | 数据集列出的是 `https://data.weather.gov.hk/weatherAPI/cis/csvfile/HKO/ALL/daily_HKO_RF_ALL.csv`。只有这个网址在历史存档中（2024–2025 年月度打包 24 个）；上面那个网址没有存档版本 |
| 格式 | CSV，带 BOM 的 UTF-8：2 行标题、1 行中英文表头、数据，最后是几行注释 |
| 覆盖 | 天文台总部，1884 年至今逐日（49,492 天） |

| 列 | 说明 | 实测 |
|--------|-------------|----------|
| `年/Year`、`月/Month`、`日/Day` | 日期 | – |
| `數值/Value` | 当日雨量（毫米），**是文字** | `0.0` 22,756 天；**`Trace`** 6,926 天（微量，少于 0.05 毫米）；**`***`** 1 天（没有数据） |
| `數據完整性/data Completeness` | `C` 完整，`#` 不完整 | 除 `***` 那天为空外，全部是 `C` |

直接把 `Value` 转成数字，`Trace` 会变成 NaN，但它应该当作约等于 0。
2022–2025 年有 238 天是 `Trace`，没有 `***`。

**L1**（`src.clean.s8_parse`）：`data/interim/l1/s8/daily_HKO_RF_ALL.parquet`，一天一行：`line` 和表头的 5 列（列名照表头原文）；
值是原文字符串。2 行标题、表头、数据后面的空行和 4 行图例（`*** 沒有數據/unavailable`、`# 數據不完整/data incomplete`、
`微量表示少於 0.05 毫米/Trace means rainfall less than 0.05 mm`、`C 數據完整/data Complete`）不存进表里，而是逐字核对：有任何变化都会报错。

| 检查（`src.clean.structure`） | 结果 |
|-------|--------|
| 天数 | 49,492 天，1884-03-01 至 2026-08-31；年 4 位数字，月、日 1–2 位 |
| `數值/Value` | 42,565 个一位小数的数字；`Trace` 6,926 个（第一次在 1884-12-06，第 284 行）；`***` 1 个：第 5847 行，**1900-02-29，这一天并不存在**（1900 年不是闰年） |
| `數據完整性/data Completeness` | 除第 5847 行为空外，全部是 `C` |

---

## 可选来源

2024–2025 年已下载（见"数据清单"）。已解析成 L1（`data/interim/l1/`）并检查了 2024-05、2025-07、2025-08 的：S9、S11、S13、S7、S12（这三个月里的 4 个版本）；S10 和 S14 检查了全部版本。除特别说明外，这里的"实测"数字来自一个月度打包文件（2025-08）；"检查"行给出的是三个月的数字。

### S9. 智能灯柱探测器读数（`rawSpeedVol_SLP-all.xml`）

| | |
|---|---|
| 数据集 | [智能灯柱上的交通探测器收集的交通数据](https://data.gov.hk/en-data/dataset/hk-td-tis_33-traffic-data-traffic-detectors-installed-at-smart-lampposts) |
| 实时网址 | `https://resource.data.one.gov.hk/td/traffic-detectors/rawSpeedVol_SLP-all.xml` |
| 格式 | **与 S1 相同**：根元素、结构定义（`SpeedVolOcc-BR.xsd`）、字段和编码都一样（数据字典 20231228） |
| 实测 | 2025-08 有 28,465 份快照（每天最多 948 份），每月解压后 0.34 GB；17 个探测器有数据（`AID20011` 至 `AID20060`，抽查 57 份快照），S10 列出 20 个 |
| 检查（2024-05、2025-07、2025-08；550 万条读数） | 文件规律与 S1 相同：有相同副本（多余副本 142 / 2,260 / 2,028 个），每个文件两个时段，每个时段只在一个不同的文件里，时段缺失 26.9 / 46.3 / 40.8%（最长连续缺失 42、15、9 分钟）。没有截断文件。探测器 20、18、17 个（都在 S10 里）；每个探测器的方向固定；车道只有 `Fast`、`Middle`、`Slow Lane`。没有缺失或为空的字段，所有值格式正确。`valid = N`：9,162 / 84 / 36 条 |
| 同一车道出现两次 | 有 49 个文件里，某个探测器把一条车道列了两次，通常紧挨着（622 个键：2024-05 有 568 个，2025-07 的一个文件有 26 个，2025-08 的一个文件有 28 个）。615 个键两次读数完全相同；7 个不同（AID20031 2024-05-02 07:34:00，AID20022 05-16 08:02:00 和 05-17 17:55:30，AID20054 05-20 17:22:00） |

### S10. 智能灯柱探测器位置（`traffic_speed_volume_occ_info-slp.csv`）

| | |
|---|---|
| 网址 | `https://static.data.gov.hk/td/traffic-data-slp/info/traffic_speed_volume_occ_info-slp.csv` |
| 列 | 与 S2 相同的 11 列（`AID_ID_Number`、`District`、`Road_EN`、…、`Rotation`） |
| 版本 | 存档只有两个。**两者编码不同**：2023-12（13 行）是**带 BOM 的 UTF-16、制表符分隔**；2024-01（20 行）是带 BOM 的 UTF-8、逗号分隔。要按 BOM 判断编码，不能写死 |
| 实测 | 所在区：观塘、湾仔、油尖旺。`Road_EN` 末尾带方括号里的编号 |
| 已检查（两个版本；`src.clean.versions_parse`、`src.clean.versions_checks`） | 每行都有表头的 11 个字段；没有空值，没有首尾空格；编号不重复；坐标和 `Rotation` 格式正确。2024-01 文件末尾没有换行。2023-12 → 2024-01：新增 7 个（AID20054 .. AID20060），没有删除，**13 个的 `Direction` 全部改了**（例如 AID20051 `East` → `West`，其 `Road_EN` 写的是 "Westbound"），7 个改了 `Rotation`，1 个改了 `Road_EN`。2023-12 里每个 `Direction` 都与 `Road_EN` 中的 "…bound" 矛盾；2024-01 里没有矛盾。三个月的 S9 探测器都在 2024-01 里，而且 S9 的 `direction` 与其 `Direction` 全部一致 |

### S11. 路段车速（`irnAvgSpeed-all.xml`）

| | |
|---|---|
| 数据集 | [主要干道及道路交通数据](https://data.gov.hk/en-data/dataset/hk-td-sm_4-traffic-data-strategic-major-roads)，资源 "Traffic Speeds of Road Network Segments (Processed Data)" |
| 实时网址 | `https://resource.data.one.gov.hk/td/traffic-detectors/irnAvgSpeed-all.xml` |
| 结构 | `<segment_speed_list>`：`date`、`time`、`irn_version`，然后 `<segments>` 里每个 `<segment>` 有 `segment_id`、`speed`（小数，km/h，"current average speed"）、`valid`（`Y` 在线 / `N` 离线） |
| 实测 | 2025-08 有 21,414 份快照（相隔约 1–2 分钟），每月解压后 7.9 GB；每个文件 4,405 个路段，一份样本中 41 个 `valid = N`。17:02 存档的文件 `time` 是 16:55。`irn_version` 为 `20221210` |
| 关联 | `segment_id` 就是 S12 道路中心线的 `ROUTE_ID`。S11 2024-05 的路段全部在 2024-05-28 的 S12 版本里。2025-07 / 2025-08 分别有 9 / 10 个路段不在同月的 S12 版本（2025-07-30、2025-08-29）里，但在更早的版本里：56821、60813、62346、63794、63796、63797、8797 最后出现在 2024-06-05；261807 在 2025-04-28；105473 在 2025-06-26；59042 在 2025-07-30。S11 仍在报告这些路段（62346 和 63797 到 2025-08-06，其余整月）。这是在解析 S12 之前，临时读取每个 S12 版本 CENTERLINE 的 `ROUTE_ID` 得到的（S12 的 L1 只包含这三个月里的版本） |
| 已检查（2024-05、2025-07、2025-08；2.537 亿行路段读数） | `src.clean.s11_parse`、`src.clean.s11_checks`。去重后 21,619 / 17,415 / 18,674 个文件。3 个文件被截断（两个截在 64 KiB，一个只缺结尾的 `segment_speed_list>`），每个都是同一时间那个完整文件的字节前缀，已跳过。每个文件一个 `date`、`time`、`irn_version`；`irn_version` 全部是 `20221210`；每个 (`date`, `time`) 只在一个完整文件里出现。没有缺失或空值；`segment_id` 全是数字，`speed` 全是小数，`valid` 只有 `Y` / `N`；同一文件里没有重复路段 |
| 时间 | `time` 都是 HH:MM:00 且分钟为奇数（每 2 分钟一次），只有 2 个文件例外（2025-07-02 02:14、2025-08-01 22:16；下一个文件是 02:15 / 22:17）。每天 720 个奇数分钟时间点中，缺失：2024-05 共 704 个（3.2 %），2025-07 共 4,909 个（22.0 %），2025-08 共 3,651 个（16.4 %）。最长的空档：120 分钟（2025-08-23 19:25 → 21:25）、62 分钟（2025-08-31 01:47 → 02:49）、50 分钟（2024-05-30 19:59 → 20:49）；其余都 ≤ 18 分钟。文件在 `time` 之后 4–12 分钟被抓取（中位数 6） |
| 路段 | 2024-05-08 17:21 之前每个文件 4,376 个路段，之后 4,388 个（新增 12 个，282434 .. 282486）。2025-07-29 11:11 之前 4,413 个，之后 4,405 个（删除 8 个）。2025-08-06：4,405 → 4,404 → 4,403 → 4,391（分别在 15:55、16:05、16:11 之后删除）。三个月共 4,414 个路段编号 |
| 车速 | 0.0 – 121.0，一位小数。121.0 出现 2,843 次（每月 60–65 个路段），远多于紧挨着它的值（120.1 .. 120.9 每个 94–220 次）。`valid = Y` 且车速 0.0：76 / 145 / 360 行 |
| `valid = N` | 4.24 M / 0.91 M / 0.77 M 行（4.5 / 1.2 / 0.9 %）。此时车速总是 `50`、`70`、`80`、`100` 或 `110`，不带小数点，而且同一个路段在一个月内总是同一个值；39 / 29 / 27 个路段在每个文件里都是 `N`。`valid = Y` 但车速不带小数点：9,793 / 782 / 1,013 行，分布在 16 / 11 / 12 个当月从未出现 `N` 的路段上，同样每个路段只有其中一个值 |

### S14. 路段表（`speed_segments_info.csv`）

`https://static.data.gov.hk/td/traffic-data-strategic-major-roads/info/speed_segments_info.csv`，
4,255 行 × 2 列（2023-09）：`irn_id`（路段编号）和 `ucase(route)`（路段所属的**路线编号**；共 174 个，例如路线 `9` 有 423 个路段）。
没有坐标：几何在 S12。硬盘上有 6 个版本（2021-08 至 2023-09）。

**已检查全部 6 个版本**（`src.clean.versions_parse`、`src.clean.versions_checks`）：

| 检查 | 结果 |
|-------|--------|
| 文件 | 不带 BOM 的 UTF-8，逗号分隔；行尾 CRLF（2021-08、2022-03、2022-10）或 LF（2021-11、2022-02、2023-09）。每行 2 个字段；没有空值，没有首尾空格；路段编号全是数字，在每个版本内互不重复 |
| 表头 | **三种表头**：`Road Name,Segment ID`（2021-08：63 行，全是 `Route 8`）、`route,irn_id`（2021-11 至 2022-10）、`irn_id,ucase(route)`（2023-09；两列对调并改名）。`route`（2021-11 至 2022-10）的值本来就全是大写 |
| 行 | 63、2,684、3,719、3,831、4,135、4,255 行。每个版本都新增路段（2,621、1,039、112、334、120 个）；只删过 4 个（2022-02）和 30 个（2022-10）；2022-03 → 2022-10 有 277 个路段的 `route` 改了。2021-08 的 63 个路段都在 2021-11 里。2022-10 → 2023-09（表头不同，检查脚本不比较；手工拿 `route` 对 `ucase(route)`）：4,135 个路段全部保留，4,128 个路线不变，7 个改了（例如 163685 `SHENZHEN BAY BRIDGE` → `10`，276283 `UNNAMED ROAD` → `CASTLE PEAK ROAD - CHAU TAU`） |
| 对照 S11 | 最新版本（2023-09）缺少 S11 2024-05 / 2025-07 / 2025-08 路段中的 136 / 162 / 156 个；其中 135 / 161 / 155 个不在任何版本里（例如 104153、104169、104171）。没有比这三个月更晚的版本，所以这些路段在 S14 里没有路线 |

### S12. 第二代路网（`RdNet_IRNP.gdb.zip`）

| | |
|---|---|
| 数据集 | [道路网络（第二代）](https://data.gov.hk/en-data/dataset/hk-td-tis_15-road-network-v2) |
| 网址 | `https://static.data.gov.hk/td/road-network-v2/RdNet_IRNP.gdb.zip`：该数据集唯一进了历史存档的资源（各图层的 GML / KMZ 文件都没有存档） |
| 格式 | ZIP 里的 Esri File Geodatabase，在打包文件中名为 `<YYYYMMDD-HHMM>-RdNet_IRNP.gdb.zip`；每个版本约 17 MB，2024–2025 年共 34 个版本 |
| 图层 | 17 个：`CENTERLINE`、`INTERSECTION`、`SPEED_LIMIT`、`BUS_ONLY_LANE`、`TURN`、`ROUNDABOUT`、`TRAFFIC_FEATURES`、`PEDESTRIAN_ZONE`、`NSR`、`PERMIT`、`PROHIBITION`、`VEHICLE_RESTRICTION`、`RUN_IN_OUT`、`ONSTREETPARK`、`GISP_ON_STREET_PARKING`、`TUN_BRIDGE_TOLL`、`TUN_BRIDGE_TV_TOLL` |
| CENTERLINE | 35,837 条（2025-08）；列 `STREET_ENAME`、`STREET_CNAME`、`ELEVATION`、`ST_CODE`、`EXIT_NUM`、`ROUTE_NUM`、`REMARKS`、`ROUTE_ID`、`TRAVEL_DIRECTION`、`CRE_DATE`、`LAST_UPD_DATE_V`、`ALIAS_ENAME`、`ALIAS_CNAME`、`SHAPE_Length`；坐标系 EPSG:2326（香港 1980 方格网，与 S2 的 `Easting` / `Northing` 相同） |
| 读取 | `pyogrio`（conda base）会去掉 M 值并给出警告，而有 6 个图层带 M 值；它的非 Arrow 读法还会把曲线转成折线。所以 `src.clean.s12_parse` 的属性用 `pyogrio.raw.read_arrow` 读，几何用 GDAL 的 C 接口导出（见它的 docstring） |

**L1**（`src.clean.s12_parse`）：`data/interim/l1/s12/<图层>/<YYYYMM>.parquet`，打包文件里每个版本的每个要素一行：
`bundle`、`index`、`OBJECTID`、各属性（GDAL 给出的类型）、`SHAPE`（ISO WKB，保留 Z / M 和曲线）；
`data/interim/checks/s12_layers.csv`，每个版本的每个图层一行。这三个月里的版本：2024-05-28、2025-07-25、2025-07-30、2025-08-29。

| 检查（`src.clean.structure`） | 结果 |
|-------|--------|
| 图层 | 每个版本都有全部 17 个。14 个有几何，坐标系都是 EPSG:2326；`TUN_BRIDGE_TOLL`、`TUN_BRIDGE_TV_TOLL`、`GISP_ON_STREET_PARKING` 是没有几何的表 |
| M 值 | `VEHICLE_RESTRICTION`、`PROHIBITION`、`PERMIT`（带 M 的点）；`SPEED_LIMIT`、`PEDESTRIAN_ZONE`、`BUS_ONLY_LANE`（带 M 的多线） |
| 曲线 | 存成 MultiCurve，尽管图层类型写的是 MultiLineString（4 个版本合计）：`NSR` 2,094、`CENTERLINE` 1,664、`SPEED_LIMIT` 32（带 M）、`TURN` 20、`BUS_ONLY_LANE` 8（带 M） |
| 2024-05 → 2025 的字段变化 | `GISP_ON_STREET_PARKING`：新增 4 个字段（`OT_OPER_HR_DESC`、`OT_OPER_HR_DESC_CHI`、`OT_IRNP_REMARKS_ENG`、`OT_IRNP_REMARKS_CHI`），`X_COOR` / `Y_COOR` 从 int32 变成 double。`TRAFFIC_FEATURES`：`RD_ID_7` 至 `RD_ID_9` 从 double 变成 int32。`TUN_BRIDGE_TOLL`、`TUN_BRIDGE_TV_TOLL`：`LAST_UPDATED_DATE` 从字符串变成时间戳。几个月的数据要合在一起，得先处理这些差异 |
| 要素数 | 例如 `CENTERLINE` 35,141 / 35,760 / 35,775 / 35,837。`ONSTREETPARK` 和 `GISP_ON_STREET_PARKING` 在每个版本里要素数都相同（36,167 至 37,184） |

### S13. 特别交通消息（`trafficnews.xml`）

| | |
|---|---|
| 数据集 | [特别交通消息（第二代）](https://data.gov.hk/en-data/dataset/hk-td-tis_19-special-traffic-news-v2) |
| 实时网址 | `https://www.td.gov.hk/en/special_news/trafficnews.xml` |
| 结构 | `<list>` 里若干 `<message>`，字段见 XSD：`INCIDENT_NUMBER`、`INCIDENT_HEADING_EN/CN`、`INCIDENT_DETAIL_EN/CN`、`LOCATION_EN/CN`\*、`DISTRICT_EN/CN`\*、`DIRECTION_EN/CN`\*、`ANNOUNCEMENT_DATE`（`YYYY-MM-DDTHH:MM:SS`）、`INCIDENT_STATUS_EN/CN`（`NEW` / `UPDATED` / `CLOSED`）、`NEAR_LANDMARK_EN/CN`\*、`BETWEEN_LANDMARK_EN/CN`\*、`ID`、`CONTENT_EN/CN`、`LATITUDE`\*、`LONGITUDE`\*（\* 可选） |
| 快照 | 2024-05 / 2025-07 / 2025-08 分别抓取 2,837 / 3,104 / 3,388 次（每天都有；每天最多 166 次），去重后 1,737 / 2,020 / 2,151 个文件。XSD 允许一个列表，但**每个文件恰好只有一条 `<message>`**，所以归档看不到某一时刻所有仍有效的消息。抓取间隔不规则（同一天内最长间隔 460–536 分钟），两次抓取之间被替换掉的消息不在归档里 |

**已在 2024-05、2025-07、2025-08 上检查**（`src.clean.s13_parse`、`src.clean.s13_checks`；5,908 行消息，4,759 个不同 ID）：

| 检查 | 结果 |
|------|------|
| 结构 | 根元素 `<list>`，子元素 `<message>`，只有 XSD 里的元素，没有重复元素。2024-05 有 5 个文件（5 月 16 日、25 日）不是合法 XML：`Kowloonbay International Trade & Exhibition Centre` 里的 `&` 没有转义。解析时按 `&` 读入，这些文件列在 `data/interim/checks/s13_bare_ampersands.csv` |
| 缺失 / 空 | 没有元素缺失：可选字段都在，只是为空。`LATITUDE`、`LONGITUDE` 全部为空；`DISTRICT` 只有一行不为空（`Yau Tsim Mong`，2025-07）。另外为空的有：`DIRECTION` 324 / 505 / 557 行，`NEAR_LANDMARK` 383 / 520 / 535，`BETWEEN_LANDMARK` 1,686 / 1,953 / 2,132，`LOCATION` 84 / 89 / 118，`CONTENT` 一次（ID 118838，标题 `Highwind Incident`）。EN 和 CN 总是同时为空或同时不为空 |
| 格式 | `ANNOUNCEMENT_DATE` 全部是 `YYYY-MM-DDTHH:MM:SS`；`ID` 全部是整数 |
| 同一 ID 的多个版本 | 一个 ID 出现在 1 个文件（3,611 个 ID）、2 个（1,147）或 3 个（1）。ID 关闭时 `ANNOUNCEMENT_DATE` 不变：1,147 组 (ID, `ANNOUNCEMENT_DATE`) 出现在两个文件里，其中 1,144 组只有 `INCIDENT_STATUS` 变了。另外 3 组关闭时还改了一个字段：ID 119051 的 `DIRECTION` 从 `Chung Hom Kok Road` 变成空；ID 119481 的 `INCIDENT_DETAIL` 从 `Fallen Tree` 变成 `Tree trimming`；ID 120623 的 `LOCATION` 从空变成 `Special traffic arrangement may be implemented at Lok Ma Chau Control Point`。按时间排序，一个 ID 的状态只有这几种：`NEW`、`UPDATED`、`CLOSED`、`UPDATED > CLOSED`（359 / 376 / 401）、`NEW > CLOSED`（2 / 3 / 5）；`CLOSED` 之后不会再有别的状态 |
| 事件 | 事件每更新一次就换一个新 `ID`：一个 `INCIDENT_NUMBER` 有 1 / 2 / 3 / 4 / 5 个及以上 ID 的事件分别是 458 / 1,429 / 226 / 62 / 68 个 |
| ID 重复使用 | 2025-07-12/13 有两个 ID 各对应两个事件。ID 118305 是 IN-25-04136（Sai Yee Street 排队，07-12 21:40 公布）和 IN-25-04137（Lion Rock Tunnel 事故，07-13 07:59）。ID 118306 是 IN-25-04137，`CONTENT` 为 `DR Testing`（07-12 21:56），又是 IN-25-04097（Gascoigne Road，07-13 08:06）。IN-25-04136 还包括 Lung Cheung Road 的一宗事故（ID 118303、118304），IN-25-04137 还包括 Lion Rock Tunnel 事故 |
| 没出现过的 ID | 每月最小和最大 ID 之间，2024-05 有 513 个整数、2025-08 有 331 个整数从未出现。2025-07 的范围不能直接比较：2025-07-12 22:13 / 22:16 抓到了两条旧消息（ID 99753 公布于 2024-07-06，ID 116872 公布于 2025-06-20）。运输署是否连续编号不清楚 |
| 时间 | 从公布到第一次抓取：中位数 8 分钟；超过 60 分钟的有 27 / 65 / 70 条。两条消息在 `ANNOUNCEMENT_DATE` 之前就被抓到了：ID 96671（公布时间 2024-05-11 23:19，抓取时间 12:17；同一事件的上一个 ID 96668 公布于 11:19，下一个 ID 96685 公布于 15:36），以及 ID 120705（公布时间 2025-08-15 22:00，抓取时间 21:56；内容写着 "announces at 9:50 pm"） |

### N2. 自动气象站逐小时雨量（`hourlyRainfall.php`）

`https://data.weather.gov.hk/weatherAPI/opendata/hourlyRainfall.php?lang=en`：JSON，含 `obsTime`，
以及 36 个站各自的 `automaticWeatherStation`、`automaticWeatherStationID`、`value`、`unit`。
**它不在历史存档中**：对任何日期范围，API 都返回 `Not Found`。所以只能从现在开始实时采集。
这就是我们改为按区（S3）把雨量对应到道路的原因。

### S7. 格点雨量临近预报

`https://data.weather.gov.hk/weatherAPI/hko_data/F3/Gridded_rainfall_nowcast.csv`，约 2022 年 7 月起有存档，每天约 96 份（每 15 分钟）。
每份是 121 × 121 的网格（约 2 公里）× 4 个预报时效（+30 至 +120 分钟）= 58,564 行，
列为 `Updated Date and Time`、`Ending Date and Time`、`Latitude`、`Longitude`、`Half-hourly Nowcast Accumulated Rainfall (mm)`；时间格式为 `YYYYMMDDHHMM`。
它是基于雷达的**预报**，不是雨量站的实测值，最多只能用作更细空间尺度的敏感性检查。数据字典注明这是临时数据。

实测（2025-08）：网格范围北纬 21.328–23.487 度、东经 112.956–115.291 度（远大于香港）；
02:30 存档的文件更新时间是 02:12，结束时间为 02:42、03:12、03:42、04:12；每月解压后 8 GB。

**已在 2024-05、2025-07、2025-08 上检查**（`src.clean.s7_parse`、`src.clean.s7_checks`；8,910 个文件，已解析的 8,852 个文件共 5.184 亿行）：

| 检查 | 结果 |
|------|------|
| 抓取 | 在 :00、:15、:30、:45（少数晚 1–4 分钟）；29 / 25 / 29 天每天 96 次，其余日子 91–95 次（2024-05-24、05-30，2025-07-02、07-11、07-20（91）、07-23、07-28、07-31、08-04、08-05）。没有完全相同的副本 |
| 格式不完整，未解析 | 58 个文件（19 / 24 / 15）。44 个在最后一行完整数据之后还有东西：一个空行，或者另一个更长版本的结尾（`5.291,1.73`、`,21.328,115.291,0.00`；有一个是下一次更新 202507151012 的两行）。6 个文件内部有行被拼接在一起（`202405200824,202405201024,22.106,1405201024,22.106,114.104,2.86`）。8 个在 32 KiB 的整数倍处被截断（32 KiB .. 1,664 KiB），没有结尾换行。列在 `data/interim/checks/s7_files.csv`。其中只有一个文件的 `updated` 在已解析文件里也有：20250715-1030 和 20250715-1015 都是 202507151000，两者前 58,564 行有 515 个雨量值不同（差 −0.05 .. +0.01 mm）。其余 57 份预报不在 L1 里 |
| 已解析文件 | 8,852 个。每个 58,564 行 = 4 个结束时间（`updated` 之后 30、60、90、120 分钟）× 14,641 个格点（121 个纬度 × 121 个经度，北纬 21.328–23.487 度，东经 112.956–115.291 度），一个 `updated`，没有重复格点。没有 `updated` 出现在两个文件里。没有空值；`updated` / `ending` 为 12 位数字，经纬度 3 位小数，雨量 2 位小数，下面 3 个文件除外 |
| 有 5 个字段但已损坏的行 | 3 个已解析文件：20250723-0530（6 行，如 `updated` 为 `2025072230512`、经度 `114202`），20250815-1315（纬度 `21.60`、`22..825`），20250824-0830（经度 `114.1143`）。格式检查能发现它们，它们的格点集合也和其他所有文件不同。雨量值损坏但格式不变的情况无法发现 |
| 时间 | `updated` 在 :00、:12、:24、:36、:48（每 12 分钟一次）。归档里 :00、:12、:24 每月各约 736 次，:48 有 656–692 次，:36 只有 50 / 79 / 53 次。在 `updated` 之后 11–33 分钟抓取（中位数 18）。一天内相邻两个 `updated` 的最长间隔：24 分钟（65 天）、36（25 天）、48（3 天） |
| 雨量 | 80.8 / 84.7 / 82.1 % 的行为 `0.00`。最大值 583.39 mm（2024-05）、4,149.47（2025-07）、5,406.92（2025-08）。≥ 1,000 mm 的值：2024-05 没有，2025-07 有 649 行（58 个文件），2025-08 有 1,493 行（77 个文件），预报时效越长越多（2025-08，≥ 500 mm：+30 / 60 / 90 / 120 分钟分别 546 / 946 / 1,295 / 1,525 行） |
