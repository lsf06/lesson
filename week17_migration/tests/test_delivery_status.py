# -*- coding: utf-8 -*-
import unittest, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from module.delivery_status import classify_delivery, dual_state, describe_state


class DeliveryTest(unittest.TestCase):
    def test_live_no_retransmit(self):
        self.assertEqual(classify_delivery(1000, 0), 'live')

    def test_live_short_delay(self):
        self.assertEqual(classify_delivery(1000, 1029), 'live')   # 29s <= 30

    def test_recovered_boundary(self):
        self.assertEqual(classify_delivery(1000, 1031), 'recovered')  # 31s > 30

    def test_recovered_without_original(self):
        self.assertEqual(classify_delivery(0, 1000), 'recovered')

    def test_invalid(self):
        self.assertEqual(classify_delivery('x', 'y'), 'unknown')

    def test_negative_delay_unknown(self):
        # C11⑤：设备时钟 +1min 倒退时 retransmit_ts < original_ts，不能判成 live
        self.assertEqual(classify_delivery(1000, 940), 'unknown')
        self.assertEqual(classify_delivery(1000, 999), 'unknown')

    def test_custom_threshold(self):
        # C11③：阈值可注入，RECOVERED_DELAY_S 覆盖后边界随阈值移动
        self.assertEqual(classify_delivery(1000, 1045, recovered_delay_s=60), 'live')
        self.assertEqual(classify_delivery(1000, 1061, recovered_delay_s=60), 'recovered')

    def test_device_declared_recovered_wins(self):
        """2026-12-17 真机回归：断网 40s 缓存后补传，排队 9~29s 的条目曾被判成 live。

        真机证据：evidence/week18/A5_reconnect_20261217.log 与库内 id 2205-2213，
        9 条断网期间采集的数据里 7 条 delay<=29s，旧逻辑把它们标成 live，
        等于把离线缓存冒充成实时。板端现在自报 status=recovered，应以板端为准。
        """
        for delay in (9, 12, 16, 19, 23, 25, 29, 32, 35):
            self.assertEqual(
                classify_delivery(1000, 1000 + delay, device_status='recovered'),
                'recovered',
                'delay=%ss 的补传数据不得判成 live' % delay)

    def test_device_status_only_tightens(self):
        """device_status 只能加严，不能放宽：设备说 live 但延迟超阈值仍判 recovered。"""
        # 设备声明 live，但延迟 40s > 30s → 仍按时间差判 recovered（防设备时钟错乱）
        self.assertEqual(classify_delivery(1000, 1040, device_status='live'), 'recovered')
        # 负延迟仍是 unknown，不因设备说 live 就放行
        self.assertEqual(classify_delivery(1060, 1000, device_status='live'), 'unknown')

    def test_backward_compatible_without_device_status(self):
        """老固件不发 status 时，行为与修复前完全一致（不能因为改接口把老设备判错）。"""
        self.assertEqual(classify_delivery(1000, 1009), 'live')
        self.assertEqual(classify_delivery(1000, 1029), 'live')
        self.assertEqual(classify_delivery(1000, 1035), 'recovered')

    def test_dual_pending(self):
        d = dual_state(24, 90, drops=0, server_received=421)
        self.assertEqual(d['state'], 'pending')
        self.assertIn('本地已保存 24 条', d['text'])

    def test_dual_synced(self):
        d = dual_state(0, 90, drops=17, server_received=437)
        self.assertEqual(d['state'], 'synced')
        self.assertIn('均已送达', d['text'])

    def test_describe(self):
        self.assertIn('补传', describe_state({'original_ts': 1000, 'retransmit_ts': 1045, 'device_time': '2026-11-30 14:00:00'}))
        self.assertIn('实时', describe_state({'original_ts': 1000, 'retransmit_ts': 1001, 'device_time': '2026-11-30 14:00:00'}))


if __name__ == '__main__':
    unittest.main(verbosity=2)
