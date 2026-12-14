# 第2周 提交说明：远程"采集一次最新数据"与 request_id 闭环

> 目录：`week2_request_collection/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**A（实机闭环，160 ms）**

## 1. 本周解决什么问题

证明点"采集一次最新数据"后，板子**真的做了一次新采集**，而不是页面把数据库里的旧值又显示一遍。
手段是给每次请求一个 `request_id`，让它贯穿"网页发起 → 板端取令 → 板端回传 → 落库完成"。

## 2. 运行方式

```bash
cd week2_request_collection/server
pip install -r requirements.txt
python app.py            # 0.0.0.0:5000
```

板端：`esp32_firmware/main/main.c:31` 的 `SERVER_POLL_URL` 改成自己的局域网地址。

## 3. 关键设计

| 环节 | 实现 | 位置 |
| :--- | :--- | :--- |
| 网页发起 | `POST /api/request_collection` 生成 `request_id`，状态 `PENDING` | `app.py` |
| 板端取令 | 板子轮询 `GET /api/pending_request?device_id=...` | `main.c:206-232` |
| 带 id 回传 | 上传 payload 内嵌 `request_id` | `main.c` 上传函数 |
| 闭环落库 | 同 `request_id` 的请求置 `COMPLETED` 并写 `completed_at` | `app.py` |

接口：`/api/request_collection`（POST）、`/api/request_status/<request_id>`（GET）、
`/api/pending_request`（GET）；表：`collection_requests`。

## 4. 当堂验证怎么做

1. **先暂停周期上报**（否则页面数字一直在动，分不清是不是本次采集）；
2. 点击"采集一次最新数据"，记下 `request_id`；
3. 看串口出现 `Poll: received request_id=<同一个 id>`，随后 `UPLOAD HTTP 200 OK`；
4. 库里该 `request_id` 变 `COMPLETED`，`completed_at` 与采样同一秒；
5. 反向验证：**关掉板子**再点，请求应停在 `PENDING` 并最终 `TIMEOUT`，旧值不能改标为"本次完成"。

## 5. 证据在哪

| 环节 | 实测 |
| :--- | :--- |
| 网页发起 | `POST /api/request_collection` → 200，`request_id=20261102_093151_988A69` |
| 板端取到 | `I (23824) MAIN: Poll: received request_id=20261102_093151_988A69` |
| 带 id 回传 | `I (23984) MAIN: UPLOAD HTTP 200 OK`（请求→上传 **160 ms**） |
| 闭环落库 | `collection_requests.status=COMPLETED`、`completed_at=2026-11-02 09:31:51`；`accelerometer.id=37` 同秒 |

完整一段话结论见根 `README.md` §2。

## 6. 与大纲的差距（不隐瞒）

- 无独立的功能缺口；`request_id` 机制从本周起被第3–18周持续复用。
- ~~"超时"分支**只有步骤、未见归档日志**~~ → **已归档（2026-11-30）**：
  `evidence/week02/TIMEOUT_TEST_20261130.log`、`TIMEOUT_OFFLINE_20261130.log` 内含 3 条 `status=TIMEOUT`
  与对应 DB 行（`20261130_102946_B5E69B`：created 10:29:46 → completed 10:29:52，三轴为空），
  判据 `PASS`（`ax/ay/az` 为空，旧值未被标成本次完成）。第15周另有 `Task expired receipt recorded` 可佐证。
- **阈值变了，口径要跟着说**：当时超时窗口 5 s，**现为 40 s**（为免把"慢但成功"的采集误判成失败而调大，
  见 `app.py` 的 `REQUEST_TIMEOUT_S`）。所以现在关掉板子约 **40 s** 才转 `TIMEOUT`（第18周 B 用例实测 40.9 s）。
- **提交物"首版状态图"未单独成图**：只有文档里的文字/ASCII 状态机（本文件 §3、根 `README.md` §2），
  没有 PNG/SVG 归档；属可补的交付物，不是功能缺口。

---
**复现所需**：ESP32-S3-EYE、PC 与板子同网段、能暂停周期上传的固件开关。
