# 第18周：系统成果归档与真实复盘报告

> **本目录是第18周的归档与复盘文档部分。** 同周另有 `week18_acceptance/`，是可执行脚本（`acceptance_runner.py` + `report.json` 三用例结果）。
> 两者合起来才是第18周完整交付：脚本负责现场复跑，本目录负责讲清运行环境、能力清单与未做项。

> 归档日期：2026-10-23 ｜ 最终版本：v1.0-final（代码目录 `week13_14_15_edge_inference`；**2026-10-29 补打本地 tag，2026-11-02 已 push 远端**）
> 归档原则：**以代码、日志、数据库原始记录为准。凡拿不出证据的能力，一律不计入"已完成"。**
>
> **⚠️ 2026-12-15 网段注记**：本文多处写「实测地址 `10.1.41.43:5000`」「板子 IP `10.1.41.149`」「SSID `431`」，
> 都是 **2026-10~11 当时的现场值**，属实测记录，原样保留不改。当前环境为 Wi-Fi `Xiaomi_037C` +
> 本机 `192.168.31.214`（板子 `192.168.31.137`），两个网段不可互通。
> 另外第 40 行提到的 `https://123.58.43.162:8443` 数据面是早期通道，**当前公网入口是**
> `http://123.58.43.162/groups/linsufan/`（Basic 认证），详见 `README.md` 附录 B 与 `evidence/week01/VPS_CONSOLE_20261210.md`。

> ### ⚠️ 2026-12-10 更正声明（重要，请先读）
>
> 本文主体写于 **2026-10-23**，当时很多能力确实还没做。之后经 11-27 / 11-30 / 12-09 / 12-10 多轮补齐，
> **本文部分结论已经过时，与仓库其它文档相反**。为避免批改时被自相矛盾的表述误导，集中更正如下，
> 正文对应位置也已就地标注：
>
> | 本文旧结论（10-23 时点） | 现在的事实（有证据） | 证据 |
> | :--- | :--- | :--- |
> | 「视觉为模拟，`ENABLE_MOCK_VISION=True`」 | **已走真实云端 VLM**。`ENABLE_MOCK_VISION` 改成「有没有配 `VLM_MODEL`」的条件量，配了就调真模型；真跑 `qwen3.8-max` 第8周 6/6、第9周真机帧、第13周 4/4 | `evidence/week08/vlm_cloud_cases_20261130.txt`、`week08_correction.mjs` 18/18 |
> | 「无真实云端，`DEEPSEEK_API_KEY is empty`」 | **11-27 起已接阿里云 token-plan 兼容网关**（语言 `qwen3.6-flash`、视觉 `qwen3.8-max`）。注意：**不是教师授权端点**，且 11-30 后额度耗尽（429） | `evidence/week04/llm_cloud_cases_20261127.txt`、`evidence/week13/cloud_infer_cases_20261127.txt` |
> | 「端侧非模型，`main.c:406 device_infer_accel()`」 | **板端已跑真 ESP-DL 量化模型** `catdog_mobilenet_v2.espdl`（2,372,240 B，`EMBED_FILES` 嵌入），真机 8 次成功（`label=cat`，3299–3346 ms）。**但标签是 cat/dog，不是课程场景标签** | `evidence/week13/device_infer_20261130.txt`、`esp32_firmware/main/inference.cpp` |
> | 「Web 控制台未上公网」 | **已上公网，且线上是第13–15周的完整控制台**：`http://123.58.43.162/groups/linsufan/` 的 `/` 返回 **108,744 B**、34 路由、8 面板，`/api/count → 670`，库里 **759 行真实采集**，无头 Chrome **15/15 PASS**。<br>⚠️ **当天上午那版是错的**（只上了第1周 16 KB 简易页 + 12 条脚本灌的测试数据），已被推翻。<br>**但云端模型在线上仍不可用**——平台「不许出网」，语言走规则引擎、视觉走 mock，页面横幅自述。其余周的 Flask 版仍不能直接上（无 flask、不装依赖） | `evidence/week01/VPS_CONSOLE_20261210.md`（现行全文）、`VPS_LIVE_20261210.md`（第1周简易版，已被取代） |
> | 「第6周首次反馈中位 **8 ms**」 | **8 ms 是规则引擎路径**；配上云端 LLM 后**中位 105 ms**（历次 105–110，n=6）。两套口径在所有文档里都分开列 | `evidence/week06/RERUN_AFTER_FIX_20261130.md` |
> | 「第6周澄清只有单轮，未单独用例」 | **已补有限多轮澄清并修掉「假放弃」缺陷**，18/18 断言 PASS | `tools/ui_evidence/cases/week06_clarify.mjs` |
> | 「人工纠正只有接口，无 UI 验证」 | **已做浏览器级验证 18/18**：真实点击推理→纠正→原生 `prompt` 应答→落库→读回；核心断言「模型原判未被覆盖」 | `tools/ui_evidence/cases/week08_correction.mjs` |
> | 「浏览器取证未成体系」 | **`tools/ui_evidence/` 12 个用例 / 196 条断言全绿**，一条命令可复跑：`node tools/ui_evidence/run.mjs all` | `evidence/ui_evidence/summary.md` |
>
> **仍然没做的（没有因为上面这些就更进一步夸大）**：教师授权模型端点（现用商用网关）、
> 分数校准、模型判断对错的人工标注基准、板载 I2S 麦克风、GNSS 器件、MAX30102、
> 物理拔网线断网、第16周第二轮对照、现场验收与答辩。

