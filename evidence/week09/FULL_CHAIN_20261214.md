# 第9周 完整任务链原始记录（2026-12-14 18:35–18:40，真机在线）

> 大纲依据：第9周后2学时"演示语音、视觉和实体操作协同的中期版本；组织**首轮完整任务测试**，按模型、端侧、交互分类定位问题"
> 与 提交物"**完整任务测试原始记录**、问题归因与修复清单"。
> 本文件只贴**实际发生**的原始输出，未作任何美化；失败的第一次也原样保留（见 §2）。

## 0. 一句话结论

一条**同一 event_key 串起**的「采集 → 推理 → 反馈」链路真机跑通：
`20261214_183903_E33585 → capture_20261214_183912.jpg (5510 B) → evt_5c7a060ec2a267d6 → 环境正常/0.72`。

后续补验主动询问分支时，又用回放全黑帧拿到 `proactive_allowed=true` 与重放后的 `already_asked=true`（§4）。

**本轮共查出 3 个真实缺陷，修掉 2 个，1 个登记待修：**

| # | 缺陷 | 状态 |
|---|---|---|
| 1 | `REQUEST_TIMEOUT_S=5` 短于板子轮询周期（最坏 36 s），请求在板子来取前被判 `TIMEOUT` | **已修**（→45 s） |
| 2 | `/api/proactive_state` 只查全局冷却、不查事件级去重，导致"说可以问、一问又拒" | **已修** |
| 3 | `VLM_TIMEOUT=120` 管不住实际耗时（实测 198.43 s），与客户端等待窗口对不齐 | 待修（已登记） |

**修前那次失败、两次没遮住的真机帧、一次模型误判，全部原样保留**（§2 / §4.1），没有抹掉。

---

## 1. 环境（前置条件核对）

| 项 | 实测值 | 怎么验的 |
|---|---|---|
| 板子 IP | `192.168.31.137` | `ping` 2/2 通，平均 68 ms；服务端日志每条请求 `from 192.168.31.137` |
| 本机 IP / 端口 | `192.168.31.214:5000` | 启动日志 `Running on http://192.168.31.214:5000` |
| 固件指向 | `http://192.168.31.214:5000/api/capture_image` | `esp32_firmware/main/main.c:78` |
| 固件版本 | `week13_14_15_edge_inference`（含 `action=capture` 分支） | `main.c:1171-1183` |
| 视觉模型 | `qwen3.8-max`（真实云端 VLM，非教师授权端点，非端侧） | 启动日志 `VISION: 真实模型 qwen3.8-max` |
| 场景 | 镜头朝上对着天花板白色线管 + 一个黑盒，**画面内无人员** | 图见 `07_真机图_capture_20261214_183912.jpg` |

## 2. 第一次请求：**失败，原样保留**

**这是修复前的真实行为，不是操作失误。** 它暴露了下面的缺陷。

请求（`01_capture_req.txt`）：
```
POST http://127.0.0.1:5000/api/capture_image
Content-Type: application/json
Body: {}
```

响应（`01_capture_resp_raw.json`，HTTP 404，耗时 30.68 s）：
```json
{"error":"no images","source":"timeout","success":false,"waited_seconds":30.0}
```

服务端日志（`02_run_before_fix.log`）：
```
[2026-12-14 18:35:25] INFO >>> POST /api/capture_image ?   from 127.0.0.1
[2026-12-14 18:35:25] INFO Capture pending request created: id=20261214_183525_147409
[2026-12-14 18:35:31] INFO Timeout: marked 1 request(s) as TIMEOUT          ← 请求在 6 秒时被判死
[2026-12-14 18:35:31] INFO >>> GET /api/pending_request ... from 192.168.31.137
[2026-12-14 18:35:31] INFO Pending request delivered: ...                   ← 板子来取时已无 PENDING
[2026-12-14 18:35:56] WARNING Capture timeout: no image from ESP32 after 30s (request_id=20261214_183525_147409)
```

数据库行（`11_db_rows.json`）：
```json
{"request_id":"20261214_183525_147409","status":"TIMEOUT","created_at":"2026-12-14 18:35:25","completed_at":"2026-12-14 18:35:31","action":"capture"}
```

