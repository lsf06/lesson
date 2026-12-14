# 交接清单：这轮补了什么、还缺什么、需要你给什么（2026-11-30）

> **⚠️ 本文是 v1.5–v1.6 时点快照。** 最新状态见 `README.md` 顶部总览与 `DELIVERABLES.md`。
> v1.7.0 已解决其中：模型 Key 可用（商用网关）、第13周目标端推理、第5/6周真实音频、
> 第7周图片历史、第9/12周去重与纠正、第14/15周离线与过期命令、第16/17/18周工具。
> 仍未解决：VPS 公网托管、教师授权端点、第16周第二轮对照、GNSS/MAX30102/板载麦克风/守护星雷达门磁、物理断网。

> 对应提交：见文末「本轮改动清单」。分级口径沿用 `Audit_Fix_Report.md` §12.1。
> **原则**：能上真板、能复跑、能四源对照的才算「已完成」；缺外部条件的写清「需要你给什么」，不伪造。

---

## 0. 一句话现状

原来 18 周里 **A=5 周 / B=6 周 / C=7 周**；这轮用**真机（ESP32-S3-EYE，COM4）+ 真浏览器 + 本地验证**把 **第1周补硬、第15周设备端防重放补成实机、第2/7周真机复验、第8周负样本与阈值分布补齐**，并修掉 **2 个会直接毁掉验收的缺陷**（拍照请求不闭环导致误判 TIMEOUT、requirements 缺 Pillow）。仍不能闭环的 5 类**全部卡在外部条件**（模型额度/教师基线/域名/真人/器件），逐条列在第 2 节。

---

## 1. 这轮实际完成（都可复跑/可核验）

### 1.1 真机（板子真的在跑，串口+服务端+DB+页面四源对照）

| # | 内容 | 关键数字 | 证据 |
|---|---|---|---|
| 1 | **第1周周期上传固件单独烧录**（原缺口：只跑过第7周固件） | 板 IP `10.1.41.175`、`WHO_AM_I=0x90`、`STATS ok=154 fail=0 sensor_err=0`、`POST /api/upload` **285×200**、DB **544 行/233 s** | `evidence/week01/REAL_DEVICE_20261130.md`、`serial_week01*.log`、`flask.log`、`dashboard_20261130.png` |
| 2 | **第15周设备端防重放/过期**（原 C 级）：重复 request_id 跳过、过期任务只回 EXPIRED 收据 | 串口 `Duplicate request_id skipped`、`Task expired, skipped ... now=1796001100 expire_at=1796001081`；DB `EXPIRED/completed_at`；`accelerometer` **Δ=0**；正常请求 PENDING→RECEIVED→COMPLETED **0.88 s** | `evidence/week15/REAL_DEVICE_20261130.md`、`scenario_results.json`、`serial_week15.log`、`flask_week15.log` |
| 3 | **第2/17周“点击采集一次最新数据”真机闭环（浏览器真实 DOM）** | 点击后 **60 ms** 显示“已提交”、**1.06 s** 板子接收、**1.55 s** 完成（AX=-0.75/AY=0.37/AZ=-1.05），DB `COMPLETED` | `evidence/week15/request_flow_20261130.{png,json}` |
| 4 | **第7周按需拍照真机复验** | 新图 8,721 B（≠ 旧图 5,723 B），SOI/EOI 完整，SHA256 `03365D98…`，浏览器 1.05 s 拿到 `source=esp32_camera` | `evidence/week07/REAL_CAPTURE_20261130.{md,json,log}` |

| 5 | **第1周 VPS 平台真机联调**（本次新做） | 板端≈2.3 Hz → 本地 Flask → 平台 `POST /api/data` **201**（id=2464…）；`/api/me` `rows:290`；平台最新行与本地 DB 最新行字段完全一致；页面「VPS 云端记录」50 条；停采后 STALE + 旧时间 | `evidence/week01/VPS_REAL_20261130.md`、`vps_page_live/stale/records*.png` |

### 1.2 修掉的缺陷（每个都有复验，不是“改了就算”）