---

## 1. 原型运行环境与接口索引

| 项目 | 实际情况 |
| :--- | :--- |
| **硬件** | ESP32-S3-EYE（OV2640 摄像头 + QMA6100P 加速度计 + GPIO0 按键 + 板载 LCD） |
| **运行位置** | 局域网内 PC 上的 Flask（`0.0.0.0:5000`，实测地址 `10.1.41.43:5000`），板子经 Wi-Fi（SSID `431`）直连 |
| **数据存储** | SQLite `server/sensor_data.db`，7 张表：`accelerometer` / `collection_requests` / `trigger_events` / `captured_images` / `vision_results` / `source_states` / `user_preferences` |
| **启动方式** | `python server/app.py`（启动时自动 `init_db()` 建表） |
| **注意** | **已通过本地中转成功接入公网 VPS**：`https://123.58.43.162:8443`，`POST /api/data → 201`（`id=10–48`，同机 `week1_vps_upload/server/flask.log` 共 39 条 201）、`GET /api/data → count=42`。这两条为**引用** `week1_vps_upload/README_SUBMIT.md` 0.7 节与同机 `flask.log` 的既有记录——**本次未重新登录复验（未起 Flask）**，201/count=42 引用同机 `flask.log` 既有记录；`.env` 存在（`VPS_USERNAME`/`VPS_PASSWORD` 非空，797 B），复验需起服务并消耗 VPS 请求，留待现场验收。本次只做了**未鉴权只读探活**：`GET /api/vps_history → 401`（26ms，说明服务在线且要求 Bearer）。**Web 控制台仍只跑在本机局域网** `10.1.41.43:5000`，无自有域名、无生产级 TLS 终止、无 gunicorn/nginx/systemd，见第 5 节 |

### 核心复用接口

| 能力 | 真实位置 | 说明 |
| :--- | :--- | :--- |
| 端侧容错 | `main.c` 的 `cache_enqueue()` | 定长环形队列 `CACHE_QUEUE_SIZE = 20`，满队列丢弃最旧并打印 `QUEUE FULL, dropped oldest record` |
| 并发幂等 | `app.py` 的 `/api/upload` | `BEGIN IMMEDIATE` 显式事务，对同一 `request_id` 串行化校验后再写入 |
| 交互状态机 | 前端 `checkOfflineStatus()` + `source-card-delay` | 每 15s 轮询 `/api/offline_status` 的 `offline_mode` / `banner_text`；补传标记按服务端 `delivery_status` 渲染 |
| **命名更正** | — | 仓库中**不存在** `is_device_offline` / `recent_retransmit_count` 这两个变量，实际实现即上述两处 |

---

## 2. 可运行原型（真实成立、可当场复现）