### 2.1 缺陷定位（模型 / 端侧 / 交互 分类：**服务端**）

| 项 | 内容 |
|---|---|
| 现象 | capture 请求建了单，板子从未收到，请求 6 秒后变 `TIMEOUT` |
| 根因 | `app.py:236` `REQUEST_TIMEOUT_S = 5`，`_check_timeouts()` 把 5 秒前的 PENDING 一律判死 |
| 为什么必现 | 板子实际轮询间隔**中位数 2 s、p90 4 s、最坏 36 s**（18:35–18:37 共 42 次 `pending_request` 实测），5 s 窗口在很多情况下等不到板子来取 |
| 影响面 | 第9周所有 capture 请求；与第13–15周合并服务同一个缺陷模式（那边已改 40 s，本目录未同步） |
| 修复 | `REQUEST_TIMEOUT_S: 5 → 45`（覆盖实测最坏 36 s + 余量）；`api_capture_image` 等待窗口 `30 s → 50 s`（>45 s + 5 s 余量），避免"是窗口太短"冒充"板子没回" |

轮询间隔原始统计（由 `02_run_before_fix.log` 中 42 条 `pending_request` 时间戳算得）：
```
n_polls 42  n_gaps 41
min 1.0  median 2.0  p90 4.0  max 36.0
top5 [4.0, 8.0, 11.0, 24.0, 36.0]
```

## 3. 第二次请求：修复后，**跑通**

### 3.1 采集段

请求：`POST /api/capture_image`，Body `{}`
响应（`03_capture_resp_full.json`，HTTP 200，**10.22 s**）：
```json
{"success": true, "source": "esp32_camera",
 "image": "data:image/jpeg;base64,/9j/4AAQSkZJRgABA..."}
```

服务端日志（`08_flask_excerpt_1835_1849.log`）：
```
[2026-12-14 18:39:03] INFO >>> POST /api/capture_image ?   from 127.0.0.1
[2026-12-14 18:39:03] INFO Capture pending request created: id=20261214_183903_E33585
[2026-12-14 18:39:03] INFO Pending request delivered: id=20261214_183903_E33585 device=group01_esp32s3eye action=capture
[2026-12-14 18:39:09] INFO >>> POST /api/capture_image ? device_label=cat&device_score=0.6114&device_ms=3305&device_model=catdog_mobilenet_v2  from 192.168.31.137
[2026-12-14 18:39:12] INFO Capture: collection_requests COMPLETED (request_id=auto:latest_pending_capture, matched=1, completed_at=2026-12-14 18:39:12)
[2026-12-14 18:39:12] INFO Image saved from ESP32: capture_20261214_183912.jpg (5510 bytes)
[2026-12-14 18:39:13] INFO Capture: ESP32 image received after 0.5s (attempt 19)
[2026-12-14 18:39:13] INFO 127.0.0.1 - - [14/Dec/2026 18:39:13] "POST /api/capture_image HTTP/1.1" 200 -
```

图片（`04_image_info.json`）：
```json
{"path":"static/captured/latest.jpg","size":5510,
 "md5":"301784972b058ddaa7ea4a512b1e3d2f",
 "sha256":"5c7a060ec2a267d663971d63f96841fe4585cf53b40b2876a0b2c27db67774e6",
 "mtime":"2026-12-14 18:39:12","jpeg_soi":"ffd8ffe0","jpeg_eoi":"ffd9"}
```
`captured_images` 新行：`{"id":28,"filename":"capture_20261214_183912.jpg","source":"esp32_camera","created_at":"2026-12-14T18:39:12.757681"}`

> 旁证：板子在上传 query 里自带端侧推理结果 `device_label=cat & device_score=0.6114 & device_ms=3305 & device_model=catdog_mobilenet_v2`。
> 这是**端侧 catdog 模型**的输出，与本次云端 VLM 判断的是两件事，不能混用（第13周已登记"模型是 catdog，与场景语义不对题"）。

### 3.2 推理段

