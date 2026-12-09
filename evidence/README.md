# 证据归档索引（evidence/）

> 本目录于 **2026-11-27** 从 `.gitignore` 解除忽略并纳入版本库。
> 原因：第18周验收要求「合并测试报告 + 原始留证」，若日志只留在本地某台机器上，
> clone 者无法核验任何结论。纳入后，`README.md` / `Audit_Fix_Report.md` 中的每条
> 结论都能在本目录找到对应原始文件。
>
> **纪律**：本目录只存放**运行时自动产生的原始文件**（串口日志、Flask 日志、HTTP 响应、
> 数据库查询输出）与**取证脚本本身**。不存放手写的"结论"文件；凡是人工总结，一律放在
> 各周 README 中并注明引用的文件名与行号。

## 目录与用途

| 目录 | 对应周次 | 内容 | 可核验的结论 |
| :--- | :--- | :--- | :--- |
| `week3/` | 第3周 | GPIO0 按键触发 / 取消的四源对照：串口日志 `serial_key*.log`、Flask 日志 `flask_week3.log`、DB 查询输出 `db_recent.txt` / `trigger_events_check.txt`、取消落库 `cancel_evidence_1404.txt` | 三态 LCD + ACK + `CANCELLED/cancelled_at`；触发→取消 < 1 s |
| `week03/` | 第3周（早期批次） | `flash_week03.log`（烧录）、`serial_key.log`（COM4 串口原始） | 固件烧录成功、按键事件真实上送 |
| `week05/` | 第5周 | `README.md`（本目录说明）、`e2e_week5_20261130.json` / `.png`（端到端真实往返）、`asr_20261130_*.wav`（8 段原始录音）、`case_silence.*`、`case_asr_unavailable.*`、`fake_mic_*` | 录音 2.56 s → Vosk 离线 ASR **0.919 s** → 文本「查看最新数据茶」→ SAPI TTS **0.194 s** → 页面播报；静音/模型缺失两条异常路径有可理解提示。**拾音为电脑麦克风/注入音频，非板载 I2S** |
| `week11/` | 第11周 | `README.md`、`w11_context.json`、`w11_context.png` | `/api/context` 真实响应：原始观测 / 已知事实 / 待确认三层分离，`rule_version=v1.0`；遮挡类只报「画面不可用」不升级为危险 |
| `week07/` | 第7周 | `REAL_DEVICE_20261102.md`、`serial_wifi_test.log`、`flash_COM4_20261029.log`、`build_20261029.log` | 9,434 B 真实 JPEG、SOI/EOI 完整、SHA256 校验 |
| `week14/` | 第14周 | `flask_week14.log`、`serial_week14.log`、`serial_retransmit_excerpt.txt`、`db_check.txt`（11-02 当时快照）、`db_recheck_20261127.txt`（11-27 复核）、`sensor_history_week14.json`、`serial_brownout_before_fix.txt` | 断网 89 s、队列峰值 23/90、23/23 补传、真实补传 19 条 0 丢失 |
| `week04/` | 第4周 | `verify_llm_nlp.py`（可复跑）、`llm_real_cases_20261127.txt`（本机 Ollama）、`llm_cloud_cases_20261127.txt`（云端网关） | 两轮真实模型：本机 `qwen3.8:27b` 3/4 通过（含糊 5 次 query 3 / 追问 2）；云端 `qwen3.6-flash` 4/4 通过（含糊 5 次 ask 3 / query 2 → **换模型后不稳定仍在**） |
| `week08/` | 第8周 | `verify_vlm_real.py`（可复跑）、`vlm_real_cases_20261127.txt`（真实 HTTP 响应原文） | 真实视觉模型 `qwen3.8-max`：设备实拍纯黑帧判「画面不可用 0.99」；3 张正常样例判「环境正常 0.92」；模型名不存在→502 且落库 `failed`；无图→404。**6/6 通过**，运行位置为云端网关 |
| `week13/` | 第13周 | `verify_cloud_and_fallback.py`（可复跑）、`cloud_infer_cases_20261127.txt`、`device_infer_20261130.txt`（板端 ESP-DL 8 次上传）、`verify_device_vision_isolation.py` + `device_vision_isolation_20261130.txt`、`capabilities_table.txt`、`w13_dev_infer_capability.png`、`assertions.json` | 云端 `source=cloud` 真跑通（6.69 s）、`infer_image` 真实推理（3.26 s）、断网回退 `local_near_edge` + `offline_mode=true`（**4/4**）；**板端 ESP-DL 推理 8 次全部成功**（`label=cat`、3299–3346 ms）；**视觉结果与加速度规则已分源**（`device_vision` vs `device_inference`，**5/5 PASS**）；能力表双状态渲染 **14/14 PASS** |
| `week09/` | 第9周 | `verify_cooldown.py`、`proactive_cooldown_VERIFY.txt` | 冷却由服务端裁决：6/6 判据通过，杀进程重启后仍生效 |
| `batch1/` | 2026-10-29 全仓复核批次 | `week11_flask_tail200_batch1_20261029.log`、`week13_flask_tail200_batch1_20261029.log`、`scripts/*.py` | 「云路径 0 次执行」的直接证据（日志中仅 `DEEPSEEK_API_KEY is empty`，无 `OpenAI client initialized`） |

## 文件分类说明（避免误读）

`week3/` 下文件较多，实际是两类，验收时请区分：

