# 18 周交付物清单（提交与迁移对照）

> 版本：**v2.1.2**（以根目录 `VERSION` 为准；本文正文若出现更早的版本号，是那一批改动的历史标注，不是当前版本）｜配套：`README.md` 顶部「完成度总览」、`DEMO_RUNBOOK.md`、`VERSION`
> 用途：老师/AI 按周核对「当堂验证点 → 代码 → 证据 → 复跑命令」。**未完成项如实列出，不编造**。
>
> **一条命令复跑全部浏览器取证**（21 个用例 / 357 条断言，零 npm 依赖，只需本机 Chrome）：
>
> 用例数变化留痕：原写「12 个用例 / 196 条断言」，此后陆续新增
> `week03_trigger_feedback`（21 断言）、`week01_stale_and_device`（10 断言）、
> `week10/11/12/13_trigger_feedback`（各 21 断言）、`week13_idle_age`（16 断言）等，
> 现为 **21 用例 / 357 断言**（2026-12-16 06:14 全量实跑：21 PASS / 0 FAIL）。以 `evidence/ui_evidence/summary.json` 的实测值为准。
> ```powershell
> node tools\ui_evidence\run.mjs all          # 全量
> node tools\ui_evidence\run.mjs week8        # 只跑某周
> node tools\ui_evidence\run.mjs --list       # 看有哪些用例
> ```

## 0. 通用启动方式

板端固件写死服务器 `http://192.168.31.214:5000`（2026-12-14 起；原 `10.1.41.43` 为旧网段，已作废），同一时间只能起一个周的服务：

```powershell
powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -List      # 看周次 → 目录映射
powershell -ExecutionPolicy Bypass -File tools\run_week.ps1 -Week 9    # 起第9周服务（5000）
```

浏览器打开 `http://127.0.0.1:5000/`（本机）或 `http://192.168.31.214:5000/`（局域网/板子同网）。

## 1. 第1–15 周逐项清单

| 周 | 当堂验证点（大纲） | 代码入口 | 证据文件 | 状态 |
|:--:|---|---|---|:--:|
| 1 | IMU 采集值 = VPS 原始记录 = 页面变化；停采保留旧时间；**板子须独立联网上传（不能靠 USB 桥接）** | `week1_periodic_upload/`（server+firmware，含 `UPLOAD_TARGET_VPS` 直传分支）、`deploy/` | `evidence/week01/`、**`evidence/week1_vps/WEEK1_VPS_DIRECT_20261215.md`（2026-12-15 直传实测：平台 total 1946→2524、串口 ok=331 fail=0、本机 5000 全程未运行）** | ✅ |
| 2 | 点击采集产生**新**观测并关联 request_id；关机→TIMEOUT 不冒充完成 | `week2_request_collection/` | `evidence/week02/TIMEOUT_FIX_20261130.md` | ✅ |
| 3 | 按键触发→本地确认→远端显示→回应/取消；无远端证据不显示"已收到" | `week3_key_feedback/` | `evidence/week3/`（81 文件） | ✅ |
| 4 | "查看上次数据"保留旧时间；"重新采集"等新结果；越界/含糊有处理 | `week4_nlp_agent/` | `evidence/week04/LLM_REAL_DEVICE_20261130.md` | ✅（非教师端点） |
| 5 | 录音→识别→任务→播报；无声/识别失败/超时都有反馈 | `week5_voice_agent/`（`/api/asr` Vosk、`/api/tts` SAPI） | `server/static/audio/`（WAV）、README 第5周 | ✅（电脑麦克风） |
| 6 | 取消后迟到结果不重新播报/触发；新任务不被旧结果覆盖；含糊要能追问 | `week6_voice_interaction/`（`/api/cancel`、生成令牌、`/api/clarify_state` 多轮澄清） | `evidence/week06/RERUN_AFTER_FIX_20261130.md`（时延 22/22）、`evidence/week06/assertions.json`（澄清 18/18） | ✅ |
| 7 | 本次采集≠上次图；采集中/成功/遮挡/失败状态明确；最少保留 | `week7_image_capture/`（`/api/capture_image`、保留策略） | `evidence/week07/`、`static/w7_case.*`、`w7_fail.*` | ✅ |
| 8 | 结构化结果 + 低分/未知反馈 + 重新采集 + 人工纠正；分数不写成正确率 | `week8_vision_feedback/`（真实 VLM、`/api/correct_label`） | `evidence/week08/`、`static/w8_case.*`、`w8_uncertain.*`；**人工纠正浏览器级 18/18**：`evidence/week08/assertions.json`、`correction_triple.json` | ✅（纠正已浏览器级验证；模型对错未校验） |
| 9 | 画面不可用→主动问；拒绝后不反复打扰；误判可纠正 | `week9_proactive_inquiry/` | `evidence/week09/`、`static/w9_event_dedupe.*`、`w9_retake.*` | ✅ |
| 10 | 各来源独立状态与数据年龄；补传按原始时间；GNSS no_fix 不写故障 | `week10_multi_source_state/` | `evidence/week10/`、`static/w10_sources.*` | 🟡（无 GNSS，回放标注） |
| 11 | 原始观测/已知事实/待确认三层；保留规则版本；遮挡不算危险 | `week11_context_engine/`（`/api/context`） | `evidence/week11/`、`static/w11_context.*` | ✅ |
| 12 | 同一事件重放不重复提醒；关闭后不打扰；可查看/清除偏好 | `week12_feedback_preferences/` | `evidence/week12/`、`static/w12_event_dedupe.*` | ✅（无真人） |
| 13 | 运行位置清单；目标端真实推理记录；本地/联网能力表；断外网本地仍可用 | `week13_14_15_edge_inference/`（ESP-DL 固件 + `device_inference` + `/api/capabilities`） | `static/w13_capabilities.png`、`w13_edge_infer.png` | ✅（物理拔网未做） |
| 14 | 本地缓存不显示为远端已收；缓存满不静默；补传不冒充实时 | `week13_14_15_edge_inference/`（`delivery_status`、`device_cache`、双状态条） | `evidence/week14/`、`static/w14_dual_state.*`、`w14_cache_banner.png` | ✅ |
| 15 | 重复不重复提醒；取消/过期不复活；故障可定位 | `week13_14_15_edge_inference/`（幂等、EXPIRED、`tools/anomaly_replay.py`、`tools/replay_capture.py`、`tools/pcap_extract_uploads.py`） | `static/w15_anomaly_report.json`（4/4 PASS）；**`evidence/week15/REPLAY_CAPTURE_20261215.md`（pktmon 87 包 → 4 条真实上行 → 重放 12 次，4 个 original_ts 各保持 1 行、重复组 31→31 逐组相同）** | ✅（抓包已做；`tcpreplay` 原包重放因 TCP 短连接不适用，理由见该文件 §1） |