| # | 缺陷 | 影响 | 修复/复验 |
|---|---|---|---|
| 5 | **拍照请求不闭环（P3 回归）**：JPEG 落盘后不把 `capture` 请求置 COMPLETED | 请求停 `RECEIVED` → 5 s 后 `_check_timeouts()` 误判 `TIMEOUT`，状态图/完成率/统计全错 | 6 个服务端补齐（week13 真机复验：`COMPLETED` 且 6 s 后不翻转；week8/9/10/11/12 用真实设备帧模拟上传逐周 PASS）。见 `evidence/week07/CAPTURE_REQUEST_FIX_20261130.md` |
| 6 | **requirements 缺 Pillow** | 干净机器按 requirements 装完，图片接口直接 500 | 7 个 `requirements.txt` 补 `Pillow>=9.0` |
| 7 | **README 3 处与代码不一致** | 交上去会被指“文档写错” | 已更正：不存在的 `/api/status` → `/api/count`；“第2周无独立 README” → 指向 `README_SUBMIT.md`；第1周“固件未单独验证”口径 → 补 2026-11-30 实机 |

### 1.3 视觉负样本与阈值（原缺口：只有 1 类“全黑”，无阈值分布）

- 对仓库里 **58 张真实设备帧**（sha256 去重、统一缩放到 320×240 灰度）统计亮度/遮挡/过曝/锐度，得到 **4 类真实负样本**：全黑遮挡 1、极暗低对比 1、过曝逆光 4、低锐度雾化 3（正常 49）。
- 给出带**误伤/漏检计数**的候选阈值：`dark_frac>0.9`、`mean<20`、`sat_frac>0.05`、`sharp<25`（在 58 帧上 0 误伤；已明确标注“样本少、场景单一，不等于通用阈值”）。
- 新工具：`tools/frame_usability/collect_negative_samples.py`（可复跑）。
- 证据：`evidence/week08/frame_usability_stats_20261130.md` + CSV。

### 1.4 部署入口（原缺口：只有 Flask dev server）

- 新增 `deploy/`：`gunicorn.conf.py`（timeout 120s > VLM 60s）、`wsgi.py`（可 `--check`）、`egolink.service`（非 root + 加固）、`nginx-egolink.conf`（80→443/TLS/反代/8m/90s）、`deploy.sh`（幂等、不写死密码、rsync 无 `--delete`、部署前 sqlite 备份）、`logrotate`、`README-DEPLOY.md`、`VERIFY_LOCAL.log`。
- 本地真实验证：`py_compile` 通过；`bash -n` 通过；`systemd-analyze verify` 无字段错误；WSGI 入口在 **waitress:8099** 上 `GET / = 200`（104,634 B）、`/api/latest = 200`、静态 200、404 正确；长请求期间并发短请求 32 ms；19 项参数断言全 PASS。
- **平台限制（如实）**：Windows 无 `fcntl`，gunicorn 本机跑不起来 → 用 waitress 验证应用侧，gunicorn 仅静态断言；nginx/TLS/systemd 未在 Linux 实跑。

### 1.5 浏览器真实渲染证据

见 `evidence/week02/…`、`evidence/week06/…`、`evidence/week10/…`、`evidence/week12/…` 等（`tools/ui_evidence/` 可复跑，Chrome CDP，无 playwright 依赖）。第6周时延数字见 `evidence/week06/` 报告（识别器为 shim 时已标注，未冒充真实语音）。

**2026-12-10 新增两个用例**（全量由 10 用例 160 断言 → **12 用例 196 断言全绿**）：
- `week06_clarify.mjs` 18/18：多轮澄清跨轮补槽位 / 45 s TTL / 最多 2 次追问 / 超限真放弃 + 冷却，
  并修掉**「假放弃」真缺陷**（放弃后下一句立刻又开新槽位）。
- `week08_correction.mjs` 18/18：人工纠正浏览器级走通，核心断言是
  **模型原判未被覆盖**（`model_label/score` 前后一致 → 误判可追溯）+ 输入/结果/反馈三方对应。

---

## 2. 还需要**你**提供或操作的（按性价比排序）

> 每条都写了「给什么 → 我/你怎么做 → 能推进哪周」。前 3 条做完，B 类能再转 2–3 周。

### 2.1 ~~可用的语言/视觉模型 Key~~ → **已解决（2026-11-30）**（第4、8、9、13周）

> 第三个 Key（`sk-sp-H.DEEYDI...`）在 token-plan 网关实测可用（`/models` 200、`qwen3.6-flash`/`qwen3.8-max` 均 200）。
> 已重跑：第4周「真实 LLM + 真机」四条用例全 PASS、第8周云端 VLM 6/6、第9周真机帧→云端 VLM、第13周云/回退 4/4。
> 仍缺的只有"**教师授权端点**"这一项（现用商用网关，报告里必须写运行位置）。