请求：`POST /api/infer_image`，Body `{"image_id":28}`（`image_id` 用上面 `captured_images.id`）
响应（`05_infer_resp.json`，HTTP 200，**21.99 s**）：
```json
{"success": true, "label": "环境正常", "score": 0.72, "status": "success",
 "model_version": "qwen3.8-max", "event_key": "evt_5c7a060ec2a267d6",
 "proactive_allowed": false, "already_asked": false, "result_id": 44,
 "elapsed_s": 21.85, "reason": "画面静态清晰，无人员移动或遮挡",
 "raw_text": "{\"label\":\"环境正常\",\"score\":0.72,\"reason\":\"画面静态清晰，无人员移动或遮挡\"}",
 "usage": {"prompt_tokens": 226, "completion_tokens": 566}}
```

`vision_results` 那一行（`06_vision_results_row.json`，原样）：
```json
{"id": 44,
 "image_path": "D:\\lesson\\xiaolin\\lesson-main (1)\\lesson-main\\week9_proactive_inquiry\\server\\static\\captured\\latest.jpg",
 "model_label": "环境正常", "model_score": 0.72, "model_version": "qwen3.8-max",
 "status": "success", "human_corrected_label": null, "corrected_at": null,
 "created_at": "2026-12-14T18:40:01.021356", "user_action": null, "action_at": null,
 "event_key": "evt_5c7a060ec2a267d6"}
```

日志：
```
[2026-12-14 18:40:01] INFO VLM infer | model=qwen3.8-max label=环境正常 score=0.7200 status=success 21.85s tokens={'prompt_tokens': 226, 'completion_tokens': 566}
```

### 3.3 反馈段：**这次没触发主动询问（规则上正确，但没演示到"遮挡→询问"）**

```json
GET /api/proactive_state?event_key=evt_5c7a060ec2a267d6
{"cooldown_s": 60, "cooling": false, "remaining_s": 0, "success": true}
```

`proactive_allowed=false` 的判定链（`app.py:1298-1303`）：
```python
_need_ask = (status == 'uncertain') or (label == '画面不可用') or (score < 0.7)
```
本次 `label=环境正常`、`score=0.72 ≥ 0.7` → `_need_ask=False` → 不弹"是否重拍"。

**这是正确分支，不是缺陷。** 但必须说明：**本次没有覆盖"画面不可用 → 主动询问 → 用户确认/忽略 → 冷却"那条路径**。那条路径此前（11-30）有用真机帧 + 真模型跑到过（`evidence/week09/REAL_20261130.md`，模型判"画面不可用" 0.99），但**不是本次这一条链**。

## 4. 追加：主动询问分支的验证（18:42–18:49）

上面 §3 那条链没走到"画面不可用 → 主动询问"。这一段是补的，**包含一次失败尝试和两处新发现的缺陷**。

### 7.1 尝试遮挡真机镜头：两次都没遮住（如实记录）

| 时间 | request | 图 | 说明 |
|---|---|---|---|
| 18:42:54 | `capture_20261214_184300.jpg`（6591 B，`id=29`） | `21_第二帧_184300.jpg` | 5.58 s 拿到图，**但画面是天花板灯管+立杆，没有被遮挡** |
| 18:47:12 | `capture_20261214_184717.jpg`（6591 B，`id=30`） | `22_第三帧_184717.jpg` | 5.63 s 拿到图，**仍未被遮挡**（和上一帧几乎同角度） |

**没遮住就是没遮住**，不写成"遮挡场景已验证"。

这两帧的推理值得一提（`13_vision_row_45.json`）：

```json
{"id": 45, "model_label": "设备异常", "model_score": 0.7, "model_version": "qwen3.8-max",
 "status": "success", "event_key": "evt_939ce0869132ef2f", "created_at": "2026-12-14T18:46:41.072492"}
```

模型把"天花板灯管+立杆"判成 **`设备异常` 0.70**。人工看图：画面里没有任何设备异常，这是**误判**。
而且 `score=0.70` 刚好卡在阈值上 —— 判定式是 `score < 0.7`，`0.70` 不满足，于是 `proactive_allowed=false`，连"低分待确认"都没进。