| # | 能力 | 证据（可核验） |
| :--- | :--- | :--- |
| 1 | 周期性采集与上传（第1周） | QMA6100P I2C 读取，5Hz HTTP POST；`flask.log` 中来自板子 IP `10.1.41.149` 的请求累计 3.6 万（周3）→ 17.9 万条（周13） |
| 2 | 按键触发 + 本地反馈 + 远端 ACK（第3周） | `trigger_events` **203 条**真实记录（周10 起 230 条），`acknowledged_at` / `cancelled_at` 均有值 |
| 3 | 请求下发 / 回执 / 状态机（第2周） | 板子对 `/api/pending_request` 轮询 **47,207 次**；`collection_requests` 中 PENDING / RECEIVED / COMPLETED / CANCELLED / EXPIRED 五种状态均有真实记录 |
| 4 | 按需拍照并落盘（第7周） | `server/static/captured/` 共 **59 张 jpg**，单张 3–8KB 且大小互不相同，人工查看确认为真实场景（室内天花板/货架），非占位图 |
| 5 | 多源状态与"观测时间 vs 接收时间"分离（第10周） | `source_states` 4 行：sensor / network / camera 为真实源；GPS 明确标注 `回放数据-仅供演示（无真实GNSS硬件）` |
| 6 | 用户偏好记录与回退（第12周） | `user_preferences` 3–9 行，含 `config_version` 递增与 `_RESET_` 记录 |
| 7 | 重复 / 过期任务拦截（第15周） | `flask.log`：**229 条** `Duplicate upload ignored`、**3 条** `Task expired receipt recorded`（含 `W15_EXPIRED_TEST`）；DB 中对应 `EXPIRED` / `CANCELLED` 记录 |
| 8 | 断网缓存与恢复补传（第14周） | 见第 3 节，**19 条带双时间戳的真实补传记录** |
| 9 | 点击采集 3 秒倒计时（第17周） | `templates/index.html` 第 578–611 行 `REQ_COUNTDOWN_S=3` / `startReqCountdown()` / `stopReqCountdown()` |

---

## 3. 第14周"断网补传"证据（本次归档新增）

**数据来源**：`D:\esp\lesson-main\week13_14_edge_inference\server\sensor_data.db`（当时的实测环境，非当前仓库内被测试脚本重写过的空库）。
**导出文件**：`week18_final_acceptance/evidence/week14_retransmit_records_20261021.csv`（全部 32 行，含 `delay_s` 与 `is_backfill` 列）。

| 观测项 | 实测值 |
| :--- | :--- |
| 记录总数 | 32 行（`device_id = group01_esp32s3eye`，真实板子 ID） |
| 带 `retransmit_ts` 的补传记录 | **19 条** |
| 补传延迟 `retransmit_ts - original_ts` | 最小 **4 s**、中位 **29 s**、最大 **62 s**（其中 >30 s 共 9 条） |
| 补传到达形态 | 19 条集中落在 `19:38:44 – 19:38:51` 之间一次性涌入（另有 2 条长延迟分别落在 19:42:10、19:53:31） |
| 原采样间隔 | `original_ts` 逐条相差 **4 s / 5 s**，说明是离线期间按原采样节奏排队，恢复后**按原顺序补传**，未被打乱或合并 |
| 恢复后的实时数据 | 13 条 `retransmit_ts = 0` 的记录，从 `19:38:55` 起恢复，采样值为真实重力分量（≈ -0.73 / 0.41 / -1.06） |

**结论**：设备在断网期间确实把观测写入本地环形队列，恢复后携带 `original_ts` 补传，服务端按原观测时间入库 —— 大纲"恢复后旧数据不冒充实时"的要求在**数据层面成立**。

**必须同时说明的局限（不隐瞒）**：该次实测所用构建早于 `delivery_status` 判定逻辑，因此这 19 条的 `delivery_status` 字段全部为 `live`（并非 `recovered`）。也就是说，**补传行为本身有数据铁证，但前端"📦 已接收（补传）"橙色标签的呈现未在这次数据中留痕**，属于"能力已实现、UI 标记待补验一次"。

---

## 4. 逐项状态清单（含已补与未做，绝不隐瞒）

> 本表初写于 2026-10-29，当时多项确实未做。后续版本逐条补齐，现按「✅ 已补（日期+证据）/ ⏳ 未做（需外部条件）」标注，**不删除历史条目**，以便对照「什么时候补的、凭什么补的」。