- **现状（2026-11-30 实测）**：
  - 旧 Key：格式合法但**额度已耗尽** → `429 insufficient_quota`；
  - 你刚给的第二个 Key：**`401 invalid_api_key`**（长度 115，旧 Key 是 116）——大概率复制时少了 1 个字符，或该 Key 已失效/不是同一个网关。
  - 本机 Ollama `qwen2.5vl:3b`（3.2 GB）可跑真实推理：真机帧→`画面不可用/0.9`、全黑→`1.0`、桌面→`环境正常/0.9`，
    但暴露 1 例高分误判（椅子图→不可用 0.9，已用“描述同一张图”对照排除传图问题）。证据：`evidence/week08/LOCAL_VLM_20261130.md`。
- **需要你给**：一个**能用**的 Key（重新完整复制一次；或到阿里云百炼控制台重新生成/充值）。
  拿到后我只改 `.env`，不改代码，就能把第4/8/9/13 周的“真实云端模型”证据重新跑一遍。
- **本地兜底怎么用**：`.env` 已写好本机配置（`DEEPSEEK_BASE_URL=http://127.0.0.1:11434/v1`、`VLM_MODEL=qwen2.5vl:3b`），
  适合演示“无外网也能判断画面可用性”，页面需标注 `model=qwen2.5vl:3b (local)`，**不能当教师基线**。
- **给完怎么做**：只改 `week13_14_15_edge_inference/server/.env`（以及 `week8/9/13` 同名文件）：
  ```
  DEEPSEEK_API_KEY=<key>
  DEEPSEEK_BASE_URL=<https://.../compatible-mode/v1  或 http://127.0.0.1:11434/v1>
  VLM_MODEL=<模型名，如 qwen3.8-max 或 qwen2.5vl:3b>
  ```
  重启服务 → 真机采一张 → 复跑 `evidence/week08/verify_vlm_real.py` → 归档响应原文。第9周再把“画面不可用→主动询问→冷却”走一遍（脚本/页面都已就绪）。

> **2026-12-09 重要更正**：下面「这套账号是平台 API 账号，不是 SSH 账号，所以网页部署做不到」这句话**是错的**，
> 已用教师提供的完整凭据实测推翻。该账号是**部署账号**：SSH 认证**成功**但被限制为 SFTP-only，
> `/workspace` 可读写，部署机制是上传 `app/server.py` + `control/deploy.json`，平台自动拉容器。
> 真正的阻塞点是**平台侧 Docker 配置 bug**（`docker start failed (125)`：
> `compression cannot be enabled when max file count is 1`），两次复现、容器根本没创建，
> 账号无 Shell 无法修。完整实测见 **`evidence/week01/VPS_DEPLOY_20261209.md`**。
> 原结论保留在下方仅作过程留痕，**请以更正为准**。

### 2.2 【部署】~~VPS 网页托管~~ → **已解决（2026-12-10 真上线）**（第1、18周）

- **结论**：`http://123.58.43.162/groups/linsufan/` **已在公网可访问、能入库、能出图**。
  平台侧 Docker 日志驱动配置已由管理员修好，12-09 那条 `docker start failed (125)` 今天不再出现。
  现场：`state: running`，`app/` 下 3 个正式文件（`server.py` 12,007 B、`index.html` 16,324 B、
  `static/echarts.min.js` 1,029,248 B），无测试残留。
- **怎么证的（不是「应该可以」）**：
  - 公网接口：`GET api/health` → `{"data_dir":"/data"}`；`POST api/upload` **12/12 全 200**；
    `GET api/count` → `{"total":12}`；`GET api/latest` → 真实 `device_id`
  - 浏览器级：无头 Chrome + CDP **12/12 PASS**，ECharts 实例里 `AX/AY/AZ 各 32 点`，canvas 1028×776
  - 证据：`evidence/week01/VPS_LIVE_20261210.md`、`vps_live_20261210.png`、
    `vps_live_page_check_20261210.json`、`vps_status_20261210.json`、`vps_runtime_20261210.log`
