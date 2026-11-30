# tools/ui_evidence —— headless Chrome + CDP 真实渲染取证工具

零 npm 依赖：只用 **Node 内置能力**（node:child_process / node:http / 内置 WebSocket）+ **Chrome 自带 CDP**。
没有 playwright / selenium / jsdom，也没有装任何 npm 包。

`
tools/ui_evidence/
├── run.mjs          入口：起服务 → 起 Chrome → 跑用例 → 关服务/关 Chrome → 汇总
├── cdp.mjs          CDP 客户端 + headless Chrome 启动/关闭
├── page.mjs         页面封装：navigate / waitFor / click / type / 读 DOM / 截图 / 控制台错误 / 网络耗时 / Fetch 拦截
├── http.mjs         用 node:http 发请求（避开 Node 24 undici 的 assert(!this.paused) 崩溃）
├── servers.mjs      按端口起停各周 Flask（import app + init_* + app.run），绝不使用 5000
├── report.mjs       断言记录器：输出 report.md + assertions.json + 指标 + 步骤时间线
├── probe_db.py      只读取证：导出各周 SQLite 原始行（--sql / --summary / --exec）
├── http_probe.py    独立 HTTP 客户端测 /api/nlp 真实往返耗时
├── summarize.mjs    汇总所有 evidence/<week>/assertions.json → evidence/ui_evidence/summary.md|json
└── cases/           每个用例一个文件
`

## 一键复跑

`powershell
cd <repo根>

# 跑全部用例（约 6~8 分钟，其中第 7 周真实超时用例要 95 秒）
node tools/ui_evidence/run.mjs

# 只跑某周 / 某个用例
node tools/ui_evidence/run.mjs week6
node tools/ui_evidence/run.mjs week07_image_capture
node tools/ui_evidence/run.mjs --list

# 分批跑完后重新生成总表（run.mjs 只汇总它自己那批）
node tools/ui_evidence/summarize.mjs
`

- 退出码：全部 PASS → 0；出现 FAIL/ERROR → 1；端口被占/环境异常 → 2。
- 若端口已被占用，脚本会**直接失败并报错**（避免和主代理的真机联调串台），不会静默复用。
- 证据写到 evidence/weekXX/：report.md（人看）、assertions.json（机器看）、*.png 截图、server_*.log 服务日志，以及各用例自己的原始数据（latency_samples.json / source_cards.json / db_snapshot.json 等）。
- 汇总写到 evidence/ui_evidence/summary.md 与 summary.json，运行日志 evidence/ui_evidence/run.log。

### 依赖与前置

| 项 | 要求 |
| :-- | :-- |
| Chrome | C:\Program Files\Google\Chrome\Application\chrome.exe（或设环境变量 CHROME_PATH），需支持 --headless=new + --remote-debugging-port |
| Python | C:\Users\user\AppData\Local\Python310\python.exe（或设 UI_EVIDENCE_PYTHON）；已装 flask / flask_cors |
| Node | ≥ 22（需要全局 WebSocket）；实测 v24.22.1 |
| 端口 | 5002 / 5006 / 5007 / 5010 / 5012 / 5014；**不使用 5000** |
| 网络 | 不需要；第14周用例故意用 ENABLE_CLOUD_INFER=false 起服务，避免真的打云端模型 |

## 每个用例断言了什么

> 约定：**真实** = 真实 Chrome 渲染 + 真实后端返回；**注入** = 用 CDP Fetch 或后端测试接口构造的状态。报告里逐条标注。

### week13_dashboard（第13周 仪表盘，端口 5014）

