# 第9周 提交说明：视觉事件触发主动询问

> 目录：`week9_proactive_inquiry/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**C（交互逻辑可跑、冷却已服务端化并实测 6/6；视觉在 2026-11-27 改为可配置真实模型，同源代码已在第8周实测 6/6，但本周未单独留证）**

## 1. 本周解决什么问题

画面不可用时，系统应**主动**问一句"是否重拍"，并且**尊重**用户的选择：
拒绝之后不许反复打扰。

## 2. 运行方式

```bash
cd week9_proactive_inquiry/server
pip install -r requirements.txt
cp .env.example .env          # PROACTIVE_COOLDOWN_S 默认 60
python app.py                 # 0.0.0.0:5000
```

## 3. 本周改动：冷却从"前端计时"改为"服务端裁决"

原先 `ignore` 之后的 60 s 冷却只写在浏览器 `localStorage` 里，换标签页、换设备、清缓存即可绕过，
不满足大纲"补上确认、忽略与冷却时间"。

现在：

| 环节 | 改动 |
| :--- | :--- |
| 存储 | 新增表 `proactive_state(key, value, updated_at)`，键 `cooldown_until` |
| 写入 | `POST /api/record_user_action` 且 `action=ignore` 时写 `now + PROACTIVE_COOLDOWN_S` |
| 裁决 | 新增 `GET /api/proactive_state` → `{cooling, remaining_s, cooldown_s}` |
| 前端 | `showProactiveInquiry()` 弹窗前先问服务端；`ignore` 后用服务端返回的 `cooldown_until` 校准本地计时 |

前端 `localStorage` 只作**显示**用途，不再是判据。

## 4. 当堂验证怎么做

1. 触发一次低置信度推理 → 弹出"是否重拍"；
2. 点"忽略"→ 立即再触发一次 → **不应再弹**，页面显示"冷却中（剩余 N 秒）"；
3. 换一个浏览器（或清 localStorage）再触发 → 仍不弹（这就是服务端裁决的意义）；
4. 等冷却结束 → 可以再弹一次；
5. 点"重拍"→ 不进入冷却，可以立刻重试。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| 冷却 6 项判据全部通过（真实 HTTP，非 test_client 桩） | `evidence/week09/proactive_cooldown_VERIFY.txt`（脚本 `evidence/week09/verify_cooldown.py` 可复跑） |
| 复跑命令 | `cd week9_proactive_inquiry/server && python ../../evidence/week09/verify_cooldown.py` |
| 进程重启后冷却仍生效 | 2026-11-27 手工复验：重启后 `remaining_s=36`（同批操作记录见上表脚本输出） |

## 6. 与大纲的差距（不隐瞒）

- **视觉默认仍是 `MOCK-V1`**（注：12-14 实测已配 `VLM_MODEL=qwen3.8-max` 走真实模型，见 §7；本条描述的是"未配置时"的默认行为）：不配 `VLM_MODEL` 时标签与分数为合成值。
  2026-11-27 已改为可配置真实模型（与第8周同源代码，第8周实测 6/6）。
  **12-14 已补上本周的真实视觉真机记录**：`evidence/week09/FULL_CHAIN_20261214.md`
  （`model_version=qwen3.8-max`，真机帧 → `环境正常 0.72`；回放全黑帧 → `画面不可用 0.99`）。
  但注意这是**用户自配的云端 VLM，不是教师授权基线、也不是端侧推理**，分数未校准。
- 前端改动**未经浏览器自动化验证**（本环境无麦克风/摄像头链路），只做了 API 层实测 +
  代码层核对；页面上的倒计时显示需人工看一眼。
- ~~第9周中期验收所需的"完整任务测试原始记录"：`week16_usability_test/README.md` 的第9周列
  是定性观察，不是当天的原始记录。~~
  → **2026-12-14 18:35–18:49 已补**：`evidence/week09/FULL_CHAIN_20261214.md`，真机跑通
  `采集(20261214_183903_E33585) → 推理(evt_5c7a060ec2a267d6, 环境正常/0.72) → 反馈`，
  请求体/响应体/`vision_results` 行/时间戳原样归档。**仍缺**：真机遮挡（两次没遮住，
  proactive 分支用回放全黑帧验，已标注注入）、语音侧与实体按键侧未并入同一链。

## 7. 2026-12-14 真机复跑时修掉的缺陷

| # | 缺陷 | 证据 | 处理 |
|---|---|---|---|
| 1 | `REQUEST_TIMEOUT_S=5` 短于板子轮询周期（42 次实测：中位 2 s / p90 4 s / **最坏 36 s**），capture 请求在板子来取前就被判 `TIMEOUT` | 18:35:25 建单 → 18:35:31 已 `Timeout: marked 1 request(s)`；板子 18:35:31 来取时已无 `PENDING` | **已修**：超时 5 s→45 s，客户端等待 30 s→50 s；修后 10.2 s 跑通 |
| 2 | `/api/proactive_state` 只查 `cooldown_until`、不查 `asked_<event_key>`（两套并行去重只查了一套） | 刚问过 `evt_804d5dcd` 后该接口仍返回 `cooling=false`，而 infer 返回 `already_asked=true` | **已修**：支持 `event_key`，取两者剩余时间较大值；不带 key 时行为不变 |
| 3 | `VLM_TIMEOUT=120` 未生效，实测 **198.43 s**；客户端 180 s 先断开，服务端仍落库 | 18:43:22 请求 → 18:46:41 返回（`completion_tokens=2177`） | **待修（已登记）**：两侧窗口需统一后重跑基线 |

> 修后第9周原有断言 `week09_proactive_modal` 仍 **17/17 PASS**（18:52 重跑）。

---
**复现所需**：Python 环境（API 层验证）；浏览器（页面交互验证）。
