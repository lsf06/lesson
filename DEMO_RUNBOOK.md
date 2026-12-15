# 演示 / 验收操作手册（DEMO RUNBOOK）

> 目的：每堂课、每次验收，照着这张表操作就能跑起来，并知道"看哪里证明它是对的"。
> 所有命令在仓库根目录执行（`D:\lesson\xiaolin\lesson-main (1)\lesson-main`）。

## 0. 先记住三条硬约束

1. **板端固件的服务地址必须与本机地址一致**：固件 `main.c` 里的 `SERVER_URL` 等 5 个 URL
   （2026-12-14 起是 `http://192.168.31.214:5000`；旧文档里的 `10.1.41.43` 已作废）。
   所以**同一时间只能有一个周的服务监听 5000**；换周演示 = 先杀旧服务，再起新服务。
   > 本机地址会变：开工前跑 `powershell -File tools\run_week.ps1 -List` 之外，
   > 直接用 `run_week.ps1` 起服务，它会打印**当前网卡真实 IP**；若与 `main.c` 不符，
   > 要么改本机连到同一网段，要么按 `main.c` 顶部宏重新编译烧录（只改宏，逻辑不动）。
2. **板子要在线**：串口 `Got IP` 看板端地址、COM4 可打开、WiFi 是 `Xiaomi_037C`（密码 `12345678`）。
   `ping` 不通先别怀疑板子坏了，先看串口有没有 `reason=201 NO_AP_FOUND`（=该 SSID 不在范围内）。
3. **时间有 12 s 偏差**：本机 PC 比互联网时间快约 12 s，板端 SNTP 是准的；对时间敏感时先校时（`w32tm /resync`，需管理员）。

## 1. 每次开工前的 5 项检查

| # | 检查 | 命令 / 判据 |
|:--:|---|---|
| 1 | 工具链 | `. .\env_setup.ps1` 后 `Invoke-IdfPy --version` 有输出 |
| 2 | 板子 | 设备管理器有 COM4；串口打印 `Got IP` 且与固件网段一致（`192.168.31.x`） |
| 3 | 端口 | `Get-NetTCPConnection -LocalPort 5000` 无监听（有就先停掉） |
| 4 | 模型 Key | 对应周 `server/.env` 里 `DEEPSEEK_API_KEY` 非空（第4/8/9/13周）；本机 Ollama 备用 `ollama list` |
| 5 | 浏览器 | 打开页面后强制刷新（Ctrl+F5），避免旧 JS 缓存 |

## 2. 逐周最小演示

> 统一入口：`cd weekXX...\server ; python app.py`，然后浏览器开终端提示的 `http://<本机IP>:5000/`。
> 也可以用快捷脚本：`powershell -File tools\run_week.ps1 -Week 4`（会自动杀掉 5000 上旧进程再启动，并打印当前本机 IP）。