| 周次 | 大纲要求 | 实际情况 | 证据 |
| :--- | :--- | :--- | :--- |
| 4-6 | 真实语音输入 → 文本任务 → 语音输出 | ✅ **已补（2026-11-30）**：改为「电脑麦克风 → `POST /api/asr`（本机 Vosk 离线中文模型）→ 任务 → `POST /api/tts`（本机 SAPI 合成）」的自建链路，**有 8 段 WAV 与 JSON 留证**。端到端实测：录音 2.56 s → ASR 0.919 s → 文本「查看最新数据茶」→ TTS 0.194 s。**仍非板载 I2S 麦克风**（页面已标注运行位置） | `evidence/week05/`（17 文件，含 `e2e_week5_20261130.json`）；`week5_voice_agent/README_SUBMIT.md` §5 |
| 4 / 13 | 接入授权语言服务、真实云端增强 | ✅ **已补（2026-11-27 / 11-30）**：接入阿里云 token-plan 兼容网关（`qwen3.6-flash` 语言、`qwen3.8-max` 视觉），第4周云端 4/4、第13周云端 4/4 真跑通。**但不是教师授权端点**；云额度 11-30 已耗尽（429），只能引用当时响应原文 | `evidence/week04/llm_cloud_cases_20261127.txt`、`evidence/week13/cloud_infer_cases_20261127.txt` |
| 8-9 | 接入真实模型推理 | ✅ **已补（2026-11-27）**：`ENABLE_MOCK_VISION` 改为「是否配置了 `VLM_MODEL`」的条件量，mock 块整体替换为 `_real_infer()`（OpenAI 兼容多模态，图片 base64 进请求体）。真实推理异常时返回 **502 并落库 `status='failed'`**，不伪造标签/分数。第8周 6/6、第13周 4/4 通过 | `evidence/week08/vlm_real_cases_20261127.txt`、`evidence/week08/verify_vlm_real.py` |
| 13 | 目标端真实推理 | ✅ **已补（2026-11-30）**：ESP32-S3 上跑 ESP-DL 量化模型 `catdog_mobilenet_v2.espdl`（2,372,240 B，`EMBED_FILES` 嵌入），真机 8 次全部成功（`label=cat`，3299–3346 ms）。**但标签是 cat/dog，不是课程场景标签**，只能证明端侧推理链路已通 | `evidence/week13/device_infer_20261130.txt`；`esp32_firmware/main/inference.cpp`、`CMakeLists.txt` |
| 9 | 主动询问需含"冷却时间" | ✅ **已补（2026-11-27，12-09 补浏览器级）**：冷却由前端 `localStorage` 改为**服务端强制**（`proactive_state` 表 + `GET /api/proactive_state`），换浏览器/清缓存不可绕过；真实 HTTP 6/6 判据通过。2026-12-09 补浏览器级 **17/17**：弹窗三选一真实点击、冷却期内不再弹、纠错不覆盖模型原判。**过程中查出 2 个真缺陷**：`/api/correct_label` 自死锁卡 11 s（已修）、取证工具未处理原生 `prompt()` 致页面线程卡死（已修） | `evidence/week09/`（`assertions.json`）；`tools/ui_evidence/cases/week09_proactive.mjs` |
| 6 | 测量"输入结束到首次反馈"时延 | ✅ **已补（2026-11-30，2026-12-10 更正数字）**：页面 `performance.now()` 四处埋点，真实无头 Chrome 采 6 快 + 3 慢。**8 ms 是规则引擎（无 LLM）路径**；配上云端 LLM 后**首次反馈中位 105 ms**（历次 105–110，n=6）。慢意图（服务端等设备）**10154.5 ms**，HTTP 往返中位 2.5 ms。**语音一路用注入 shim，不能当 ASR 时延** | `evidence/week06/latency_samples.json`、`RERUN_AFTER_FIX_20261130.md` |
| 8 | 模型分数校准 | 未做校准；仅做到"不把未校准分数写成正确率" | — |
| 8 | **人工纠正 UI** | ✅ **已补（2026-12-10）**：浏览器级 18/18 断言 PASS。真实点击推理 → 真实云端 `qwen3.8-max`（断言 MOCK 横幅不存在）→ 真实点击纠正 → 原生 `prompt` 自动应答 → 落库 → `/api/vision_history` 读回。核心断言「**模型原判未被覆盖**」（`model_label/score` 前后逐字段一致 → 误判可追溯）+ 输入/结果/反馈三方对应同一张图。**边界**：本机未接板子，拍照前置响应为 CDP 注入，页面须自报「预存图片（回放）」；纠正标签由用例指定，不代表模型判错 | `tools/ui_evidence/cases/week08_correction.mjs`；`evidence/week08/assertions.json`、`correction_triple.json`；`week8_vision_feedback/README.md` §4b |
| 6 | **澄清（多轮）** | ✅ **已补（2026-12-10）**：原实现只有单轮追问（用户答完就丢上文）。现改槽位化跨轮澄清（`device`/`intent`），45 s TTL、最多追问 2 次、超限真放弃 + 10 s 冷却。**过程中修掉真缺陷「假放弃」**：放弃后下一句立刻又开新槽位，用户实际仍被困。18/18 PASS | `tools/ui_evidence/cases/week06_clarify.mjs`；`week6_voice_interaction/README_SUBMIT.md` §6b |
| 1 | 提交"部署入口"（VPS） | ✅ **已补（2026-12-10，本条推翻旧结论）**：第1周网页**已在课程平台真上线**——`http://123.58.43.162/groups/linsufan/` HTTP 200、`state: running`、12 次 `POST api/upload` 全 200 入库、ECharts 读到 AX/AY/AZ 各 32 点、无头 Chrome 12/12 PASS。平台实测**没有 flask 且不执行 `pip install`**，故另写零依赖版 `server_vps/server.py`（纯 `http.server`+`sqlite3`），原 Flask 版保留未改。**残留**：容器时区 UTC（未擅自改）；平台 nginx 强制 Basic 认证，固件已加 `Authorization` 头但本机缺 IDF 工具链未能重刷，真机→公网未实机复测 | `evidence/week01/VPS_LIVE_20261210.md`；`week1_periodic_upload/server_vps/` |
| ~~1~~ | ~~"Web 控制台未上公网"（旧结论）~~ | **已被上一行取代**。第13–15周**完整控制台已上线**（108,744 B、34 路由、759 行真实数据、15/15 断言）；仅对**其它周**的 Flask 版仍成立：平台无 flask 且不装依赖，需先做零依赖改造＋相对路径＋数据目录改 `/data` 才能上线 | — |
| 10 | 真实定位源 | 无 GNSS 硬件，只有回放数据（已在系统内如实标注） | `source_states` 第 4 行 |
| 16 | 两轮可比较的原始记录 | ⏳ **未做第二轮（需本人组织）**：Round 1 已 **4 人 16 条**（2026-12-14，完成率 93.75%），工具支持两轮对照；但**第二轮与第9周同类任务对照未做**，且无录屏、无埋点。大纲只要求「自愿成年同伴」，**未规定人数**，不编数据 | `week16_usability_test/session_tool.py`、`README.md` |
| 18 | 源码与版本说明 | ✅ **已补（2026-10-29 起，持续更新到 12-10）**：`VERSION` 文件现为 **v1.9.4**，每次都写明「相对上一版改了什么 / 还差什么」；git tag 已推到远端 **v1.9.0–v1.9.4**（v1.9.3 是「第1周网页真上线」、v1.9.4 是「第6周多轮澄清 + 第8周人工纠正」） | 根目录 `VERSION`；`git tag -l` / `git ls-remote --tags origin` |

