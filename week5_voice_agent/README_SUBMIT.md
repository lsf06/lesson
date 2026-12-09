# 第5周 提交说明：按键说话与语音播报

> 目录：`week5_voice_agent/` ｜ 版本：`v1.1` ｜ 文档更新：2026-11-30
> 证据等级：**B+（自建 ASR/TTS 服务真实跑通，有 WAV 与 JSON 留证；仍是电脑麦克风，不是板载 I2S 麦克风）**

## 1. 本周解决什么问题

从"说一句话"到"听到回答"，中间每一环都要**可见、可复核**：
录音中 → 原始 WAV 落盘 → 识别文本（含耗时）→ 任务执行 → 播报（含合成引擎与耗时）。

## 2. 运行方式

```bash
cd week5_voice_agent/server
pip install -r requirements.txt
cp .env.example .env
python app.py             # 0.0.0.0:5000
```

需要两样本机条件（缺任一项会走回退路径，页面会明确标注）：

| 条件 | 用途 | 缺失时表现 |
| :--- | :--- | :--- |
| `VOSK_MODEL_DIR` 指向 Vosk 中文模型目录（默认 `D:\lesson\models\vosk-model-small-cn-0.22`） | 离线中文识别 | `/api/asr` 返回可读错误，前端回退到浏览器 Web Speech API |
| Windows 本机（SAPI 中文语音） | 离线语音合成 | `/api/tts` 失败，前端回退到 `speechSynthesis` |

## 3. 链路与运行位置（必须说清）

**主链路（自建，2026-11-30 起）**：

```
[电脑麦克风] --getUserMedia--> [浏览器 AudioContext 重采样 16k/16bit 单声道 PCM + WAV 封装]
        |
        +--POST /api/asr-->  [服务端 Vosk 离线中文模型]  --> 识别文本 + 耗时 + 原始 WAV 落盘
        |
        +--POST /api/nlp-->  [服务端任务执行]            --> 结构化回复（来源/时间/状态）
        |
        +--POST /api/tts-->  [服务端 Windows SAPI 合成]  --> wav URL（带哈希缓存）--> <audio> 播放
```

**回退链路**（主链路不可用时，前端自动降级并在页面标注）：
`getUserMedia` 不可用 → 浏览器 `SpeechRecognition`；`/api/tts` 失败 → 浏览器 `speechSynthesis`。

**关键事实（三条，不要混）**：

1. 识别与合成**在服务端**（本机 Vosk / 本机 SAPI），**不是**在浏览器里做。
   这一点与 2026-11-27 之前的口径不同——那时确实是浏览器 Web Speech API；
2. 拾音设备是**电脑麦克风**，**不是** ESP32-S3-EYE 的板载 I2S 麦克风。板载 I2S 仍未打通；
3. 音频文件**已落盘留证**，每次识别都存一份原始 WAV，可事后复核识别质量。

## 4. 当堂验证怎么做

1. 按住"说话" → 说"重新采集一次" → 松手，页面依次显示：录音中 / 识别文本 / 任务状态 / 播报；
2. 用**文字入口**说同一句，两次结果应一致（对照文字与语音两条入口）；
3. 静音说话（2 s 无内容）→ 应给出"没听清"类可理解提示，且文字入口仍可用；
4. 临时把 `VOSK_MODEL_DIR` 指到不存在的目录 → `/api/asr` 应返回明确错误，前端回退且标注，页面不白屏。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| **端到端一次真实往返**：录音 2.56 s → ASR `elapsed_s=0.919` → 文本"查看最新数据茶" → TTS `sapi-zh` `elapsed_s=0.194` → 页面播报 | `server/static/audio/e2e_week5_20261130.json` + `e2e_week5_20261130.png` |
| 原始录音留证（8 个 WAV，16 kHz 单声道） | `server/static/audio/asr_20261130_1117*.wav` … `asr_20261130_112013.wav` |
| 静音用例：无声输入的可读反馈 | `server/static/audio/case_silence.json` + `case_silence.png`（`silence_2s.wav`） |
| ASR 不可用用例：模型缺失时的降级与提示 | `server/static/audio/case_asr_unavailable.json` + `case_asr_unavailable.png` |
| 识别真值来源（音频怎么来的） | 见 §7 |
| 5 个场景 + 异常处理清单 | 根 `README.md` §5.3、§5.4 |
| 接口实现 | `server/app.py`：`/api/asr`（Vosk）、`/api/tts`（SAPI）；前端 `server/templates/index.html:484-600` |

> 注：`server/static/audio/` 与 `server/static/tts/` 是**运行时产物**，被 `.gitignore` 排除（体积大）。
> 上表 JSON / PNG 是本次留证的索引，音频本体在本地可重放；
> 如需在 clone 后复核，请按 §7 用同一段音频重跑 `/api/asr`。

## 6. 与大纲的差距（不隐瞒）

- **板载麦克风（I2S）未打通**：ESP32-S3-EYE 的 I2S 音频链路没调通，拾音来自电脑麦克风。
  这是大纲允许的降级路径（"设备音频未就绪时使用电脑音频，但明确运行位置"），
  **不是**完成了端侧拾音。补证条件：打通 I2S + 一次真实语音往返并归档板端录音。
- **识别质量只做过个位数样本**：现有 WAV 共 8 段，其中含 1 段静音，
  "查看最新数据茶"这类尾字误识是 3B 级小模型的典型表现（把"呀"识别成"茶"）。
  未做字错率（CER）统计，不能宣称识别准确率。
- **无云端 ASR/TTS**：教师网关 `/audio/transcriptions` 返回 404、`/audio/speech` 返回 400，
  故全部走本机离线方案，未接入任何云语音服务。
- **未做方言/噪声场景**：只有安静环境下的普通话短句。

## 7. 音频真值来源与复核方式

本次测试用的两段原始音频是**课程提供的语音样例**（已随仓库放在 `week5_voice_agent/sample_audio/`）：

| 文件 | md5 | 用途 |
| :--- | :--- | :--- |
| `sample_audio/hiesp.wav` | `d102af32593777db42b36a27b463bb7f` | 与 `static/audio/asr_20261130_111759.wav` **md5 完全一致** → 该次识别的原始输入 |
| `sample_audio/hilexin.wav` | `d7f204736adb162d311f7ff44bc64128` | 与 `static/audio/asr_20261130_111800.wav` **md5 完全一致** → 该次识别的原始输入 |

复核方法（不依赖本机缓存）：

```bash
# 1) 起服务
cd week5_voice_agent/server && python app.py

# 2) 直接拿课程资料里的原始音频打 /api/asr，看返回文本与耗时
curl -X POST --data-binary @../sample_audio/hiesp.wav \
     -H "Content-Type: audio/wav" http://127.0.0.1:5000/api/asr
```

> 说明：这两段是**课程提供的语音样例**，不是 ESP32 板端采集的音频。
> 归档目的是让"识别结果可复核"，不构成"板载麦克风已打通"的证据。

---
**复现所需**：Chrome/Edge + 麦克风；Python 环境；Vosk 中文模型（离线）；Windows SAPI（离线合成）。