1. **原始留证**（可直接引用的机器输出）：
   `flask_week3.log`、`flask_stdout.log`、`flask_stderr.log`、
   `serial_key.log`、`serial_key_cancel*.log`、`serial_events.txt`、`raw_window.txt`、
   `db_recent.txt`、`trigger_events_check.txt`、`cancel_evidence_1404.txt`、`table_cols.txt`。
2. **取证过程输出**（当时为定位问题而跑的 `grep` / 状态打印，属"怎么查到的"而非"结论"）：
   `headings.txt`、`mdsizes.txt`、`call_sites.txt`、`mainloop_map.txt`、`who_serves_5000.txt`、
   `git_*_state*.txt`、`tag_obj_*.txt` 等。
   这类文件保留是为了让复核者能重走排查路径，**不作为能力证据单独引用**。

## 数字口径对照（为什么"19 条"和"28 条"都对，但不是同一件事）

第14周的数字在不同文档里出现过 19 / 20 / 23 / 28，容易被误认为前后矛盾。实际是三类不同的东西，
`week14/db_recheck_20261127.txt` 可直接复核：

| 数字 | 含义 | 出处 |
| :--- | :--- | :--- |
| **23** | 断网期间进入板端环形队列的**条数**（`queue` 峰值 23/90），随后 23/23 全部发出 | `serial_retransmit_excerpt.txt`、`README.md` §5.1 |
| **19** | 10:37:04–10:38:17 那一轮断网中，**真实设备**产生且被判为 `recovered` 的记录（DB id 16–34） | `db_recheck_20261127.txt` 逐条表 |
| **20** | 截至 2026-11-27，库里 `data_origin='device'` 的 `recovered` 总数 —— 比 19 多出的 1 条是 id=48（11:05:28 另一次短断网） | 同上 |
| **28** | 库里 `recovered` 总行数 = 20（device）+ 9（`simulated`）− 1；**`simulated` 的 9 行是取证脚本注入，不得计入实机成果** | 同上，脚本末尾有专门提示 |

> 结论：对外只能引用 **19 条（单轮实测）** 或 **20 条（含另一次短断网）**，
> 且必须说明"另有 9 条为注入数据，已单独标注"。把 28 当成实机补传数是错的。

## 未纳入本目录的证据（说明原因，不隐瞒）

| 证据 | 现状 | 原因 |
| :--- | :--- | :--- |
| 数据库本体 `sensor_data.db` | 未入库 | 体积大、可由 `.py` 脚本重建；库内数据已通过 `db_check.txt` / `sensor_history_week14.json` 逐条导出 |
| 第16周同伴测试现场记录 | 仅 README 文字，无录屏/埋点 | 当时未录，事后无法补拍；已在 `week16_usability_test/README.md` 如实标注 |
| ~~真实模型推理日志~~ | ✅ **已补齐（2026-11-30 更正）** | 此前本表写"不存在"是因为 2026-11-27 之前 `DEEPSEEK_API_KEY` 为空、`ENABLE_MOCK_VISION=True`。现已接入真实模型并归档：第4周 `week04/llm_real_cases_20261127.txt`（本机）+ `llm_cloud_cases_20261127.txt`（云端）；第8周 `week08/vlm_real_cases_20261127.txt`（6/6）；第13周 `week13/cloud_infer_cases_20261127.txt`（4/4）+ `device_infer_20261130.txt`（板端 8 次） |
| 板载麦克风音频 | **仍不存在** | I2S 音频链路未打通。第5/6周已改为「电脑麦克风 → 服务端 Vosk ASR → 本机 SAPI TTS」的真实链路，有 WAV 与 JSON 留证（见 `week5_voice_agent/server/static/audio/`、`week6_voice_interaction/server/static/audio/`），但那是**电脑麦克风**，不是板载麦克风 |

## 第5/6/11/16/17/18 周的证据位置（2026-11-30 补充）

此前本索引漏了这几周，导致 README 引用的路径在 `evidence/` 下找不到。现明确如下：

| 周次 | 证据在哪 | 说明 |
| :--- | :--- | :--- |
| 第5周 | **`week05/`（已入库，17 文件）** | 2026-11-30 从 `server/static/audio/` 复制归档，含 8 段 WAV 与全部 JSON/PNG 用例；课程原始话样在 `week5_voice_agent/sample_audio/` |
| 第6周 | `week06/`（16 文件：`latency_samples.json` 时延样本、`RERUN_AFTER_FIX_20261130.md`、取消/迟到截图） | 时延结论全部可在此复核 |
| 第11周 | **`week11/`（已入库）** | 2026-11-30 补建；含 `w11_context.json`（三层结构原文）与截图 |
| 第16周 | `week16_usability_test/`（`session_tool.py` + `README.md`） | **无真人样本**，`data/` 被 gitignore；真人测试未做，不编数据 |
| 第17周 | `week17_migration/`（模块 + 8 单测 + `regression.py`） | 单测与前后对照可复跑；"本人解释+独立小改动"未做 |
| 第18周 | `week18_acceptance/report.json`（真机 3/3 PASS） | 验收运行器原始输出；"现场答辩"未做 |

> 命名不一致说明：第3周同时存在 `week3/`（95 文件，主证据）与 `week03/`（2 文件，早期批次）。
> 两者**不是重复**：`week3/` 是按键触发/取消的四源对照，`week03/` 是更早一次烧录与串口的原始日志
> （`flash_week03.log` 523 KB / `serial_key.log` 3.4 MB，与 `week3/flash_week3.log` md5 不同）。
> 保留两者是为了让复核者能对照"同一功能两次不同调试尝试"。
