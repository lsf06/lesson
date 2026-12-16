# -*- coding: utf-8 -*-
"""第17周迁移模块：双时间戳投递状态（delivery_status）与"本地已保存/远端待接收"双重状态。

来源：week13_14_15_edge_inference/server/app.py 中真实逻辑抽取；
迁移目的：个人项目可复用同一套"原始时间 vs 补传时间"判定，不再重写。
"""
from datetime import datetime

RECOVERED_DELAY_S = 30  # 与主服务保持一致：补传延迟 >30s → recovered


def classify_delivery(original_ts, retransmit_ts, recovered_delay_s=RECOVERED_DELAY_S):
    """返回 'live' | 'recovered' | 'unknown'。
    - 无 retransmit_ts：live
    - 有补传时间但没有原始时间：recovered（无法证明实时）
    - 补传时间早于原始时间（负延迟）：unknown（设备时钟异常，不能宣称实时）
    - 有原始时间且 0 <= 延迟 <= 阈值：live
    - 延迟 > 阈值：recovered
    """
    try:
        rt = float(retransmit_ts or 0)
        ot = float(original_ts or 0)
        threshold = float(recovered_delay_s)
    except (TypeError, ValueError):
        return 'unknown'
    if rt <= 0:
        return 'live'
    if ot <= 0:
        return 'recovered'
    delta = rt - ot
    if delta < 0:
        return 'unknown'
    return 'recovered' if delta > threshold else 'live'


def dual_state(cache_count, capacity, drops=0, server_received=None):
    """'本地已保存 / 远端待接收' 双重状态（页面状态条的数据源）。"""
    try:
        cache_count = int(cache_count)
        capacity = int(capacity)
        drops = int(drops or 0)
    except (TypeError, ValueError):
        return {'state': 'unknown', 'text': '设备缓存状态未知'}
    if cache_count > 0:
        return {
            'state': 'pending',
            'count': cache_count, 'capacity': capacity, 'drops': drops,
            'text': '设备本地已保存 %d 条，远端尚未接收（联网后自动补传）；远端已接收累计 %s 条'
                    % (cache_count, server_received if server_received is not None else '--'),
        }
    return {
        'state': 'synced',
        'count': 0, 'capacity': capacity, 'drops': drops,
        'text': '本地已保存记录均已送达：远端累计接收 %s 条（设备本地缓存 0/%d）'
                % (server_received if server_received is not None else '--', capacity),
    }


def describe_state(rec, now=None):
    """个人修改示例：把一行记录翻译成一句可读状态（新增函数，便于对比迁移前后）。"""
    st = classify_delivery(rec.get('original_ts'), rec.get('retransmit_ts'))
    when = rec.get('device_time') or '未知时间'
    if st == 'recovered':
        return '%s 的观测为补传（原始时间保留）' % when
    if st == 'live':
        return '%s 的观测为实时上报' % when
    return '%s 的时间信息不完整' % when