> 这条正好落在第8周红线上：**`0.70` 是模型自评把握度，不是现实正确率**。本次真值（人工看）是"环境正常"，模型答错。不写进任何"准确率"。

### 7.2 这次推理还暴露一个服务端缺陷：超时配置管不住实际耗时

```
18:43:22  客户端 POST /api/infer_image（curl -m 180）
18:46:41  服务端才返回（日志：VLM infer ... 198.43s）
          → 客户端 180 s 就断了，只拿到 HTTP 000
```

| 项 | 值 |
|---|---|
| 配置 | `VLM_TIMEOUT=120` |
| 实际 | **198.43 s**（`completion_tokens=2177`，模型自己写了很多） |
| 后果 | 客户端按 180 s 断开 → 什么都不显示；但服务端**照样把结果落了库**（id=45） |
| 缺陷性质 | `VLM_TIMEOUT` 传给 SDK 的 `timeout=` 并不能保证在 120 s 掐断；而客户端又各写各的等待值。**两侧窗口对不齐** |

这条**没有修**（改超时值需要重跑基线，且本次目标是取证），已登记为待修项。

### 7.3 用回放全黑帧验证 proactive 分支（**明确标注为注入**）

遮不住镜头，改用仓库里已有的真实全黑帧 `evidence/week09/replay_black_frame_20261001.jpg`（5427 B），
覆盖 `static/captured/latest.jpg` 后调推理。**这是回放注入，不是本次真机采集**，验证完已还原真机帧。

推理结果（`15_black_infer.json`）：
```json
{"label": "画面不可用", "score": 0.99, "status": "success",
 "event_key": "evt_804d5dcd9e5f52ef", "proactive_allowed": true, "already_asked": false,
 "result_id": 46, "elapsed_s": 3.1, "reason": "画面全黑，无任何可见内容"}
```

**`proactive_allowed=true`** —— 主动询问分支被正确触发。3.1 s 返回，与 11-30 那次（0.99）一致，可复现。

紧接着**重放同一帧**（`17_replay_infer.json`）：
```json
{"label": "画面不可用", "score": 0.99, "event_key": "evt_804d5dcd9e5f52ef",
 "proactive_allowed": false, "already_asked": true, "result_id": 47, "elapsed_s": 3.07}
```

**`already_asked=true`、`proactive_allowed=false`** —— 同一事件不重复打扰成立。这也顺带验了第12周"同一事件重放不重复提醒"的机制侧。

### 7.4 由此查出的第二个缺陷：`/api/proactive_state` 漏查事件级去重

修前（`16_proactive_state_after.json`，刚问过 `evt_804d5dcd` 之后立刻查）：
```json
{"cooldown_s":60,"cooling":false,"remaining_s":0,"success":true}
```
说"可以问"，但同一事件的 `already_asked=true` 会把它挡掉 → **前端会弹窗，弹了又被拒**。

根因：服务端有**两套并行去重**，而该接口只查了一套：

| 机制 | 存储 | 窗口 | 该接口修前是否查 |
|---|---|---|---|
| 全局冷却 | `proactive_state.cooldown_until` | 60 s（`PROACTIVE_COOLDOWN_S`） | ✅ 查 |
| 同事件窗口 | `proactive_state.asked_<event_key>` | 300 s（`PROACTIVE_EVENT_WINDOW_S`） | ❌ **没查** |

修法：接口接受 `event_key` 参数，取两者剩余时间的**较大值**。修后实测：

| 查询 | 返回 |
|---|---|
| `?event_key=evt_804d5dcd9e5f52ef`（刚问过） | `{"cooling":true,"remaining_s":200,"event_remaining_s":200}` ✅（`18_...asked.json`） |
| `?event_key=evt_5c7a060ec2a267d6`（没问过） | `{"cooling":false,"remaining_s":0,"event_remaining_s":0}` ✅（`19_...fresh.json`） |
| 不带 key（旧调用方） | `{"cooling":false,"remaining_s":0}` —— 行为不变，向后兼容（`20_state_no_key.json`） |

---

## 5. 判据逐条核对