---

## 5. 外部条件限制 vs 未完成能力（两者必须分开认定）

### 5.1 外部条件限制（受环境/资源约束，非主观放弃）

| 事项 | 具体约束 | 影响 |
| :--- | :--- | :--- |
| ~~**VPS 仅覆盖数据面**~~ **→ 2026-12-10 已解除（限定第1周）** | 课程平台（`123.58.43.162`）的 SFTP + `control/deploy.json` 通道可发布 Python 程序，第1周网页**已真上线**并 HTTP 200。**但仍有三条硬约束**：① 平台**不执行 `pip install`**、无 flask/PIL/numpy → 只能用标准库重写；② 前端在 `/groups/<账号>/` 子路径下，资源与 API **必须用相对路径**；③ **应用不能主动访问外网** → 第4/8/9/13 周的云端模型在平台上跑不通 | 第1周可宣称"网页公网可用"（有 12/12 断言与 SHA256 校验）；**其它周不能**——它们依赖的云端模型被"不许出网"卡死，需先做模型降级或依赖打包 |
| ~~**云端视觉/语言模型未接通**~~ **→ 2026-11-27 已解除** | 已接阿里云 token-plan 兼容网关（OpenAI 兼容），语言 `qwen3.6-flash`、视觉 `qwen3.8-max`，真跑通：第4周 4/4、第8周 6/6、第9周真机帧、第13周 4/4。**剩余约束两条**：① 这**不是教师授权端点**（课程要求的是学校提供的服务）；② 11-30 后额度耗尽（429），只能引用当时的响应原文 | 可宣称"真实云端模型链路已通"，**不能**宣称"使用教师授权模型服务"；也不宜在验收现场依赖云端复现（额度问题） |
| **无 GNSS 硬件** | 设备无定位模块 | 第10周定位源只能用带来源标注的回放数据 |
| **板载麦克风驱动未打通** | ESP32-S3-EYE 音频链路未调通（BSP 有 `bsp_audio_codec_microphone_init()`，软件可做但未完成） | 第4-6周只能用电脑麦克风替代（第5周已是 Vosk 离线 ASR 的真音频链路，**不是** Web Speech 模拟），未做设备端拾音 |
| **共享设备 + 人力有限** | 设备为小组共用，测试只能约到 2 名同伴 | 第16周样本 n=2，结论不外推 |