| 周 | 启动 | 怎么操作 | 应该看到什么（判据） | 证据 |
|:--:|---|---|---|---|
| 1 | `week1_periodic_upload\server`（板端烧 `week1_periodic_upload\esp32_firmware`） | 什么都不用点，等 10 s | 波形滚动、`ONLINE`、`RECORDS` 递增；顶部 `已连接 VPS … 已上传 N 条`（用 `week1_vps_upload` 时） | `evidence/week01/`、`VPS_REAL_20261130.md` |
| 2 | `week2_request_collection\server` | 点 **采集一次最新数据** | 依次出现"已提交 → 板子已接收 → ✅完成"，完成时间 ≈1–2 s；关掉板子再点 → "超时"，旧值不被标成本次 | `evidence/week02/`、`evidence/week15/request_flow_*.png` |
| 3 | `week3_key_feedback\server` | 按板子 **GPIO0(BOOT)** 键；再在页面点取消 | 板端 LCD 变红→绿→白；页面出现事件；取消后 DB `CANCELLED+cancelled_at` | `evidence/week3/`、`README §3` |
| 4 | `week4_nlp_agent\server`（需 Key） | 输入"查看上次采集的数据"、"重新采集一次"、"帮我处理一下那个数据"、"查看设备 group99_fake 的数据" | 查询→旧时间；采集→真机新观测+request_id；含糊→澄清；越界→白名单拒绝 | `evidence/week04/LLM_REAL_DEVICE_20261130.md` |
| 5 | `week5_voice_agent\server` | 点麦克风图标说"查看最新数据"（Chrome 允许麦克风） | 显示 录音→识别文本→任务→语音播报；文字入口同时可用 | `week5/README_SUBMIT.md`、`evidence/week06/` |
| 6 | `week6_voice_interaction\server` | 说一句 → 中途点"停止" → 再问一句 | 取消后不再播报/落消息；新任务结果不被旧结果覆盖；页面有时延面板 | `evidence/week06/RERUN_AFTER_FIX_20261130.md` |
| 7 | `week7_image_capture\server` | 点"采集图像" | 显示采集时间；失败时明确"❌采集失败"；旧图不会标成本次（"预存/回放"标签） | `evidence/week07/` |
| 8 | `week8_vision_feedback\server`（需 Key 或本机 Ollama） | 点"推理"；再点"重新采集"／"人工纠正" | 显示 label/score/model_version；低分显示 uncertain；纠正后三方可对应 | `evidence/week08/` |
| 9 | `week9_proactive_inquiry\server` | 遮住镜头或对着暗处点采集 | 主动问"是否重拍"；选"忽略"后 60 s 内不再问；冷却可查 `/api/proactive_state` | `evidence/week09/` |
| 10 | `week10_multi_source_state\server` | 打开"多源状态"页 | 4 张源卡 + 数据年龄 + `[已过期]`；GPS 显示"无有效解（非故障）" | `evidence/week10/` |
| 11 | `week11_context_engine\server` | 打开"交互上下文"页 / `GET /api/context` | 三层数据（原始/派生/决策）+ 证据来源 + 规则版本；冲突时标"待确认" | `README §11` |
| 12 | `week12_feedback_preferences\server` | 打开偏好设置 → 点"稍后(30s)" → 再"恢复默认" | 版本号递增（v9→v10→v11）；恢复后库里只剩 `_RESET_` | `evidence/week12/` |
| 13 | `week13_14_15_edge_inference\server` | 打开"运行位置与能力"页；拔网线再试 | 云端可用→`source=cloud`；不可用→`source=local_near_edge` + 黄条提示；目标端推理标"待补" | `evidence/week13/` |
| 14 | 同上（14 周分支） | 停掉服务端 1 min 再开 | 页面 `📦已接收（补传）+原始时间`；`✅已接收（实时）` 两态互斥；DB `delivery_status=recovered` | `README §5.1`、`evidence/week14/` |
| 15 | 同上（15 周分支） | 连续点两次采集；或改库把旧 request 置回 PENDING | 设备端 `Duplicate request_id skipped`；过期任务 `Task expired, skipped` + `EXPIRED`；不重复执行 | `evidence/week15/REAL_DEVICE_20261130.md` |
| 16 | 无服务（文档） | 按 `week16_usability_test/README.md` 组织同伴测试 | 两轮对照（人数大纲未规定，4 人以上才有模式可看）；保留失败尝试 | 需真人 |
| 17 | 无服务（文档+脚本） | `python week17_migration_and_fix/heart_rate_simulator.py` | 仿真断言全过；实物心率待 MAX30102 | 需器件 |
| 18 | 任选上面服务 | 见 §3 验收脚本 | 正常任务 + 失败任务 + 异常恢复 | `week18_final_acceptance/README.md` |

## 3. 第18周现场验收脚本（10 分钟版）

**准备**：起 `week13_14_15_edge_inference\server`（功能最全），板子在线，浏览器开页面。

1. **正常任务（2 min）**
   - 点"采集一次最新数据" → 读状态链：已提交 / 板子已接收 / ✅完成；
   - 到"数据历史"看到这条新观测的 **设备时间** 与 **request_id**；
   - 对照 VPS 页签 / `/api/vps_history`（若启动的是 `week1_vps_upload`）确认云端原始记录。
