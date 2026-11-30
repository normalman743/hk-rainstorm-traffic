"""Export exact L1 field statistics and dictionary descriptions to CSV.

Run with .venv/bin/python -m src.field_inventory. No source data is modified.
Dynamic sources: 202405, 202507, 202508. Versioned reference tables are kept
separate by version; S4/S5/S6/S8 retain their full L1 history, explicitly labelled.
Examples are JSON literals, so whitespace, empty strings and embedded newlines
are visible. Blank example cells mean fewer than five distinct non-NULL values.
Distinct counts use stored values (no trimming/coercion); NULL is excluded and
the empty string is included. S12 geometry examples show type, byte length and
SHA-256 instead of unmanageably long binary values; uniqueness uses full bytes.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

import duckdb

ROOT = Path(__file__).resolve().parents[1]
L1 = ROOT / 'data/interim/l1'
OUT = ROOT / 'data/interim/checks/three_month_field_inventory.csv'
MONTHS = ('202405', '202507', '202508')
ROAD_SPEC = ('data/raw/static.data.gov.hk/td/road-network-v2/RdNet_IRNP.gdb.zip/'
             'data-dictionary/20250327/20250327-rdnet_dataspec.zip')
LABELS = {
    's1': '交通探测器车道读数', 's2': '交通探测器位置',
    's3_bulletins': '现时天气报告公告', 's3_rain': '公告中提取的分区雨量',
    's4': '暴雨警告原文记录', 's5': '热带气旋警告原文记录',
    's6': '公众假期日历', 's7': '格点雨量临近预报', 's8': '天文台总部逐日雨量',
    's9': '智能灯柱车道读数', 's10': '智能灯柱探测器位置',
    's11': '官方处理后的路段车速', 's12': '第二代道路网络', 's13': '特别交通消息',
    's14': '路段与路线映射',
}
COMMON = {
    'bundle': '来源月度 ZIP 包或日历版本包标识；项目添加的溯源字段。',
    'index': '来源 ZIP 成员在清单中的索引；须与 bundle 联合使用，不是业务主键。',
    'file': '来源文件路径；项目添加的溯源字段。',
    'row': '来源 CSV 中的数据行号；项目添加的溯源字段。',
    'line': '来源文本文件行号；项目添加的溯源字段。',
    'position': '来源文件中消息或假期条目的顺序；项目添加的溯源字段。',
    'member': '来源 ZIP 中的成员文件名；项目添加的溯源字段。',
    'trailing_tabs': '原文行末多余的制表符个数；项目添加的格式审计字段。',
    'lane_position': '车道在原 XML 探测器块中的排列位置；项目添加，未标准化为物理车道编号。',
}
TRAFFIC = {
    'date': '原文件给出的测量日期；S1/S9 午夜时段可能仍标为前一天，L1 保留原值。',
    'period_from': '车道观测时段开始时间，香港时间；每个时段 30 秒。',
    'period_to': '车道观测时段结束时间，香港时间。',
    'detector_id': '交通探测器编号；对应位置表的 AID_ID_Number。',
    'direction': '探测器所报告的方向；可能与位置表 Direction 不一致。',
    'lane_id': '原文车道名称，如 Fast Lane、Middle Lane、Slow Lane；同名车道可能重复。',
    'speed': '该车道时段平均车速，单位 km/h；volume=0 时可能为限速占位值。',
    'volume': '该车道 30 秒时段内通过的车辆数，单位 辆/30秒。',
    'occupancy': '该时段检测区域被车辆占据的时间比例，单位 %；不是道路面积比例。',
    'sd': '原 XML 的 s.d. 字段：车速标准差，单位 km/h。',
    'valid': '探测器在线标记：Y=在线，N=离线；不能单独保证数值正确。',
}
LOCATIONS = {
    'AID_ID_Number': '交通探测器编号；与读数表 detector_id 关联。',
    'District': '探测器所在行政区，保留运输署原始写法。',
    'Road_EN': '道路及探测器位置说明，英文；可能包含地标、方向和末尾空格。',
    'Road_TC': '道路及探测器位置说明，繁体中文。',
    'Road_SC': '道路及探测器位置说明，简体中文。',
    'Easting': '香港 1980 方格网东坐标，单位 米（EPSG:2326）。',
    'Northing': '香港 1980 方格网北坐标，单位 米（EPSG:2326）。',
    'Latitude': 'WGS84 纬度，单位 度。', 'Longitude': 'WGS84 经度，单位 度。',
    'Direction': '官方位置表给出的探测器方向；需与读数表方向核验。',
    'Rotation': '探测器方向角，单位 度；官方说明为 Direction of the detector in degree。',
}
FIELDS = {
    's1': TRAFFIC, 's9': TRAFFIC, 's2': LOCATIONS, 's10': LOCATIONS,
    's3_bulletins': {
        'author': 'RSS 公告作者。', 'guid': 'RSS 公告唯一标识，包含更新时间信息。',
        'pubDate': 'RSS 发布时间，原文使用 GMT；不能直接当香港时间使用。',
        'title': 'RSS 公告标题，包含香港时间的公告更新时间。',
        'category': 'RSS 天气类别代码；本文件为 R。', 'link': 'RSS 公告链接。',
        'description': 'RSS 公告的原始 HTML 正文，包含气温、湿度、警告及分区过去一小时雨量等自由文本。',
    },
    's3_rain': {
        'period': '雨量句子中的原始观测时间范围；需结合公告日期确定实际时间，通常 HH:45 至下一小时 HH:45。',
        'district': '天文台行政区名称；L1 仅包含公告列出的区，未列出的区不是显式零值行。',
        'low': '过去一小时区内雨量站的最小累计雨量，单位 mm；只有一个数值时保留在此列。',
        'high': '过去一小时区内雨量站的最大累计雨量，单位 mm；公告只给一个数值时 L1 此列可为空。',
    },
    's4': {'colour': '警告颜色代码：A=黄色，R=红色，B=黑色；UUUU 为临时记录分界标记，不是警告。',
           'duration_hours': '原文持续时间的小时部分。', 'duration_minutes': '原文持续时间的分钟部分。'},
    's5': {'cyclone': '热带气旋编号；原文也保留编号为 0 的非气旋 MSN 记录和 UUUU 分界标记。',
           'intensity': '热带气旋强度或记录类别代码；MSN 为原文中的其他记录类别。',
           'name': '热带气旋名称，保留原文。', 'signal': '热带气旋警告信号编号，保留原文；非气旋记录可为 0。',
           'direction': '原文方向代码；可为罗盘方向或 X、*，不擅自转换未知标记。',
           'start_time': '原文开始时间，香港时间；未补零的 HHMM 字符串。',
           'end_time': '原文结束时间，香港时间；可包含 2400，需在清洗时处理。',
           'start_flag': '开始时间原文标记 X/S；天文台数据库网页明确S为夏令时间HKT+1小时，L2转HKT时减1小时；L1保留原文。',
           'end_flag': '结束时间原文标记 X/S；天文台数据库网页明确S为夏令时间HKT+1小时，L2转HKT时减1小时；L1保留原文。',
           'duration': '原文持续时间字段（小时与分钟拼接的数字字符串）；L1 未转换为总分钟。'},
    's6': {
        'prodid': '日历生成机构或产品标识。', 'version': 'iCalendar 格式版本，不是下载日期。',
        'calscale': '日历体系，例如 GREGORIAN。', 'x-wr-timezone': '日历时区，例如 Asia/Hong_Kong。',
        'x-wr-calname': '日历名称。', 'x-wr-caldesc': '日历说明。',
        'dtstart': '公众假期开始日期，YYYYMMDD。', 'dtstart_params': '开始日期的 JSON 参数，通常标明 DATE。',
        'dtend': '公众假期结束日期（不包含），通常为翌日。', 'dtend_params': '结束日期的 JSON 参数。',
        'dtstamp': '日历事件时间戳，尾部 Z 表示 UTC；部分历史版本未提供。',
        'transp': '日历时间透明性标记，例如 TRANSPARENT。', 'uid': '假期日历事件唯一标识。',
        'summary': '公众假期英文名称；同一日期在不同版本中可能有不同拼写。',
    },
    's7': {
        'updated': '临近预报更新时间，YYYYMMDDHHMM，香港时间。',
        'ending': '该半小时累计雨量预报区间的结束时间，香港时间；相对 updated 为 +30、+60、+90 或 +120 分钟。',
        'latitude': '预报格点纬度，单位 度；网格范围超出香港。',
        'longitude': '预报格点经度，单位 度；网格范围超出香港。',
        'rainfall': '该格点截至 ending 的半小时累计雨量预报，单位 mm；雷达临近预报，不是实测雨量，官方注明为临时数据。',
    },
    's8': {
        '年/Year': '逐日雨量记录的年份。', '月/Month': '逐日雨量记录的月份。', '日/Day': '逐日雨量记录的日。',
        '數值/Value': '天文台总部当日累计雨量，单位 mm；Trace 表示小于 0.05 mm，*** 表示无数据，L1 保留字符串。',
        '數據完整性/data Completeness': '雨量数据完整性：C=完整，#=不完整；无数据行可为空字符串。',
    },
    's11': {
        'date': '官方处理后路段车速的观测日期，香港时间。', 'time': '路段车速观测时间，香港时间；不是归档抓取时间。',
        'irn_version': '官方智能道路网络版本标识，原文日期编码。',
        'segment_id': '道路路段编号，对应 S12 CENTERLINE 的 ROUTE_ID。',
        'speed': '官方处理后的路段当前平均车速，单位 km/h；离线时可能为限速占位值。',
        'valid': '路段车速数据状态标记，Y/N；N 时原文仍可能给出占位速度。',
    },
    's14': {'irn_id': '道路路段编号，对应 S11 segment_id。', 'Segment ID': '旧版表头：道路路段编号。',
            'ucase(route)': '路段所属路线编号或路线名称，不是道路几何；最新版本的原始列名。',
            'route': '旧版表头：路段所属路线编号或路线名称。', 'Road Name': '最早版本表头：道路或路线名称。'},
}
for source in ('s4', 's5'):
    for end, label in [('start', '开始'), ('end', '结束')]:
        for unit, zh in [('year', '年'), ('month', '月'), ('day', '日'), ('hour', '时'), ('minute', '分')]:
            FIELDS[source][f'{end}_{unit}'] = f'警告{label}时间的{zh}部分，保留原文；S4/S5 的特殊时间在 L2 处理。'
for stem, label in {
    'INCIDENT_HEADING': '事件标题', 'INCIDENT_DETAIL': '事件详情', 'LOCATION': '位置说明',
    'DISTRICT': '行政区', 'DIRECTION': '方向说明', 'INCIDENT_STATUS': '事件状态（NEW、UPDATED、CLOSED 对应的新建、更新、关闭）',
    'NEAR_LANDMARK': '附近地标', 'BETWEEN_LANDMARK': '所在两地标之间的位置说明', 'CONTENT': '补充消息正文',
}.items():
    FIELDS.setdefault('s13', {})[stem+'_EN'] = label+'，英文；原文可为空。'
    FIELDS['s13'][stem+'_CN'] = label+'，中文；原文可为空。'
FIELDS['s13'].update({
    'INCIDENT_NUMBER': '交通事件编号；同一编号可能有多条消息更新。',
    'ID': '消息编号；存在跨事件重用，不能无条件视为全局唯一事件主键。',
    'ANNOUNCEMENT_DATE': '消息公布时间，YYYY-MM-DDTHH:MM:SS，香港时间；保留原文。',
    'LATITUDE': '消息纬度，可选；已解析三个月中均为空字符串。',
    'LONGITUDE': '消息经度，可选；已解析三个月中均为空字符串。',
})

ROAD_ZH = {
    'OBJECTID': '地理数据库内的要素对象编号；跨版本不保证对应同一业务对象。',
    'STREET_ENAME': '道路、桥梁或隧道的英文名称。', 'STREET_CNAME': '道路、桥梁或隧道的中文名称。',
    'ELEVATION': '道路重叠时的相对层级：0 为地面，负数为地下，正数为高架；不是以米计的海拔。',
    'ST_CODE': '地政总署土地信息中心的五位道路代码。',
    'EXIT_NUM': '策略性路线的出口编号及关联路线编号。', 'ROUTE_NUM': '策略性路线编号。',
    'ROUTE_ID': '道路中心线路段的唯一业务编号；对应 S11 segment_id。',
    'ROAD_ROUTE_ID': '关联的道路中心线路段编号。',
    'TRAVEL_DIRECTION': '允许行驶方向：1=双向；3=只允许沿线要素数字化方向行驶。',
    'CRE_DATE': '记录创建日期。', 'LAST_UPD_DATE_V': '供 VASP 使用的记录最后更新日期。',
    'LAST_UPD_DATE': '记录最后更新日期。', 'LAST_UPDATE_DATE': '记录最后更新日期。',
    'LAST_UPDATED_DATE': '记录最后更新日期。',
    'ALIAS_ENAME': '道路、桥梁或隧道的英文别名。', 'ALIAS_CNAME': '道路、桥梁或隧道的中文别名。',
    'REMARKS': '该图层要素的补充说明。', 'SHAPE_LENGTH': '几何要素长度；本数据坐标系为 EPSG:2326。',
    'SHAPE': '要素几何；L1 为 ISO WKB，保留 Z/M 和曲线，EPSG:2326；示例显示类型、字节数和 SHA-256 摘要，去重仍按完整二进制值。',
    'EDGE1END': '转向是否经过第一条边的末端：Y=末端；N=起端。',
    'NO_TURN': '转向限制阻抗；负值表示禁止转向，默认 -1。', 'TURN_ID': '转向要素唯一编号。',
    'EXC_VEH_TYPE': '不受该限制约束的车辆类型代码。', 'INC_VEH_TYPE': '受该限制约束的车辆类型代码。',
    'PART_TIME_REST': '是否为部分时段限制，Y/N。', 'EFF_ALL_DAYS': '是否每天生效，Y/N。',
    'OTHER_REST_TYPE': '其他限制类型，例如长度、高度、重量或轴重。',
    'INT_ID': '交叉路口唯一编号。', 'INT_TYPE': '交叉路口类型代码。',
    'INT_ENAME': '交叉路口英文名称。', 'INT_CNAME': '交叉路口中文名称。',
    'R_ABOUT_ID': '回旋处唯一编号。', 'R_ABOUT_TYPE': '回旋处类型代码。',
    'R_ABOUT_ENAME': '回旋处英文名称。', 'R_ABOUT_CNAME': '回旋处中文名称。',
    'GRADED': '回旋处是否涉及立体分层的类别标记；代码见官方原文。',
    'SIGNALIZED': '是否由交通信号灯控制的标记；代码见官方原文。', 'NO_OF_ARM': '回旋处连接道路的支臂数量。',
    'FEATURE_TYPE': '交通设施类型代码，如行人过路处、黄色方格、收费广场等。',
    'FEATURE_ID': '交通设施唯一编号。', 'FEATUREID': '路旁停车要素唯一编号。',
    'TUN_BRIDGE_ID': '隧道或桥梁编号。', 'RUN_IN_OUT_ID': '停车场车辆出入口唯一编号。',
    'RUN_IN_OUT_TYPE': '停车场出入口类型代码。', 'PARKING_ID': '关联停车场编号。',
    'BUILDING_ENAME': '建筑物英文名称。', 'BUILDING_CNAME': '建筑物中文名称。',
    'BUILDING_ADDRESS': '建筑物地址。', 'NSR_ID': '不准停车限制要素唯一编号。',
    'VEHICLE_TYPE': '该限制适用的车辆类型代码。', 'TIME_ZONE': '限制或专用路段的生效时间类别代码；不是 UTC 时区。',
    'EFFECTIVE_DAY': '每周生效日标记；按周一至周日及公众假期共八位表示，公众假期优先。',
    'PED_ZONE_ID': '行人专用区唯一编号。', 'BUS_ONLY_LANE_ID': '巴士专线唯一编号。',
    'SPEED_LIMIT_ID': '限速要素唯一编号。', 'SPEED_LIMIT': '道路限速值；单位见官方说明。',
    'PROHIBITION_ID': '禁止行驶限制要素唯一编号。', 'PART_TIME_PROHIBITION': '是否为部分时段禁止行驶的标记。',
    'OTHER_REST_TYPE_GV': '货车相关的其他限制类型。',
    'BOUND': '要素相对中心线数字化方向的位置：左侧=1，右侧=-1，两侧=0。',
    'VR_ID': '车辆尺寸或重量限制要素唯一编号。',
    'MAX_AXLE_WEIGHT': '允许的最大轴重，单位及规则见官方原文。',
    'MAX_HEIGHT': '允许的最大车辆高度，单位及规则见官方原文。',
    'MAX_LENGTH': '允许的最大车辆长度，单位及规则见官方原文。',
    'MAX_WEIGHT': '允许的最大车辆重量，单位及规则见官方原文。',
    'MAX_WIDTH': '允许的最大车辆宽度，单位及规则见官方原文。',
    'PERMIT_ID': '须许可证或授权进入的道路标志要素唯一编号。',
    'STREET_NAME_ENG': '路旁停车处的英文道路名称。', 'STREET_NAME_CHI': '路旁停车处的中文道路名称。',
    'METER_NONMETER': '是否设有停车收费表的标记。', 'CAPACITY': '路旁停车容量。',
    'VEHICLE_TYPE_DESCRIPTION_1': '路旁停车适用车辆类型的第一项说明。',
    'VEHICLE_TYPE_DESCRIPTION_2': '路旁停车适用车辆类型的第二项说明（如有）。',
    'PARK_METER_PERIOD_DESC': '停车收费表适用时段说明。',
    'OPERATIVE_HOUR_ENG': '路旁停车运作时间说明，英文。', 'OPERATIVE_HOUR_CHI': '路旁停车运作时间说明，中文。',
    'IRNP_REMARKS_ENG': '路旁停车补充说明，英文。', 'IRNP_REMARKS_CHI': '路旁停车补充说明，中文。',
    'OT_OPER_HR_DESC': '夜间路旁停车运作时间说明，英文。', 'OT_OPER_HR_DESC_CHI': '夜间路旁停车运作时间说明，中文。',
    'OT_IRNP_REMARKS_ENG': '夜间路旁停车补充说明，英文。', 'OT_IRNP_REMARKS_CHI': '夜间路旁停车补充说明，中文。',
    'X_COOR': '路旁停车处 X 坐标。', 'Y_COOR': '路旁停车处 Y 坐标。',
    'TUNNEL_BRIDGE_NAME': '隧道或桥梁英文名称。', 'TUNNEL_BRIDGE_CHINESE_NAME': '隧道或桥梁中文名称。',
    'FEATURE_ID_1': '关联的第一个隧道或桥梁交通设施编号。', 'FEATURE_ID_2': '关联的第二个隧道或桥梁交通设施编号。',
    'EFFECTIVE_DATE': '收费规则生效日期。', 'GAZETTED_TOLL': '刊宪收费金额。', 'CONCESSION_TOLL': '优惠收费金额。',
    'VEHICLE_CLASS_DESCRIPTION': '收费适用的车辆类别说明。', 'DAY_OF_WEEK': '分时收费适用的星期类别。',
    'START_TIME': '分时收费时段开始时间。', 'END_TIME': '分时收费时段结束时间。',
}
for i in range(1, 11):
    ROAD_ZH[f'RD_ID_{i}'] = f'与该要素关联的第 {i} 条道路中心线路段编号。'
for i in range(1, 7):
    ROAD_ZH[f'ST_CODE_{i}'] = f'与该限制关联的第 {i} 个道路代码。'
for i in range(1, 9):
    for suffix, label in [('FCID', '线要素类编号'), ('FID', '线要素编号'), ('POS', '沿线要素的位置')]:
        ROAD_ZH[f'EDGE{i}{suffix}'] = f'转向路径中第 {i} 条边的{label}。'


def road_dictionary():
    """Read the official FGDB dictionary; preserve descriptions instead of guessing codes."""
    fields = set()
    c = duckdb.connect()
    for f in (L1/'s12').rglob('*.parquet'):
        fields.update(r[0].upper() for r in c.execute('DESCRIBE SELECT * FROM read_parquet(?)', [str(f)]).fetchall())
    c.close()
    with tempfile.TemporaryDirectory(prefix='hk-field-dict-') as tmp:
        pdf, txt = Path(tmp)/'fgdb.pdf', Path(tmp)/'fgdb.txt'
        with zipfile.ZipFile(ROOT/ROAD_SPEC) as z:
            name = next(n for n in z.namelist() if n.lower().endswith('_fgdb.pdf'))
            pdf.write_bytes(z.read(name))
        subprocess.run(['pdftotext', '-raw', str(pdf), str(txt)], check=True)
        text = txt.read_text()
    entries = {}
    layer = field = None
    lines = []
    def flush():
        if layer and field:
            desc = ' '.join(lines).strip()
            desc = re.sub(r'\s+(?:\d+\s+)?(?:Text|Number|Date/Time|Geometry|AutoNumber)$', '', desc)
            entries[(layer, field)] = desc
    for raw in text.replace('\f', '\n').splitlines():
        line = raw.strip()
        section = re.fullmatch(r'\d+\.\s+([A-Z][A-Z_ -]+)', line)
        if section:
            flush(); layer, field, lines = re.sub(r'[ -]+', '_', section[1]), None, []
            continue
        if not layer or not line or line.startswith('ITEM NAME'):
            continue
        token = line.split()[0].upper()
        if token in fields and token not in ('BUNDLE', 'INDEX'):
            flush(); field, lines = token, [line[len(line.split()[0]):].strip()]
        elif field:
            lines.append(line)
    flush()
    return entries


def description(source, layer, name, road):
    if name in COMMON:
        return COMMON[name], 'src/clean/ 对应解析器；docs/processing.md（项目添加字段）'
    if source == 's12':
        desc = road.get((layer, name.upper()))
        if not desc:
            raise ValueError(f'Official road dictionary description missing: {layer}.{name}')
        desc = ROAD_ZH[name.upper()]+' 官方原文：'+desc
        return desc, ROAD_SPEC+'!rdnet_dataspec/rdnet_dataspec_fgdb.pdf # '+layer
    provenance = f'docs/raw_data.zh.md #{source.split("_")[0].upper()}（内含官方字典路径及原文结构核对；S3 RSS、S4/S5 无完整官方字段字典）'
    if source == 's5' and name in ('start_flag', 'end_flag'):
        provenance += '；data/raw/hko/data-dictionary/hko-webpage-warndb1.shtml.html #remarks3（HKO官方说明）；docs/cleaning.md D22'
    return FIELDS[source][name], provenance


def groups():
    for source in sorted(LABELS, key=lambda s: (int(re.match(r's(\d+)', s)[1]), s)):
        folder = L1/source
        if source == 's12':
            for layer in sorted(p for p in folder.iterdir() if p.is_dir()):
                yield source, layer.name, [layer/f'{m}.parquet' for m in MONTHS], '三个月中的全部路网版本：2024-05-28、2025-07-25、2025-07-30、2025-08-29；同一要素跨版本重复计行'
        elif source in ('s2', 's10', 's14'):
            for f in sorted(folder.glob('*.parquet')):
                yield source, f.stem, [f], f'静态参考表版本 {f.stem}；每个版本单独统计，不与其他版本合并'
        elif source in ('s4', 's5', 's6', 's8'):
            yield source, '', sorted(folder.glob('*.parquet')), '完整历史参考文件，非仅三个月；保留全部 L1 行（含分界标记/历史版本等原文记录）'
        else:
            yield source, '', [folder/f'{m}.parquet' for m in MONTHS], '2024-05、2025-07、2025-08 合并；以 L1 已解析行计数，未解析或截断文件不在内'


def main():
    road = road_dictionary()
    con = duckdb.connect()
    con.execute("SET threads=4")
    con.execute("SET memory_limit='2GB'")
    columns = ['name', 'dataset', 'description', *[f'example{i}' for i in range(1, 6)],
               'total_rows', 'total_unique', 'non_null_count', 'null_count', 'empty_string_count',
               'data_type', 'scope', 'description_source', 'source_files', 'notes']
    OUT.parent.mkdir(parents=True, exist_ok=True)
    part = OUT.with_suffix('.csv.part')
    count = 0
    with part.open('w', encoding='utf-8-sig', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=columns)
        writer.writeheader()
        for source, layer, paths, scope in groups():
            if not paths or not all(p.is_file() for p in paths):
                raise FileNotFoundError(paths)
            con.read_parquet([str(p) for p in paths], union_by_name=True).create_view('fields_data', replace=True)
            schema = con.execute('DESCRIBE fields_data').fetchall()
            total = con.execute('SELECT count(*) FROM fields_data').fetchone()[0]
            dataset = source.split('_')[0].upper()+' '+LABELS[source]+('/'+layer if layer else '')
            print(f'{dataset}: {total:,} rows, {len(schema)} fields', flush=True)
            for name, typ, *_ in schema:
                desc, provenance = description(source, layer, name, road)
                q = '"'+name.replace('"', '""')+'"'
                empty = "coalesce(sum(n) FILTER (WHERE v=''),0)" if typ == 'VARCHAR' else '0'
                result = con.execute(f'''WITH g AS MATERIALIZED (
                    SELECT {q} AS v, count(*) AS n FROM fields_data GROUP BY 1)
                    SELECT count(*) FILTER (WHERE v IS NOT NULL),
                           coalesce(sum(n) FILTER (WHERE v IS NOT NULL),0),
                           coalesce(sum(n) FILTER (WHERE v IS NULL),0), {empty},
                           (SELECT list(v ORDER BY v) FROM
                               (SELECT v FROM g WHERE v IS NOT NULL ORDER BY v LIMIT 5))
                    FROM g''').fetchone()
                unique, nonnull, nulls, empties, examples = result
                assert nonnull+nulls == total and 0 <= unique <= nonnull
                values = []
                for value in examples or []:
                    if isinstance(value, bytes):
                        value = geometry_example(value)
                    elif not isinstance(value, (str, int, float, bool)):
                        value = str(value)
                    values.append(json.dumps(value, ensure_ascii=False))
                assert len(values) == min(unique, 5)
                row = dict(name=name, dataset=dataset, description=desc, total_rows=total,
                           total_unique=unique, non_null_count=nonnull, null_count=nulls,
                           empty_string_count=empties, data_type=typ, scope=scope,
                           description_source=provenance,
                           source_files='; '.join(str(p.relative_to(ROOT)) for p in paths),
                           notes='L1 原样值；精确去重，不含 NULL、包含空字符串，不去空格或转换数字；示例为排序后前5个不同非NULL值，用JSON字面量显示；空示例格表示不足5个值。')
                if typ == 'BLOB':
                    row['notes'] += ' 几何示例为类型/长度/SHA-256摘要，非完整几何；total_unique按完整二进制值精确统计。'
                row.update({f'example{i+1}': v for i, v in enumerate(values)})
                writer.writerow(row)
                out.flush()
                count += 1
            print(f'  complete; {count} fields exported', flush=True)
    part.replace(OUT)
    print(f'Saved {count} fields to {OUT}', flush=True)


def geometry_example(value):
    byteorder = 'little' if value[0] == 1 else 'big'
    kind = int.from_bytes(value[1:5], byteorder)
    return f'ISO_WKB(type={kind}, bytes={len(value)}, sha256={hashlib.sha256(value).hexdigest()})'


if __name__ == '__main__':
    main()
