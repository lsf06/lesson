# 第7周 按需拍照 · 真机复验 + 第8周真实 VLM 现状（2026-11-30）

## 1. 本次实时拍照（真机）

| 项 | 实测 |
|---|---|
| 固件 | `week13_14_15_edge_inference`（含 Week7 `action=capture` 分支），2026-11-30 09:11 烧录 |
| 板子 | ESP32-S3-EYE，MAC `94:a9:90:1c:6f:88`，IP 10.1.41.175，COM4 |
| 触发 | 浏览器通道 `POST /api/capture_image`（空 JSON），服务端创建 `capture` 请求 `20261130_091217_83657A` |
| 板端回传 | `Image saved from ESP32: capture_20261130_091217.jpg (8721 bytes)`（09:12:17） |
| 浏览器侧耗时 | **1.05 s** 拿到图（`source=esp32_camera`，`success=true`） |
| 图片校验 | 8,721 B，320×240，SOI `ffd8` / EOI `ffd9`，SHA256 `03365D98429533785683BFFDC899F61DD989BF77BFAA8F12A76AB8142C2200C6` |
| DB | `captured_images` 新增 id=2，`source=esp32_camera`，`created_at=2026-11-30T09:12:17` |
| 旧图对照 | 上一张为 `capture_20261102_103858.jpg`（5,723 B），**本次文件是新文件、大小/哈希都不同**，不是复用 `latest.jpg` |

> 证据文件：`evidence/week07/REAL_CAPTURE_20261130.{json,log}`、图片 `week13_14_15_edge_inference/server/static/captured/capture_20261130_091217.jpg`。
> 页面同时显示 `captured_at`，且服务端对"复用 30 s 内缓存图"的分支返回 `success=false, source=recent_cache`（红线修复仍在）。

## 2. 第8周真实 VLM：本轮**无法复现**（必须如实记录）

对上面这张真图调用 `POST /api/infer_image`：

```
HTTP 502 in 1.96s
{"success": false, "error": "model_infer_failed",
 "detail": "Error code: 429 - Your token-plan quota has been exhausted. (insufficient_quota)",
 "model_version": "qwen3.8-max"}
```

- 服务端行为**符合 v1.4 的约定**：真实推理失败 → 502 + `vision_results` 落 `status=failed`、**不写标签/分数**（不会静默回退 MOCK）。DB 新增 id=4：`model_label=None, model_score=None, status=failed`。
- `vision_results` 里 11-27 的两条成功记录（`qwen3.8-max`，0.92/0.95）仍在库里，但**那是历史记录**，本轮没有新的成功推理。
- 原因：`week13_14_15_edge_inference/server/.env` 里阿里云 token-plan 网关的额度已耗尽（429 insufficient_quota）。

**因此：v1.4 里"视觉已接真实模型 6/6"只能算 2026-11-27 的历史证据，当前环境不可复跑。** 需要用户二选一：
1. 换一个有效额度的 API Key / 教师授权端点（改 `.env` 的 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `VLM_MODEL` 即可，无需改代码）；
2. 或使用本机 Ollama 视觉模型（本轮正在尝试 `qwen2.5vl:3b` 本地拉取，见 `evidence/week08/LOCAL_VLM_20261130.md` 的后续记录）。

## 3. 对第9周的影响（提前说明）

第9周"画面不可用 → 主动询问"依赖同一个视觉推理结论。只要第8周的 VLM 不可用，第9周的"真实模型触发"就无法在本轮复现；此时页面只能走"采集成功但无法判断"的分支。等模型可用后再补一次端到端（脚本已备：见 `week9_proactive_inquiry/` 与 `evidence/week09/`）。