2. **失败任务（3 min）**
   - 用 `esptool --port COM4 --before default_reset --after no_reset chip_id` 把板子停在下载模式（≈关机）；
   - 再点采集 → 页面显示 **等待/超时**，DB `status=TIMEOUT`、`ax/ay/az=NULL`；
   - 说明："超时不等于硬件故障，恢复后重试即可"。
3. **异常恢复（2 min）**
   - `esptool --port COM4 --before no_reset --after hard_reset chip_id` 复位；
   - 再点一次采集 → 正常完成（证明恢复而不是重刷）。
4. **核对清单（3 min）**
   | 核对项 | 怎么看 |
   |---|---|
   | 模型运行位置 | 第8/9/13页面的 `model_version`（`qwen3.8-max`=云端；`qwen2.5vl:3b`=本机） |
   | 数据来源 | `device_id=group01_esp32s3eye` + 板端 IP（串口 `Got IP` 的实时值；历史记录里是 `10.1.41.175`，当前网段是 `192.168.31.x`） |
   | 设备/服务进程 | 串口有 `Poll/REQUEST/STATS`；Flask 日志有对应 request_id |
   | 版本 | `VERSION` 文件 + `git tag -l`（当前 `v2.1.2`） |
   | **公网控制台** | 浏览器开 `http://123.58.43.162/groups/linsufan/`（Basic 认证：`linsufan` / 课程给的密码）—— 线上是**第13–15周完整控制台**（8 个面板、34 路由、`/api/count → 670`、759 行真实数据）。自检：`curl -u linsufan:*** .../api/_env` 会如实回 `web_framework: miniweb`、`shimmed:[requests,dotenv]`、`egress: blocked-by-platform` |
   | **浏览器取证一把过** | `node tools\ui_evidence\run.mjs all` → 14 用例 / 224 断言全 PASS（本机需装 Chrome）；<br>公网控制台另有一把：`node tools\vps_deploy\check_console.mjs` → 15 断言全 PASS |
   | 未完成能力 | 主动说出：**教师授权模型端点未接**（现用商用网关）、端侧模型标签是 cat/dog 不是场景标签、无 GNSS/心率器件、**第16周缺 Round 2 对照（已有 4 人 16 条，大纲未规定人数）**、物理拔网未做、模型对错未校验 |

> **不要再说「VPS 只有数据面 / 网页未上公网」**——那是 2026-12-10 之前的结论，已被推翻。
> **准确说法（2026-12-10 当天更正过两次，以这一版为准）**：
> · 线上跑的是**第13–15周的完整控制台 + 759 行真实采集数据**，浏览器 15/15 PASS
>   （当天上午先上的是第1周 16 KB 简易页 + 12 条脚本灌的测试数据，**那版是错的，已推翻**）；
> · **但云端大模型在线上仍不可用**——平台明确「应用不能主动访问外网」，
>   语言走项目自带规则引擎、视觉走 mock，页面橙色横幅自述。**不要说"云端跑通了"**；
> · 平台实测是 **16 GB / 50 核**（此前文档写「384 MiB / 0.25 核」是错的），
>   真正卡住的是**没有 flask 且不执行 pip install**，已用 miniweb + stdcompanion 两个纯标准库兼容层解决。

## 4. 第17周"个人项目迁移"模板（照这个做即可）

1. **选一个模块**（推荐顺序）：① 离线缓存+双时间戳（第14周）；② 主动询问+冷却（第9周）；③ 受限语言入口（第4周）；④ 视觉结果+人工纠错（第8周）。
2. **改一个输入/模型结果/反馈场景**，例如把"加速度阈值"换成"你的器件阈值"。
3. **跑核心用例**：正常 1 条 + 失败 1 条 + 恢复 1 条。
4. **留证**：修改前后各一张截图 + 一段日志 + `git diff`。
5. **写 300 字说明**：输入→状态→输出→失败处理各一句（第17周当堂要讲）。