| 判据（你给的） | 实测 | 结论 |
|---|---|---|
| 同一 `event_key` 串起 采集→推理→反馈 | 图 sha256 `5c7a06...` → `evt_5c7a060ec2a267d6` → `vision_results.id=44` → `/api/proactive_state` 可查该 key | ✅ **可复算验证**：`evt_` + sha256 前 16 位，三方（重算 / 推理响应 / 数据库行）完全一致。三帧各算各的，互不串号（`5c7a060e` / `939ce086` / `804d5dcd`） |
| 时间戳单调 | `18:39:03` 建单 → `18:39:03` 下发 → `18:39:09` 板子上传 → `18:39:12` 入库 → `18:39:13` 客户端拿到 → `18:39:39` 推理请求 → `18:40:01` 落库 | ✅ 单调递增 |
| `source=esp32_camera` | 响应体 `source=esp32_camera`；`captured_images.source='esp32_camera'`；日志 `from 192.168.31.137` | ✅ 三方一致 |
| 设备 IP 是 `192.168.31.137` | 上传那两条日志的 `from 192.168.31.137` | ✅ |

`event_key` 复算（脚本见 §7）：
```
image sha256    = 5c7a060ec2a267d663971d63f96841fe4585cf53b40b2876a0b2c27db67774e6
recomputed key  = evt_5c7a060ec2a267d6
infer event_key = evt_5c7a060ec2a267d6   match=True
db    event_key = evt_5c7a060ec2a267d6   match=True
```

## 6. 问题归因与修复清单（大纲要的分类）

| # | 分类 | 问题 | 证据 | 处理 |
|---|---|---|---|---|
| 1 | **服务端** | `REQUEST_TIMEOUT_S=5` 短于板子轮询周期（最坏 36 s），请求在板子来取前被判 `TIMEOUT` | §2 日志 `18:35:31 Timeout: marked 1 request(s)`；42 次轮询间隔统计 | **已修** → 45 s；等待窗口 30 s → 50 s；§3 修复后 10.2 s 跑通 |
| 2 | **服务端** | `/api/proactive_state` 只查 `cooldown_until`、不查 `asked_<event_key>`，与 infer 的事件级去重不一致 | §4.4 修前返回 `cooling=false`，而同一 key 的 `already_asked=true` | **已修**：接口支持 `event_key`，取两者剩余时间较大值；三组实测见 §4.4 |
| 3 | **服务端/配置** | `VLM_TIMEOUT=120` 未生效，实测 **198.43 s**；客户端与 SDK 两侧窗口对不齐 | §4.2 `18:43:22` 请求 → `18:46:41` 返回，客户端 180 s 已断 | **待修（已登记）**：本轮不擅改超时基线 |
| 4 | **模型** | 天花板灯管+立杆被判 `设备异常 0.70`，人工看是误判；且 `0.70` 卡在 `<0.7` 阈值外，连"低分待确认"都没进 | §4.1 `vision_results.id=45`；图 `21_第二帧_184300.jpg` | **记录**：真实误判，不改写；用来说明"分数不是正确率" |
| 5 | **模型/口径** | 板子自带 `catdog_mobilenet_v2` 端侧输出（`cat 0.6114`）与云端 VLM（`环境正常 0.72`）是两个模型，标签体系不同 | §3.1 上传 query | **记录**：不能互相印证，也不能合并成"识别准确率" |
| 6 | **交互（原缺口，已补）** | 首条链模型判"环境正常"，未走到"画面不可用→主动询问"分支 | §3.3 `proactive_allowed=false` | **已补**：§4.3 用回放全黑帧验到 `proactive_allowed=true` → 重放得 `already_asked=true`。注：该段为**回放注入**，非真机采集 |
| 7 | **画面质量** | 两次尝试遮挡镜头均未成功，真机帧始终是天花板 | §4.1 两帧图 | **如实记录**，未宣称"遮挡已验" |

## 7. 复算与复跑