## 2. 第16–18 周

### 第16周：体验测试（已录 **4 位真人**，n=4；大纲要求两轮对照，**未规定人数**）

```powershell
cd week16_usability_test
python session_tool.py --record --participant P01 --round 1 --task T1   # 或双击 record_one.bat
python session_tool.py --analyze            # 两轮对照表 + data/report.json
```

- 任务集：T1 查看最新数据并说时间／T2 请求采集并确认是新数据／T3 拍照并判断画面是否可用、不可用则重拍或忽略／T4 语音区是否可用、页面是否说明原因；
  （T4 原为"断网双状态"，本轮改公网远程测，远端造不出断网态，该项由 `evidence/week14/` 承担）
- 要求：成年同伴自愿参与；如实标"同伴测试"，不外推；`synthetic` 演示数据默认排除；
- **已完成**：P01（现场）、P02 / P03（公网远程，两位不同的人）、P04（同学经 AI 代理执行）各 T1–T4，共 **16 条真人记录**（2026-12-14），`report.json` 样本 16 / 完成率 **93.75%（15/16）** / 理解率 100% / 误触发 0% / 恢复率 None；
- **未完成**：Round 2 对照；样本 4 人（差 4 人），**任何百分比只描述这 4 个人**；**P04-T3 记未完成**（只给「无法判断」，未做重拍/忽略决策，未抹成 100%）；
- AI 代理复验回执另存 `week16_usability_test/data/ai_proxy_reports/`，**不计入人类指标**；其中编号 4 / 5 经用户确认属于真人操作，已转为 `P02`/`P03`，核对详情见 `20261214_AI4-5_curl_核对.md`。

### 第17周：个人项目迁移（迁移已完成，本人答辩待做）