## 5. 常见故障对照表

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面打不开 / 500 | 端口被旧进程占用、或 app 报错 | `Get-NetTCPConnection -LocalPort 5000` → 杀 PID；看服务端窗口 traceback |
| 页面一直"未更新"/STALE | 板子离线或没在轮询 | 先看串口有无 `Got IP`/`Poll`；`ping` **板端实时 IP**（不是历史 IP）；必要时复位 |
| 采集一直超时 | 板固件与服务端不匹配（如板跑第1周固件） | 烧对应周固件；第2周起用 `week13_14_15` 合并固件 |
| 模型 401 | Key 无效（本仓库已踩过：115 位 vs 116 位） | 重新完整复制 Key |
| 模型 429 | 额度耗尽 | 换 Key / 充值；或用本机 Ollama（`.env` 指向 `127.0.0.1:11434/v1`） |
| VLM 很慢（>30 s） | 云端排队/大图 | 调大 `VLM_TIMEOUT`；或降 `VLM_MAX_EDGE` |
| 请求永远 PENDING | 旧版本 `strftime('%%s')` 缺陷 | 已修（v1.5.2）；确认跑的是当前代码 |
| 时间对不上 12 s | 本机时钟偏快 | 管理员 `w32tm /resync`；报告注明 |
| VPS 401 | 平台 token 过期 | 重新 `POST /api/login`；`.env` 里账号口令核对 |

## 6. 还需要你配合的事（详见 `GAP_ANALYSIS_20261130.md`）

- 教师授权端点（现在用商用网关，报告要写运行位置）
- 同一批同伴第二轮测试（16 周）+ 1 名纠错用户（12 周）
- GNSS / MAX30102（10、17 周，你已确认没有 → 保持"待补验"）
- VPS 的 SSH/静态托管（1、18 周网页上线）
- 第5/6周音频留证（你戴耳机说 3–5 句，约 30 分钟）

---

## 7. v1.7.0 新增：16/17/18 周与三个已修界面的操作

### 7.1 第16周 体验测试（需真人）
```powershell
cd week16_usability_test
python session_tool.py --record --participant P01 --round 1 --task T1
python session_tool.py --analyze
```
判据：输出两轮指标对照表（完成率/理解率/误触发率/恢复率）；`synthetic` 演示数据默认不计入。

### 7.2 第17周 个人项目迁移
```powershell
python week17_migration/regression.py        # 旧规则 vs 新模块 + 8 条单测
cd D:\lesson\xiaolin\Guardian-Star
python -m unittest discover -s tests -v      # 守护星迁移：10 条单测
python src/selftest.py ; python src/mock_run.py
```
判据：单测全过；`regression.py` 输出"变化用例 2/5"；守护星 selftest PASS、mock_run 回归 PASS。

### 7.3 第18周 现场验收
```powershell
python week18_acceptance/acceptance_runner.py
```
判据：`report.json` 中 `all_pass: true`；三例：真机采集 COMPLETED / 设备不可达 TIMEOUT / 重复与过期后恢复。

### 7.4 界面上三个已修点（现场可直接演示）
1. **图片历史**：图像采集页 →「📵 图像历史记录(点击展开)」→ 应显示缩略图（修复前全是 null）；
2. **边缘推理**：先「拍照」→ 点「🔌 边缘推理」→ 约 0.3 s 出结果，标签「近端边缘·本地规则」（修复前会被云端拖 24–60 s）；
3. **人工纠正**：推理后点「✏️ 人工纠正」→ 输入标签 → 出现"模型说 / 人工纠正为"对照（修复前提示"请先执行推理"）。

### 7.5 双状态与队列满（第14周现场演示）
1. 停掉服务端 60–120 s（板子转本地缓存）；
2. 重启服务端 → 页面顶部同步条先显示「📦 本地已保存 N 条，远端尚未接收」→ 补传完成后变「✅ 均已送达」；
3. 若断网超过缓存容量（90 条），页面横幅显示「已丢弃 N 条最旧观测」，串口同时有 `QUEUE FULL, dropped oldest record`。

### 7.6 第15周 异常序列（确定性注入）
```powershell
python week13_14_15_edge_inference/tools/anomaly_replay.py
```
判据：4/4 PASS 并生成 `server/static/w15_anomaly_report.json`（重复/乱序/过期/超时）。
