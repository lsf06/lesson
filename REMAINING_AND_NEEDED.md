# 交接清单：这轮补了什么、还缺什么、需要你给什么（2026-11-30）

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

---

## 2. 还需要**你**提供或操作的（按性价比排序）

> 每条都写了「给什么 → 我/你怎么做 → 能推进哪周」。前 3 条做完，B 类能再转 2–3 周。

### 2.1 【最优先】教师授权的语言/视觉服务（第4、8、9、13周）

- **现状（已推进）**：云端 token-plan 额度 11-30 耗尽（`429`），但我已把本机 Ollama 视觉模型 `qwen2.5vl:3b`（3.2 GB）拉下来并跑通：
  真机帧 → `画面不可用/0.9`、全黑回放 → `画面不可用/1.0`、桌面样例 → `环境正常/0.9`；
  同时暴露 **1 例高分误判**（椅子图被判“画面不可用 0.9”，已用“描述同一张图”对照实验证明不是传图问题）。
  证据：`evidence/week08/LOCAL_VLM_20261130.md`、`evidence/week09/REAL_20261130.md`。
- **还需要你给**：
  1. 教师授权运行时的 `base_url + key + 模型名`（第4/13周“授权语言服务”、第8/9周“教师基线”必须用它，本地 3B 不能替代）；
  2. 或一个有额度的云端 Key（把 `.env` 的 `DEEPSEEK_API_KEY/BASE_URL/VLM_MODEL` 换掉即可，不用改代码）。
- **本地兜底怎么用**：`.env` 已写好本机配置（`DEEPSEEK_BASE_URL=http://127.0.0.1:11434/v1`、`VLM_MODEL=qwen2.5vl:3b`），
  适合演示“无外网也能判断画面可用性”，页面需标注 `model=qwen2.5vl:3b (local)`，**不能当教师基线**。
- **给完怎么做**：只改 `week13_14_15_edge_inference/server/.env`（以及 `week8/9/13` 同名文件）：
  ```
  DEEPSEEK_API_KEY=<key>
  DEEPSEEK_BASE_URL=<https://.../compatible-mode/v1  或 http://127.0.0.1:11434/v1>
  VLM_MODEL=<模型名，如 qwen3.8-max 或 qwen2.5vl:3b>
  ```
  重启服务 → 真机采一张 → 复跑 `evidence/week08/verify_vlm_real.py` → 归档响应原文。第9周再把“画面不可用→主动询问→冷却”走一遍（脚本/页面都已就绪）。

### 2.2 【部署】域名 + DNS + VPS SSH + 备案（第1、18周“部署入口”）

- **现状**：代码与部署产物齐全，缺的是外部条件；VPS `123.58.43.162:8443` 上已有别的服务（数据面），默认方案**不碰它**。
- **需要你给**：
  1. 一个解析到 `123.58.43.162` 的域名（Let's Encrypt 不给纯 IP 签证书）；
  2. VPS 的 SSH 方式（root 或 sudo 账号；**凭据不要发在聊天里，放本机 `~/.ssh` 或临时环境变量**）；
  3. 80/443 安全组 + ufw 放行；境内主机通常还需 **ICP 备案**，没有备案就只能用非标端口；
  4. 是否允许把当前 `8443` 服务让位/共存，以及能否重启服务。
- **给完怎么做**：按 `deploy/README-DEPLOY.md` 逐步执行（`deploy.sh` 幂等，失败即退出；会先备份 SQLite、不覆盖 `.env`/数据库/抓拍图）。

### 2.3 【真人】可用性测试 ≥8 人 + 第12周偏好纠错（第16、12周）

- **现状**：n=2，只够定位问题，不能报“用户满意/可用性达标”。
- **需要你给**：≥8 名自愿成年同伴 + 半天时间 + 固定脚本（`week16_usability_test/README.md` 里有现成脚本与记录表）；第12周另需 1 名真实用户做 3 轮“确认/纠正/忽略/恢复默认”。
- 注意：不要外推到儿童/老人；不要采集真实行踪/人脸/健康判断。

### 2.4 【器件】三样硬件（有就能补，没有就保持“未验收”）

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
修改  README.md                                   # 第1/2周口径、附录 A/B、接口更正、附录 C
修改  VERSION                                     # v1.5
修改  week6_voice_interaction/server/templates/index.html  # 第6周时延埋点（最小改动）
```