### 5.2 未完成能力（条件具备但仍未做到，需在成绩认定中扣减）

| 事项 | 为何不能算"条件限制" |
| :--- | :--- |
| ~~真实模型推理零次执行~~ **→ 已销账（2026-11-27，2026-12-10 加强）** | 已接真实云端模型并真跑：第4周 4/4、第8周 6/6、第13周 4/4；2026-12-10 又补了浏览器级人工纠正 18/18（真模型 `qwen3.8-max`）。**仍未接教师基线**——这一条继续扣分，但"零次执行"已不成立 |
| ~~端侧无轻量模型~~ **→ 已销账（2026-11-30）** | 板端已跑真 ESP-DL 量化模型 `catdog_mobilenet_v2.espdl`（2,372,240 B，`EMBED_FILES` 嵌入），真机 8 次成功。**但标签是 cat/dog，不是课程要求的"画面可用性/场景标签"**——链路通了，语义任务没完成，这一点仍要扣分 |
| 补传 UI 标签未验证 | 已用 `week13_14_15_edge_inference/tools/backfill_fixture.py` 做**状态注入**验证（`recovered` 徽章链路走通，见该脚本输出）；**2026-11-02 已用实物拔服务端复测补齐**（23 条缓存 / 19 条 `recovered`），见第 5.3 节补记 |
| ~~无截图、无串口日志归档~~ **→ 已销账** | 已归档：`evidence/` 下 12 个周的 `assertions.json` / 截图 / 服务端日志，`evidence/week15/serial_week14.log` 等串口原始日志；`tools/ui_evidence/` 全量 12 用例 196 断言可一条命令复跑 |
| ~~无版本 tag / 版本说明~~ **→ 已销账** | `VERSION` 文件已存在并更新到 **v1.9.4**（写清每版改了什么、还差什么）；远端 tag **v1.9.0–v1.9.4** 均在（`git ls-remote --tags origin` 可查） |
| ~~第6周时延测量~~ **→ 已销账（2026-11-30 / 12-09）** | 纯代码工作，已补：真实无头 Chrome 6 快 + 3 慢，首次反馈中位 **105 ms**（云端 LLM 路径；规则引擎路径为 8 ms，两套口径分开列明）；取消后迟到结果隔离 22/22 PASS |
| **仍未做（如实保留）** | ① 教师授权模型端点；② 模型分数校准；③ 模型判断对错的人工标注基准；④ 板载 I2S 麦克风拾音；⑤ 物理拔网线断网（现为配置注入）；⑥ 第16周第二轮对照（Round 1 已 4 人 16 条）；⑦ 现场验收与个人答辩；⑧ GNSS / MAX30102 器件 |

---

### 5.3 补记（2026-11-02 实机批次）：三条「原未验证」已闭环

> 本节写在第 5.1/5.2 之后，用于**更新**上文口径——凡是本节列出的条目，以上文的「未验证」表述为准入历史记录，对外一律用下表。

