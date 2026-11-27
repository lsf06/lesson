# 第3周 提交说明：按键触发与物理反馈闭环

> 目录：`week3_key_feedback/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**A（实机四源对照：串口 / Flask / 访问日志 / DB）**

## 1. 本周解决什么问题

佩戴者按下按键后，**本地立刻有确认**（屏幕/灯光），远端**确实收到**才显示"已收到"，
并且能取消。断网时本地照样确认，但绝不显示"对方已收到"。

## 2. 运行方式

```bash
cd week3_key_feedback/server
pip install -r requirements.txt
python app.py            # 0.0.0.0:5000
```

板端：`main.c:43` `BUTTON_GPIO = GPIO_NUM_0`（BOOT 键），`main.c:45` `SERVER_TRIGGER_URL`。

## 3. 状态机与接口

```
IDLE → LOCAL_TRIGGERED（本地 LCD 红 0xF800，按下立即）
     → REMOTE_ACKED（收到 /api/trigger 的 200 后）
     → CANCELLED（用户取消，写 cancelled_at）
```

| 方法 | 路径 | 作用 |
| :--- | :--- | :--- |
| POST | `/api/trigger` | 板端上报触发，返回 ACK |
| POST | `/api/cancel` | 取消（网页或按键长按） |
| GET | `/api/trigger_status` | 前端轮询当前状态 |

表：`trigger_events(event_id, device_id, status, created_at, acknowledged_at, cancelled_at)`。

## 4. 当堂验证怎么做

1. 按 BOOT 键 → **LCD 立即变红**，此时拔掉网线，本地红仍然在（本地确认不依赖网络）；
2. 插回网络 → 页面出现该事件，且只有服务端有记录后才显示"已收到"；
3. 点取消 → 库里 `status=CANCELLED`、`cancelled_at` 有值；
4. 断网状态下触发后**不取消**，页面不得出现"对方已收到"。

## 5. 证据在哪

| 结论 | 文件 |
| :--- | :--- |
| 按键触发四源对照（串口 / Flask / 访问日志 / DB） | `evidence/week3/`、`evidence/week03/serial_key.log` |
| 取消落库 `CANCELLED` + `cancelled_at=14:04:47` | `evidence/week3/cancel_evidence_1404.txt` |
| 三态 LCD + ACK | 根 `README.md` §3.1 |

## 6. 与大纲的差距（不隐瞒）

- 一次联调中出现的"串口空洞"已归因为**两个 capture 实例抢 COM4**，不是设备卡顿（根 `README.md` §3，commit `10d0113`）。
- `esp32_firmware/main/main.c:69` 注释存在编码损坏（`�?`），不影响编译与功能，属待清理项。

---
**复现所需**：ESP32-S3-EYE（板载 LCD + BOOT 键）、可控断网手段（拔网线或关热点）。