| # | 断言 |
| :-- | :-- |
| 1 | 页面标题是设备仪表盘（不是错误页） |
| 2 | document.body.innerText 长度 > 300（不是空壳） |
| 3 | #chart canvas 存在且 CSS 尺寸 > 200x100 |
| 4 | **canvas 像素级**：非透明像素占比 > 1%（getImageData 全量扫描） |
| 5 | 绘制内容 bbox 宽度 > 画布 50%（真的画了曲线，不是一角小点） |
| 6 | canvas 颜色数 > 3（有曲线/网格，不是纯色块） |
| 7 | window.chart.getOption().series[*].data.length > 0 |
| 8 | #ax/#ay/#az 文本是数字（不是 --） |
| 9 | #total-records 是正整数 |
| 10 | #no-data-overlay 已 display:none |
| 11 | 卡片数值与 GET /api/latest 一致（±0.006 四舍五入误差）→ 证明不是写死文本 |
| 12 | Runtime.exceptionThrown + console.error 数量 = 0 |
| 13 | 库内能查到同源 accelerometer 行（probe_db.py） |

### week02_request_collection（第2周 采集请求状态链，端口 5002）

真实鼠标点击 #req-btn（Input.dispatchMouseEvent），并用页面内 fetch 探针拿完整 request_id：

| # | 断言 |
| :-- | :-- |
| 1 | 页面真实渲染（canvas + innerText > 200） |
| 2 | 点击后状态变为「已提交: request_id 后 13 位」 |
| 3 | 状态样式为 pending |
| 4 | 后端返回 PENDING + 新 request_id |
| 5 | **新 request_id 出现在 DOM**（后 13 位比对） |
| 6 | 状态链走到终态（完成 或 超时），不卡住 |
| 7 | 无设备时显示「超时」而不是伪造「完成」 |
| 8 | 轮询接口返回 PENDING/TIMEOUT（无假 COMPLETED） |
| 9 | 库内能查到该 request 行 |
| 10 | 该行状态不是 COMPLETED |
| 11 | 全程无 JS 控制台错误 |

### week06_voice_latency（第6周 时延实测，端口 5006）

时延全部用页面内 performance.now() 同一条时间轴：

- t_enter：document 捕获阶段监听 keydown（回车），**早于**页面内联 onkeydown
- submit：页面埋点 uiPerfMark('submit')（sendNlp() 开始）
- first_response：/api/nlp 响应到达（= 页面 firstFeedbackTime 语义）
- task_complete：回复已 addChatMsg + TTS 已发起（= 页面 taskCompleteTime 语义）
- **(a) 首次反馈 = first_response − t_enter**；**(b) 任务完成 = task_complete − t_enter**

用例结构：

1. 文字入口「查看最新数据」× 6（快速路径，输出中位数/最小/最大）
2. 文字入口「帮我采集一次」× 3（服务端 10s 轮询、无设备 → 慢路径）
3. 浏览器侧 HTTP 往返：Network.requestWillBeSent → loadingFinished
4. **取消后迟到结果隔离**：采集任务执行中点 #stop-btn，等 13s（越过服务端 10s 轮询）后断言：
   - 出现「已取消」
   - 迟到结果**没有**被渲染成「采集成功」
   - 迟到结果**没有**触发「设备无响应 / 采集失败」动作
   - TTS speak() 调用数未增加
   - #stop-btn 回到 disabled
   - 埋点出现 cancel_click + late_cancelled，且**没有** task_complete
5. **stale（被顶替的结果）隔离**：长任务在跑时提交第二个任务，旧任务返回 task_state=stale
   - 埋点出现 stale_ignored
   - 旧任务结果不进聊天区
   - 新任务回复正常渲染
   - 全程只播放 1 次 TTS
6. 语音入口（**SpeechRecognition 为注入 shim**）：按住 #voice-btn → 识别 → 提交 → 完成，只代表**前端状态机**时延
7. 独立 Python 客户端测 /api/nlp 真实 HTTP 往返（含服务端处理）

#### 第6周页面埋点（week6_voice_interaction/server/templates/index.html）

新增 15 行、改 1 行（stale 分支加一行埋点），**不改任何业务逻辑**：

`
+function uiPerfMark(name, extra){ ... performance.mark('ui:'+name) ... }
 sendNlp():             +uiPerfMark('submit', text)
 .then(d):              +uiPerfMark('first_response', {task_state, request_id})
 stale 分支:             +uiPerfMark('stale_ignored', rid)
 cancelled 分支:         +uiPerfMark('late_cancelled', rid)
 taskCompleteTime 之后:  +uiPerfMark('task_complete', {task_state, request_id})
 speakText():           +uiPerfMark('tts_speak', text)
 cancelNlp():           +uiPerfMark('cancel_click')
`