- **「传上去就能跑」是错的**——三层改造是必须的，都做了：
  1. 平台**没有 flask** 且**不执行 `pip install`** → 另写零依赖版 `week1_periodic_upload/server_vps/server.py`
     （纯 `http.server` + `sqlite3`，接口与 Flask 版一一对应；**原 Flask 版原样保留**便于对照）
  2. 前端在 `/groups/<账号>/` 子路径 → 4 处改相对路径（`url_for(...)`→`static/echarts.min.js`，
     3 个 `/api/...` 去前导斜杠）
  3. 数据目录是 `/data`（不是 `/workspace/data`）→ `_pick_data_dir()` 按 `/data` 优先
- **还没做完的（如实，别当成已完成）**：
  - 🟡 **真机 → 公网未实机复测**：平台 nginx 强制 Basic 认证（实测不带认证 `POST api/upload` 直接 401），
    固件已加 `Authorization: Basic` 头（`UPLOAD_TARGET_VPS` 分支，默认仍走局域网）；
    但本机 `C://Users//user//esp//esp-idf` **只有 `.git` 空目录、没有 `idf.py`**，编译不了、刷不了。
    协议一致性已用「与固件逐字段相同的请求」（同 `device_id`、同 `%.2f`、同 JSON 键、同 Content-Type）打通。
    → **需要你**：装完整 ESP-IDF 后 `idf.py build flash`，或把板子带来我帮你刷。
  - 🟡 **容器时区 UTC**：`server_time` 比北京时间慢 8 h（同一条记录 `srv 05:39:20` vs `dev 13:39:30`）。
    我**没有擅自改**（`device_time` 本就是设备时间，两者并存能看出链路两端；改了反而和他组口径不一致）。
  - ❌ **第4/8/9/13 周云端大模型在平台上仍不可用**：官方明确「应用不能主动访问外网」。
    要上得向教师申请开放，或做本地规则引擎降级。
  - ❌ **固件内凭据是明文 base64**：课程要求「固件内凭据不要提交公开仓库」，
    正式使用应换独立设备凭据 + 构建期注入。现在这个只够试运行。
- **需要你做的（只剩这一件）**：装 ESP-IDF（或把板子给我），把固件里
  `UPLOAD_TARGET` 从 `UPLOAD_TARGET_LOCAL` 改成 `UPLOAD_TARGET_VPS` 后重刷，第1周就是完整 A 级闭环。

### 2.3 【真人】第16周第二轮对照 + 第12周偏好纠错（第16、12周）

- **现状**：Round 1 已 **4 人 16 条**（P01 现场 / P02·P03 公网远程 / P04 同学经 AI 代理，2026-12-14），完成率 93.75%、理解率 100%、误触发 0%、恢复率 None；**第二轮对照未做**，仍不能报「可用性达标」。
- **需要你给**：**同一批同伴再走一遍 T1–T4**（`--round 2`，同一 participant_id，两轮之间只改一处）+ 固定脚本（`week16_usability_test/README.md`）；第12周另需 1 名真实用户做 3 轮「确认/纠正/忽略/恢复默认」。
- **口径更正（2026-12-14）**：本文件早期写「≥8 人」是误读——大纲原文为「以自愿成年同伴开展形成性测试」，**未规定人数**；缺的是第二轮对照，不是人数。
- 注意：不要外推到儿童/老人；不要采集真实行踪/人脸/健康判断。

### 2.4 【器件】三样硬件（**你已确认暂时没有** → 相应周保持"未验收"）

> 结论：第17周（MAX30102）、第10周（GNSS）、第5/6周（板载麦克风）**没有器件就不做实物验收**，
> 继续沿用"回放/浏览器 Web Speech/仿真"证据并明确标注；这是课程允许的备用路径，不算造假。
> 若之后借到器件，按下表补验即可（每项 1 小时以内）。

| 器件 | 价格量级 | 能推进 | 接上后怎么做 |
|---|---|---|---|
| MAX30102 心率模块（I2C） | ~10–20 元 | 第17周 心率迁移实物化 | 接 I2C（SDA/SCL/3V3/GND），写 1 Hz 采样 + 复现“队列满丢最旧” |
| GNSS 模块（如 ATGM336H，UART/NMEA） | ~30–60 元 | 第10周 真实定位源 | 接 UART，解析 NMEA，`source_states.gps` 从回放改成真实 |
| I2S 数字麦克风（如 INMP441） | ~10–20 元 | 第5、6周 板载拾音 | I2S 采样 → 上传 wav → ASR；板载 EYE 板无麦克风，必须外接 |