| 原条目 | 2026-11-02 后的状态 | 证据（可核验） |
| :--- | :--- | :--- |
| 第14周「带 `recovered` 的真实断网复测」（原文：只有状态注入） | **已补齐实物**：停服务端 **89 s**，`queue` 峰值 23/90，`RETRANSMIT: sending 23 cached records` → `23/23 sent, 0 remain in queue`；DB 19 条 `recovered`（delay 31–92 s）+ 4 条 `live`（17–27 s），0 丢失 | 根 `README.md` §5.1；`evidence/week14/serial_week14.log`、`flask_week14.log`、`db_check.txt` |
| 第7周真实拍照（原文：板子不在手边，只能用 `recent_cache`） | **已补齐实物**：09:32:07 网页发起 → 板端 9,434 B JPEG → `CAPTURE: HTTP 200`（210 ms）→ `capture_20261102_093209.jpg`，SOI/EOI 完整、SHA256 `FA2DA623…B8790885` | 根 `README.md` §7.6；`evidence/week07/REAL_DEVICE_20261102.md` |
| 第3周取消落库（原文：该行只停在 `REMOTE_ACKED`） | **已补齐实物**：`Cancel: event_id=... rows_affected=1`，DB `CANCELLED` + `cancelled_at=14:04:47 / 14:04:48`，含「触发→取消 < 1 s」 | 根 `README.md` §3.2；`evidence/week3/cancel_evidence_1404.txt` |

> 仍未闭环的仍是那几条外部条件：真实视觉/语言模型、端侧模型、GNSS、板载麦克风、第16周第二轮对照。**18 周逐周分级见 `Audit_Fix_Report.md` §12.2。**

### 5.4 补记（2026-12-10）：这一轮新补的三件事

> 承接 §5.3，再往后一层。凡本节列出的，§5.2 里对应的「未做」即已过期。

| 原条目 | 现在状态 | 证据（可核验） |
| :--- | :--- | :--- |
| 第1周网页「只在局域网」 | **已真上公网**：`http://123.58.43.162/groups/linsufan/` HTTP 200、平台 `{"state":"running"}`、12 次 `POST api/upload` 全 200 入库（`total:12`）、页面 ECharts 读到 AX/AY/AZ 各 32 点、无头 Chrome **12/12 断言 PASS**；三份部署文件 SHA256 逐字节一致 | `evidence/week01/VPS_LIVE_20261210.md`、`vps_live_page_check_20261210.json` |
| 第8周「人工纠正只有接口」 | **已做浏览器级 18/18**：真实点击推理（真模型 `qwen3.8-max`，断言 MOCK 横幅不存在）→ 真实点击纠正 → 原生 `prompt` 自动应答 → 落库 → 读回。核心断言「**模型原判未被覆盖**」：`model_label/score` 前后逐字段一致 → 误判可追溯；`image_path`+`created_at` 未变 → 输入/结果/反馈三方对应同一张图 | `tools/ui_evidence/cases/week08_correction.mjs`、`evidence/week08/assertions.json` |
| 第6周「澄清只有单轮」 | **已改有限多轮澄清**并另写用例 18/18。**修掉一个真缺陷「假放弃」**：连续三句含糊时第 2 句放弃、第 3 句立刻又开新槽位（`turns=1`），等于嘴上放弃、用户仍被困 → 加 10 s 放弃冷却 | `tools/ui_evidence/cases/week06_clarify.mjs`、`week6_voice_interaction/README_SUBMIT.md` §6b |
| 「浏览器取证未成体系」 | **已成体系**：`tools/ui_evidence/` 12 个用例 / **196 条断言全绿**，一条命令复跑：`node tools/ui_evidence/run.mjs all` | `evidence/ui_evidence/summary.md`、`run.log` |

> **顺便说明两个删除动作**：`week7/8/9/10` 下 16 个「fix_html*.py / fix_prep.py / verify_fix.py」
> 是历史一次性修补脚本（硬编码本机绝对路径，`week8` 里那份甚至指向 `week7`），
> 第8周 README 自己就写着「非交付物，可清理」，已于 2026-12-10 删除。
> 仓库里 `__pycache__`、`*.db`、`.env`、`esp32_firmware/build/` 均**未**被跟踪，不构成跑题内容。

---

## 6. 个人贡献自证