读取方式：window.__uiPerf.marks（元素 {name, t, wall, extra}，t 是 performance.now()）。
完整 diff 见 evidence/week06/page_instrumentation.diff。

### week07_image_capture（第7周 图像采集，端口 5007）

| 段 | 断言 |
| :-- | :-- |
| A 真实失败（约 95s） | 点「拍照」后立刻清空旧图并显示「采集进行中」（不拿旧图充新图）；30s 后进入「等待ESP32拍照重试」；3 次后进入失败态：.capture-error 有文案、状态条 ❌、徽章 ❌ 采集失败、图像区无 img |
| 采集时间 | /api/image_history 有数据；历史列表 .h-time 是 YYYY-MM-DD ...（采集时间），.h-src 是「📷 实时」/「📁 预存（回放）」 |
| B 注入响应（CDP Fetch） | ① source=precaptured → 徽章「📁 预存图片（回放）」+ 状态「摄像头不可用，使用预存图片」+ 图片进了图像区；② source=recent_cache → .cache-warning 含「非本次实时拍摄」+ 后端 captured_at |
| 控制台 | 无 JS 错误 |

> B 段的响应是 **CDP Fetch 注入**，只证明前端渲染分支；A 段才是后端真实返回。

### week10_multi_source_states（第10周 多源状态，端口 5010）

| # | 断言 |
| :-- | :-- |
| 1 | /api/source_states 返回 ≥ 4 个源 |
| 2 | 后端 gps status=no_fix（不是 failed） |
| 3 | 4 张卡片都渲染 |
| 4 | 每张卡片都有数据年龄文本（x秒前 / x分x秒前 / 刚刚 / --） |
| 5 | 存在 [已过期] 陈旧态（.sc-age.stale） |
| 6 | 陈旧卡片有 .source-card.stale 或「🟡 过期」徽章 |
| 7 | GPS 卡片徽章是「🔵 无有效解（非故障）」 |
| 8 | **no_fix 没被写成故障**（徽章无「失败」、无 failed 类） |
| 9 | no_fix 卡片仍保留上次成功值（「陈旧数据：lat=31.2304 ...」） |
| 10 | 库内 gps 行与 DOM 一致（no_fix + previous_value） |
| 11 | 无 JS 控制台错误 |

只读用例：不调用 /api/simulate_no_fix，不改库。

### week12_preferences（第12周 偏好设置，端口 5012）

| # | 断言 |
| :-- | :-- |
| 1 | 偏好面板可见，#prefs-version 是 v<数字> |
| 2 | 点「⏰ 稍后(30s)」（真实点击弹窗按钮）后出现「偏好已记录」toast |
| 3 | 偏好列表出现 event_snooze_900001 |
| 4 | 列表显示该偏好过期时间（(过期:HH:MM:SS)） |
| 5 | 配置版本号 +1 |
| 6 | 后端 /api/preferences 版本与 DOM 一致 |
| 7 | 点「🔄 恢复默认」后 toast 含「恢复默认」 |
| 8 | 列表清空为「暂无偏好记录」 |
| 9 | 版本号继续 +1 |
| 10 | 库内只剩 _RESET_ 标记行 |
| 11 | 无 JS 控制台错误 |

### week14_offline（第14周 断网态，端口 5014）