- 课程侧可迁移模块：`week17_migration/module/delivery_status.py`（双时间戳 + 双重状态），单测 8/8；
- 个人项目（守护星 Guardian-Star）本地提交 `e2ba184`：其仓库内 `src/delivery.py` 做离线补发队列、`src/voice.py` 改造，10 条单测（**该仓库不在本仓库内**，无法在此 clone 复核；本仓库可复核的是 `week17_migration/module/delivery_status.py` 与 8 条单测）;
- 修改前后对照：`python week17_migration/regression.py`（2/5 用例结论变化）；
- **未完成**：本人当堂解释 + 独立一处小改动。

### 第18周：现场验收（脚本已完成，现场待做）

```powershell
python week18_acceptance/acceptance_runner.py
```

- 结果：`week18_acceptance/report.json` —— **3/3 PASS**，**`git_head=1dc07cd`**（`ACCEPTANCE_20261215.md` 记录现场运行时段 13:19–13:31）。更早那份 `81196b6`/2026-12-14 与 `326913a`/11-30 均已作废，固件与 IP 变过：
  > 版本留痕：此处原写 `git_head=81196b6`，但 `report.json` 实际是 `1dc07cd`。已按文件实际值改正。
  > 教训与前文统计表同源：**报告里的版本号必须等于产物文件里的值**，不能凭记忆写。
  - A 正常任务：真机采集 **COMPLETED**，`device_time=2026-12-14 15:08:38`，`ax=-0.65`，3.8 s；
  - B 设备不可达：**TIMEOUT @40.7 s**，`new_rows=0`（旧值未被标成本次完成）；
  - C 重复/过期后：`duplicate=true`、`EXPIRED`，随后恢复正常任务 **COMPLETED**。
- **本轮修掉的两个真问题**（不修则脚本根本跑不出这份报告）：
  1. `acceptance_runner.py` 原 `import requests`，本机无该包（项目整体零第三方依赖）→ 改 `urllib`，逻辑与字段不变；
  2. B 用例原等 12 s，但服务端超时窗口已按实测从 5 s 调到 **`REQUEST_TIMEOUT_S=40`**（`app.py:373`，12-10 改 20s、12-11 改 40s，依据是 43 次轮询间隔与 25 s 成功样本）→ 脚本改为等 55 s，B 才真正等到 TIMEOUT。`_check_timeouts()` 的旧 docstring「older than 5s」已同步更正。
- **未完成**：本人现场执行与答辩（脚本在本机真机跑通，但"当堂执行/被提问"这个动作没有）。
- **本轮的如实边界**：B 的「设备不可达」是未知 `device_id` 模拟，不是真拔线；C 的 duplicate/expired 是 HTTP 注入（`data_origin=acceptance_runner`）。注入的 4 行模拟观测跑完已删除，`collection_requests` 记录保留以便复核。


## 3. 证据索引

| 目录 | 内容 |
|---|---|
| `evidence/week01…week15/` | 各周真机/真实模型/浏览器原始记录（md/json/png/txt） |
| `evidence/ui_evidence/` | Chrome CDP 真实 DOM 断言与截图；`summary.md` 是最近一次全量结果（14 用例 / 224 断言，2026-12-15 全绿） |
| 各周 `server/static/w*.json/png` | 2026-11-30 新增证据（w7–w15） |
| `evidence/week01/VPS_LIVE_20261210.md` | 第1周网页真上线的完整现场（含三份文件 SHA256、12/12 断言、两个残留问题） |
| `evidence/week01/COLLECT_NOT_WORKING_20261210.md` | **用户报「采集不了数据」的完整排查**：板子健康证据、三处页面误报（STALE/伪造速率/5s 超时）、公网探针数据清理、以及我自己写错的两条断言 |
| `evidence/week01/BRIDGE_E2E_20261210.md` | **公网点采集能驱动板子的闭环取证**：链路断在哪（两侧库不通）、`vps_bridge` 代领设计、14/14 断言、5 次采集读数逐次不同、单位 `m/s²`→`g` 的修正 |
| `evidence/week01/bridge_click_check_20261210.json` / `.png` | 上述闭环的机器可读记录与页面截图 |
| **`evidence/week1_vps/WEEK1_VPS_DIRECT_20261215.md`** | **2026-12-15 板端直传公网 VPS 的完整实录（10 节）**：切换宏、编译产物字符串自证、COM4 烧录、串口 `ok=331 fail=0`、平台 `total` 1946→2524、页面两张间隔 6 s 对比、「本机 5000 全程未运行」这一决定性排除项；含两处操作失误的如实记录（含往生产库写入 1 条删不掉的测试数据 `id=2065`） |
| **`evidence/week1_vps_backup/week13_flashable/`** | 烧录前的可回滚备份（`qma6100_wifi_upload.bin` 5,365,792 B + bootloader + partition-table + `flash_args`，含 sha256），回滚不必重新编译 |
| **`evidence/week15/REPLAY_CAPTURE_20261215.md`** | **2026-12-15 真实抓包重放（8 节）**：`pktmon` 87 包 / 0 丢弃 → 自写 802.11→LLC→IP→TCP 解析器提取 4 条真实 HTTP 上行 → 重放 12 次全部 200 且 `replay:true`、4 个 `original_ts` 各保持 1 行、重复组 31→31 逐组相同；第 1 节写明**为何不用 `tcpreplay`**（TCP 短连接下证明不了去重）、第 2 节记录第一次抓包作废的真因、第 7 节列 6 条未做到项 |
| `evidence/week15/replay_capture2.pcapng` / `replay_payloads/` | 抓包原始文件与从包中提取的真实 payload（一字节未改，改了就不是"真实抓包"） |
| `evidence/week15/_invalid_runs/` | 4 份**假 PASS** 记录留档（服务已挂、请求全失败但旧脚本报 PASS），作为方法学纠错的反面证据 |
| `week16_usability_test/data/sessions.jsonl` + `report.json` | 第16周真实记录（**P01–P04 × T1–T4，4 人 16 条**，2026-12-14）与统计结果；已入库便于批改核对 |
| `week18_acceptance/report.json` | 现场验收报告（3 用例） |