* 独立完成 ESP32-S3-EYE 固件：QMA6100P 采集、OV2640 拍照、GPIO0 按键中断、LCD 状态绘制、HTTP 上传与命令轮询。
* 独立完成端侧容错：20 条环形队列 `cache_enqueue()`、断网缓存、恢复后按原顺序补传、双时间戳（`original_ts` / `retransmit_ts`）、看门狗喂狗。
* 独立完成服务端：Flask + SQLite 七张表、`BEGIN IMMEDIATE` 事务锁、`request_id` 幂等、`expire_at` 过期拦截、多源状态与偏好配置。
* 独立完成前端：采集倒计时（第17周）、离线横幅、补传标记、视觉结果与人工纠错界面。
* 独立完成验证：229 次重复上传被幂等丢弃、3 次过期回执被拦截、19 条断网补传记录（见第 3 节 CSV）。
* 独立搭建浏览器取证工具链 `tools/ui_evidence/`（零 npm 依赖，Node + Chrome CDP）：12 个用例 / 196 条断言，
  含原生 `prompt()` 自动应答、Basic 认证应答、CDP 响应注入等能力；一条命令复跑全部用例。
* 独立完成第1周公网部署（零依赖重写 `server_vps/server.py`、前端改相对路径、数据目录改 `/data`），
  并按平台规范走 stop → 传文件 → 等 60 s → start 的发布流程。

---

## 7. 下学期迭代建议

1. 用教师保底 VLM 基线替换 `_mock_infer()`，至少打通"真实模型 → 结构化结果 → 反馈"一条链，并保留失败样本。
2. 将端侧阈值规则替换为轻量 TFLite / esp-dl 模型，补齐模型文件与实测资源占用。
3. 打通板载麦克风，接入真实 ASR/TTS，替换浏览器 Web Speech API。
4. 补一次带 `delivery_status='recovered'` 的断网复测，让"📦 已接收（补传）"标签进入证据链。
5. 申请 VPS 并落地部署（gunicorn + nginx + 域名 + TLS），补齐第1周的"部署入口"。
6. 建立留证规范：每次验收固化"串口日志 + 页面截图 + 数据库导出"三件套，并打 git tag。

---

## 8. 证据索引

| 结论 | 去哪看 |
| :--- | :--- |
| 板子真实在线 | `week13_14_15_edge_inference/server/flask.log` 中来源 `10.1.41.149` 的请求 |
| 命令通道真实 | 同上，`/api/pending_request` 共 47,207 次来自板子 IP |
| 幂等 / 过期拦截 | 同上，`Duplicate upload ignored`（229 条）、`Task expired receipt recorded`（3 条） |
| 断网补传 | `week18_final_acceptance/evidence/week14_retransmit_records_20261021.csv`（原始库：`week13_14_15_edge_inference/server/sensor_data.db`） |
| 真实拍照 | `week13_14_15_edge_inference/server/static/captured/*.jpg`（59 张） |
| **视觉为真实云端模型**（2026-12-10 更正，原写「为模拟」） | `evidence/week08/vlm_cloud_cases_20261130.txt`（6/6）、`evidence/week08/assertions.json`（人工纠正 18/18）；`vision_results.model_version` 现为 `qwen3.8-max`，不再是 `MOCK-V1` |
| **真实云端已接入**（2026-12-10 更正，原写「无真实云端」） | `evidence/week04/llm_cloud_cases_20261127.txt`、`evidence/week13/cloud_infer_cases_20261127.txt`；`.env` 里 `DEEPSEEK_BASE_URL` = 阿里云 token-plan 网关 |
| **端侧为真模型**（2026-12-10 更正，原写「端侧非模型」） | `evidence/week13/device_infer_20261130.txt`（8 次，`label=cat`，3299–3346 ms）；`main/inference.cpp`。注意标签是 cat/dog，**不是课程场景标签** |
| **第13–15周完整控制台已上公网**（2026-12-10 二次更正，早先一版只上了第1周简易页 + 测试数据，已推翻） | `evidence/week01/VPS_CONSOLE_20261210.md`；`http://123.58.43.162/groups/linsufan/` |
| **全量浏览器取证可复跑**（2026-12-10 新增） | `node tools/ui_evidence/run.mjs all` → 12 用例 / 196 断言；结果落 `evidence/ui_evidence/summary.md` |
| 第17周改进 | `templates/index.html:578-611` |

> **读这张表的方式**：前三行是 10-23 时点的机器日志，仍然成立；
> 带「2026-12-10 更正」标注的四行是原先写成"没有"、后来补上的能力——
> 保留原句是为了能对照「什么时候从没有变成有」，不是仍在宣称"没有"。