```bash
# 复算 event_key（不依赖数据库）
python -c "
import hashlib
raw=open('evidence/week09/full_chain_20261214/07_真机图_capture_20261214_183912.jpg','rb').read()
print('evt_'+hashlib.sha256(raw).hexdigest()[:16])
"
# → evt_5c7a060ec2a267d6

# 复跑整条链（板子在线）
cd week9_proactive_inquiry/server && python app.py
curl -s -X POST http://127.0.0.1:5000/api/capture_image -H "Content-Type: application/json" -d "{}"
curl -s -X POST http://127.0.0.1:5000/api/infer_image  -H "Content-Type: application/json" -d '{"image_id":<上一步的 captured_images.id>}'
```

## 8. 本次未做（明确列出，不冒充已完成）

1. **真机遮挡没做成**——试了两次，镜头朝向固定，手伸不到，两帧都还是天花板（`21_`/`22_`）。proactive 分支是用**回放全黑帧**验的（§4.3），**不能算真机遮挡验证**。要真验：把板子转个方向对着墙或用手完全捂住，再跑一次 §3。
2. **`VLM_TIMEOUT` 与实际耗时不一致未修**（§4.2）。198 s 的超时会被客户端先断，得统一两侧窗口并重跑基线。
3. **"完整任务测试"的语音侧没并进来**——大纲说"语音、视觉和实体操作协同的中期版本"，本次只跑了视觉链。语音链在第5/6周目录，且板载麦克风未接（`evidence/week05`），无法在同一条链上真机串起来。
4. **实体按键没并进来**——同上，第3周按键反馈是独立目录，本次未在同一次任务里串起"按键→采集→推理→反馈"。
5. 板子自带端侧 `catdog` 模型与场景不对题（第13周已登记），本次未替换。
6. **本次新增的 3 行推理记录（id 44/45/46/47）里，只有 44 是本次真机帧，45 是本次真机帧（未遮住），46/47 是回放全黑帧**。三者混在同一张 `vision_results` 表里，事后若按 `model_version` 统计会混入回放数据 —— 这一点如实标注，未做清理。

## 9. 文件清单

| 文件 | 内容 |
|---|---|
| `00_baseline.json` | 跑前基线（`latest.jpg` 仍是 11-30 14:10 的 6075 B 旧图，md5 `fb1b4635`，远超 30 s 缓存窗） |
| `01_capture_req.txt` / `01_capture_resp_raw.json` | 第一次请求与失败响应（**保留**） |
| `02_run_before_fix.log` | 修复前服务运行日志（含 42 次轮询时间戳） |
| `03_capture_resp_full.json` | 修复后采集响应（含 base64 图） |
| `04_image_info.json` | 图片大小 / md5 / sha256 / SOI-EOI / mtime |
| `05_infer_resp.json` | 推理响应原样 |
| `06_vision_results_row.json` | `vision_results` 第 44 行原样 |
| `07_真机图_capture_20261214_183912.jpg` / `07_latest_同帧.jpg` | 同一张真机帧（两处 md5 均为 `3017849...`） |
| `08_flask_excerpt_1835_1849.log` | `flask.log` 该时间窗摘录（1398 行，原文件 21 MB 不入库） |
| `09_proactive_state.json` | 冷却状态查询结果（修前，无 event_key） |
| `10_vision_history.json` | `/api/vision_history?limit=3` |
| `11_db_rows.json` | 相关请求行 / 图片行 / 推理行 / 加速度计数 |
| `12_blocked_capture.json` / `14_blocked2_capture.json` | 两次"想遮没遮住"的采集响应 |
| `13_vision_row_45.json` | 模型误判那条（`设备异常 0.70`）原样 |
| `15_black_infer.json` / `17_replay_infer.json` | 全黑帧首次推理（`proactive_allowed=true`）与重放（`already_asked=true`） |
| `16_proactive_state_after.json` | 修前 `/api/proactive_state`（漏查事件级，`cooling=false`） |
| `18_/19_/20_state_after_fix_*.json` | 修后三组：已问过 / 没问过 / 不带 key |
| `21_第二帧_184300.jpg` / `22_第三帧_184717.jpg` | 两次真机帧（**均未遮住**） |
| `23_全黑帧_回放注入.jpg` | 回放注入用的全黑帧（5427 B），**不是本次真机采集** |