# 第5周 证据（真实音频链路）

> 归档：2026-11-30。本目录是 `week5_voice_agent/server/static/audio/` 的**只读副本**。
> 原目录被 `.gitignore` 排除（运行时自动生成、体积随使用增长），但它是本周唯一的证据本体，
> 若不入库，clone 者无法核验"识别真的发生过"。故按第18周「原始留证入库」的要求复制一份。

## 文件与可核验结论

| 文件 | 类型 | 可核验的结论 |
| :--- | :--- | :--- |
| `e2e_week5_20261130.json` | 端到端用例 | 一次完整往返：录音 **2.56 s** → ASR `elapsed_s=0.919`（Vosk 离线）→ 文本「查看最新数据茶」→ TTS `sapi-zh` `elapsed_s=0.194` → 页面播报。含 JS 控制台记录与页面 DOM 尾部 |
| `e2e_week5_20261130.png` | 截图 | 上述用例的页面现场（含时延面板与会话区） |
| `asr_20261130_111759.wav` … `asr_20261130_112013.wav` | 8 段原始录音 | 每次 `/api/asr` 调用都会把收到的音频原样存盘，用于事后复核识别质量 |
| `case_silence.json` / `case_silence.png` | 静音用例 | 2 s 无声输入时的可理解提示，且文字入口仍可用 |
| `case_asr_unavailable.json` / `case_asr_unavailable.png` | 降级用例 | Vosk 模型缺失/不可用时的明确错误提示与回退标注，页面不白屏 |
| `fake_mic_0_query.wav` / `fake_mic_1_collect.wav` | 输入样本 | 两条指令的原始音频（查询类 / 采集类） |
| `silence_2s.wav` | 输入样本 | 静音用例的输入 |

## 音频真值来源（重要，避免误读）

第 1、2 段录音并非电脑麦克风现场录制，而是**课程提供的语音样例**：

| 本目录文件 | md5 | 来源 |
| :--- | :--- | :--- |
| `asr_20261130_111759.wav` | `d102af32593777db42b36a27b463bb7f` | 与 `week5_voice_agent/sample_audio/hiesp.wav` **逐字节相同** |
| `asr_20261130_111800.wav` | `d7f204736adb162d311f7ff44bc64128` | 与 `week5_voice_agent/sample_audio/hilexin.wav` **逐字节相同** |

另外 6 段来自现场麦克风（含静音用例）。这样处理是为了让"识别结果可复核"——
用同一段音频重放能对出同一结果。

> ⚠️ 边界：这些话样**不是** ESP32-S3-EYE 板载 I2S 麦克风采集的。
> 板载麦克风链路未打通，本周拾音为「电脑麦克风 / 注入音频」，页面已标注运行位置。

## 复跑方法

```bash
cd week5_voice_agent/server && python app.py      # 需要 Vosk 中文模型 + Windows SAPI

# 用归档的原始音频重打 /api/asr，对照文本与耗时
curl -X POST --data-binary @../../evidence/week05/asr_20261130_111759.wav \
     -H "Content-Type: audio/wav" http://127.0.0.1:5000/api/asr
```

## 没有入库的内容

| 内容 | 原因 |
| :--- | :--- |
| `week5_voice_agent/server/static/tts/*.wav`（6 个，2.1 MB） | SAPI 合成缓存，内容由文本决定、可随时重生成，不构成"事实证据" |
| Vosk 模型本体（`vosk-model-small-cn-0.22`，约 40 MB） | 第三方模型文件，不随仓库分发；按 README 说明自行下载 |