| # | 断言 |
| :-- | :-- |
| 1 | /api/offline_status → offline_mode=true、cloud_available=false |
| 2 | #offline-banner class 含 visible |
| 3 | 横幅在视口真实可见（宽高 > 0、display ≠ none） |
| 4 | 横幅文案含「本地安全推理」 |
| 5 | tools/backfill_fixture.py 注入返回 PASS（recovered + simulated） |
| 6 | /api/history 有 delivery_status=recovered + data_origin=simulated 行 |
| 7 | 这些行 retransmit_ts - original_ts ≥ 30s（本地缓存后才送达） |
| 8 | 多源卡片显示「📦 已接收（补传）+ 原始时间」 |
| 9 | 多源卡片同时显示数据年龄 |
| 10 | 历史表出现「📦 补传」徽章 |
| 11 | 补传行同时标「🧪 注入样例」（未冒充真机） |
| 12 | 注入一条实时上行 → 服务端判 live |
| 13 | /api/history 同时有 live 与 recovered 注入行 |
| 14 | 卡片切到「✅ 已接收（实时）」（与补传态互斥） |
| 15 | 同一页面既呈现过「补传」也呈现过「实时」双状态 |
| 16 | 无 JS 控制台错误 |

## 明确没验成 / 需要人工或真机补验

| 项 | 状态 | 原因 / 补验步骤 |
| :-- | :-- | :-- |
| 第6周**真实语音识别**时延 | **未验** | headless 无麦克风、无 SpeechRecognition；用例里用注入 shim 只测前端状态机。补验：带麦克风的桌面 Chrome 打开 http://<ip>:5006/，按住「🎤 按住说话」说「查看最新数据」，读页面底部「🎤→首响应 / 🎤→完成」数值，重复 ≥5 次取中位数 |
| 第2周「设备接收 / 完成」两态 | **未验（无设备）** | 本机没有 ESP32 轮询 /api/pending_request；页面如实显示「超时」。补验：板子在线时点一次按钮，应依次看到「已提交 → 板子已接收 → ✅ 完成 AX=…」 |
| 第7周「本次实时拍摄」成功态 | **未验（无 ESP32-CAM）** | 真实路径只能到失败态；source=esp32_camera 分支需真机拍照上传。补验：板子拍照上传后点「拍照」，徽章应显示「📷 实时拍摄（ESP32-CAM）」 |
| 第14周真机断网补传 | **未验** | 本用例用 ENABLE_CLOUD_INFER=false 构造配置级离线 + backfill_fixture.py 注入补传行。真机拔网/恢复补传需实物复测 |
| 第14周「本地已保存、远端待接收」字面文案 | **不存在** | 全仓无此文案；服务端只收到已补传成功的数据，没有「待接收」状态。等价语义由「📦 已接收（补传）+ 原始时间」「✅ 已接收（实时）」承担（已断言） |
| 各周数值是新采集还是历史 | 历史/演示 | 页面数值来自各周 SQLite 库内既有行（部分库还被主代理的真机联调写入）；本工具只主张「页面渲染正确」，不主张「数据是本次采集」 |

## 端口纪律

| 周 | 端口 | 服务目录 |
| :-- | :-- | :-- |
| 第2周 | 5002 | week2_request_collection/server |
| 第6周 | 5006 | week6_voice_interaction/server |
| 第7周 | 5007 | week7_image_capture/server |
| 第10周 | 5010 | week10_multi_source_state/server |
| 第12周 | 5012 | week12_feedback_preferences/server |
| 第13/14/15周 | 5014 | week13_14_15_edge_inference/server |

**5000 端口一律不用**（主代理在那里做真机联调）。run.mjs 会在启动前检查端口，被占用就失败退出。

## 常见问题

- **CDP timeout / Chrome 起不来**：确认没有残留 chrome.exe 占着调试端口；本工具每次用临时 --user-data-dir，结束会删。
- **端口 xxx 已被占用**：上一条 run 没退干净，按端口找 PID 杀掉：
  `powershell
  Get-NetTCPConnection -LocalPort 5006 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
  `
- **第14周用例重复跑会累积注入行**：每跑一次往 accelerometer 加 2~3 行 data_origin='simulated'（页面标「🧪 注入样例」）。清理：
  `powershell
  python tools/ui_evidence/probe_db.py --db week1314 --exec "DELETE FROM accelerometer WHERE data_origin='simulated'"
  `
- **报告里的中文在 PowerShell 里显示乱码**：文件本身是 UTF-8；用 Get-Content -Encoding UTF8 或编辑器打开。