### 2.5 【物理操作】10 分钟补真实负样本（第8周）

- 现状：静态真实帧已有 4 类负样本；**运动模糊/局部遮挡**需要你拿板子做：
  1. 手掌完全盖镜头 ×10 张；2. 手指遮 1/3 画面 ×10 张；3. 快速横向晃动同时采集 ×10 张；4. 镜头正对窗户/台灯 ×10 张；5. 正常对照 ×10 张。
- 步骤与命令见 `evidence/week08/NEGATIVE_SAMPLE_PROTOCOL.md`（页面点采集即可，会自动落盘并记 DB）。

### 2.6 【网络环境】第15周“乱序/重放包”补验

- 现状：设备端“重复 request_id / 过期”已实机；但“真实网络分区后旧包重放”只做了**服务端状态注入**。
- 需要你给：可控网络环境（能抓包/重放，例如 `mitmproxy`/路由器限速/断网开关）或同意“状态注入”作为验收口径。

### 2.7 【端侧模型】第13周目标端推理（工作量最大，1–2 天）

- 现状：设备上仍只有 C 阈值规则（`device_infer_accel()`），不是模型；仓库内 `wei/extensions/02_quantize_catdog_model/outputs/catdog_mobilenet_v2.espdl`（2.3 MB）是**已验证过的 ESP-DL 量化模型**（同系列板子有烧录日志），但**标签是 cat/dog，不是本周的场景标签**。
- 如果教师能给“目标端保底模型 + 标签语义”，接进来就能把第13周从 B 推到 A；否则只能作为“目标端推理链路打通”的工程证据，不能宣称完成本周场景任务。
- 这事我没擅自做，原因：要改分区表（当前 2 MB flash / 1.5 MB app 分区）、加 ESP-DL 依赖、重新烧录调试，属于 1–2 天的独立任务，且标签语义与本周任务不一致，做完也不能算“本周验收通过”。

---

## 3. 我不替你做的三件事（边界）

1. **不伪造模型输出**：额度没了就写 502 + failed，不拿 mock 当真实；教师基线没给就不写“已接入”。
2. **不伪造真人数据**：n=2 就是 n=2，不补参与者、不外推到儿童/老人。
3. **不替你在公网动别人的服务**：VPS 上 `8443` 是既有服务，没有你的明确授权我不会碰；部署产物已备好并本地验证，等你给域名/SSH 再落地。

---

## 4. 复跑命令（硬件部分）

```powershell
# 1) ESP-IDF 环境（本机路径写死在 env_setup.ps1）
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
. .\env_setup.ps1

# 2) 第1周周期上传
cd week1_periodic_upload\server ; python app.py            # 另开窗口
cd week1_periodic_upload\esp32_firmware ; Invoke-IdfPy -p COM4 flash
#    串口读 60 s：python <随便一个 pyserial 脚本>，看 STATS/WHO_AM_I

# 3) 第15周 设备端防重放/过期
cd week13_14_15_edge_inference\server ; python app.py
cd week13_14_15_edge_inference\esp32_firmware ; Invoke-IdfPy -p COM4 flash
#    然后跑 evidence/week15 同款场景脚本（见该目录 md 的步骤）

# 4) 浏览器证据（无需 playwright）
node tools\ui_evidence\run.mjs --help
```

---

## 5. 本轮改动清单（便于你 review / 回滚）

```
新增  deploy/                                    # 9 个部署产物 + 本地验证日志
新增  tools/ui_evidence/                          # Chrome CDP 证据工具（7 个用例）
新增  tools/frame_usability/                      # 画面可用性统计工具
新增  evidence/week01/ week07/(部分) week15/ week08/(负样本) week02/06/10/12/(UI)
修改  week7/8/9/10/11/12/13 的 server/app.py      # 拍照请求闭环（P3 回归修复）
修改  week1_vps/8/9/10/11/12/13 的 requirements.txt # 补 Pillow
修改  README.md                                   # 第1/2周口径、附录 A/B、接口更正、附录 C/C.7
新增  evidence/week01/VPS_REAL_20261130.md + 3 张 VPS 页面截图   # 真机→平台联调
修改  VERSION                                     # v1.5.1
修改  week6_voice_interaction/server/templates/index.html  # 第6周时延埋点（最小改动）
```