## 4. 未完成项（如实，勿当已完成）

1. 第16周 Round 1 已 4 人 16 条，**缺 Round 2 与第9周同类任务对照**（大纲未规定人数）；第17周本人解释/小改动、第18周现场答辩；
   （第18周**报告本身**已于 2026-12-14 15:09 刷成当前版本 3/3 PASS，缺的只是"本人现场"）
2. **已知缺陷（2026-12-14 核对回执时发现，未修）**：
   - **同一观测重复入库**：`accelerometer` id 1484/1485 `original_ts` 相同（1797231537）、三轴相同，写成两行。`/api/upload` 的幂等只对带 `request_id` 的上传生效，无 `request_id` 的重复到达不去重；提醒层有事件指纹去重，**存储层没有**。影响 `/api/count` 偏大与页面相邻重复点。建议按 `(device_id, original_ts)` 唯一约束，需评估表结构与存量数据，故本轮只登记。
   - **超时窗口 40 s**：设备不可达要等 **40.7 s** 才显示 TIMEOUT。这是为不冤枉"慢但成功"的采集而做的有依据权衡（实测最坏 25 s），非 bug，但体验上偏长，页面需有明确"投递中"提示。
3. 第13周物理拔网线（现有为配置注入）；第14周 4G 切换（无双链路设备）；
4. ~~第15周真实抓包重放（原为 HTTP 注入）~~ **→ 2026-12-15 已补真实抓包**：
   > **2026-12-15 更新**：真实抓包已做（`pktmon` 87 包 → 4 条真实上行 → 重放 12 次去重成立），
   > 见 `evidence/week15/REPLAY_CAPTURE_20261215.md`。
   > **仍缺**：`tcpreplay` 原包重放（TCP 短连接场景下它证明不了去重，理由见该文件 §1）、空口 WiFi 帧（需 Npcap/monitor 模式）。
   > 另：服务中断期间板子 `cache_drops=124` 条最旧观测已永久丢失（我的操作失误，非设计缺陷）。
5. 硬件未到货：GNSS、MAX30102、板载 I2S 麦克风、守护星雷达/门磁 → 相关指标"未测"；
6. ~~VPS 公网托管（平台无 SSH/静态托管）~~ **→ 2026-12-10 已解决**：
   **线上跑的是第13–15周的完整控制台 + 真实数据**——`http://123.58.43.162/groups/linsufan/`
   `/` 返回 **108,744 B**、34 路由、8 面板；`/api/count → 670`，库里 **759 行本机真实采集**（7 表对账相等）；
   无头 Chrome **15/15 PASS**、98 条 api 请求全 200（`evidence/week01/VPS_CONSOLE_20261210.md`）。
   > ⚠️ **当天上午那版是错的，已被本文档这一版推翻**：上午上线的是第1周 16,324 B 简易页、
   > 12 条数据是脚本灌的测试数据（用户指出「部署的为什么不是整个的网页的，只是假的数据啊」——属实）。
   > 那版的实录 `evidence/week01/VPS_LIVE_20261210.md` 保留但已标注「被取代」。
   
   做成这件事靠两个纯标准库兼容层（**原 `server/app.py` 一字未改**）：
   `miniweb.py` 复刻 Flask（34 路由全注册）、`stdcompanion.py` 顶替缺失的 `requests`/`dotenv`。

   > ⚠️ **2026-12-10 追加（v2.0.1）——公网控制台原先只是「快照展示板」，现已修好**
   > 固件 `main.c:47-48` 写死 `SERVER_URL = http://10.1.41.43:5000/api/upload`，板子只会连本机那台。
   > 当时在公网页面上点「采集一次」必然 `TIMEOUT`（实测：创建请求 → 6s 后 `status=TIMEOUT, ax=null`，
   > `/api/count` 一条不涨），那 600 条是 15:34 导入的真实数据快照。
   >
   > **v2.0.2 那批已打通**：新增 `server/vps_bridge.py`，本机每 0.5s 去公网代领采集任务，
   > 用原 `request_id` 投给板子，板子采完经 `vps_forward` 回传公网。实测公网页点按钮
   > **1.2~2.5s 完成**，页面显示真实读数，公网记录数同步 +1。
   > 端到端验收 `check_bridge.mjs` **14/14 PASS**，见 `evidence/week01/BRIDGE_E2E_20261210.md`。
   >
   > **但仍有一项客观约束未解**：代领依赖**本机 Flask 常开**。本机服务停了，
   > 公网就停在最后的快照上。根因是固件写死地址 + 公网要 Basic 认证，
   > 而本机 `idf.py` 不存在、「esp-idf/export.ps1」也没有，**改固件重烧不具备条件**。
   >
   > ### ✅ **2026-12-14 更正：上面这条「不具备条件」已作废，且已实际改烧成功**
   > 定位到 ESP-IDF **v5.4.4** 在 `D:/lesson/Download/esp-idf/Espressif/frameworks/esp-idf-v5.4.4`
   > （`idf.py` 不在 PATH 里，所以之前误判为「不存在」）。
   > 已直接改 `week13_14_15_edge_inference/esp32_firmware/main/main.c`：
   > - `WIFI_SSID` `431` → **`Xiaomi_037C`**，`WIFI_PASSWORD` → **`12345678`**（旧 SSID 已不存在，这是板子掉线 3 天的真因）
   > - 5 个 URL（upload / poll / trigger / cancel / capture_image）全部 `10.1.41.43` → **`192.168.31.214`**
   >
   > 用 `idf5.4_py3.10_env/Scripts/python.exe -m esptool` 重烧 COM4，5.36 MB 写入并 hash 校验通过。
   > 实机结果：板子 IP `192.168.31.137`，离线缓存 15 条一次补传，采集 **1.2 s** 完成；
   > 公网 `http://123.58.43.162/groups/linsufan` 点采集 **3 s** 返回真读数，拍照 9.4 s 返回真图。
   >
   > **唯一仍然成立的约束**：公网采集走 `vps_bridge` 代领，**依赖本机 Flask 常开**（板子写死的是本机内网地址，
   > 它对公网无凭据）。本机服务停了，公网就停在最后一次快照上——这条没有变。
   >
   > 同日还清掉了公网库里的 1 条探针数据（排查时我自己推的 `probe_from_local`，
   > 它一度成了页面「最新数据」主显示，把真实读数盖住）+ 93 条回归测试注入数据。
   > 详见 `evidence/week01/COLLECT_NOT_WORKING_20261210.md`、`BRIDGE_E2E_20261210.md`。
   **边界（如实）**：① 平台**不许出网** → 云端 LLM/VLM 在线上不可用，语言走项目自带规则引擎、
   视觉走 mock，页面橙色横幅自述，**不能宣称"云端跑通了"**；② 实测内存 **16 GB / 50 核**
   （此前文档写「384 MiB / 0.25 核」是错的，真正阻塞是缺 flask 且不执行 pip install）；
   ③ 其余周的 Flask 控制台要上线仍需逐个做零依赖改造。
   仍需外部条件的：**教师授权模型端点**（现用商用网关，另额度已于 11-30 耗尽）；
7. 第8周模型判断的**对错**未校验（需人工标注基准，本仓库没有）；若干视觉任务的负样本
   只有 58 帧、场景单一，阈值未校准 → 不等于准确率。
