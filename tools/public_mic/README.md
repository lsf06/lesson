# 让公网页「按住说话」真正可用

## 一句话

双击 `enable_public_mic.bat`，浏览器会直接打开公网控制台，之后按住 🎙 说话就能识别（走服务器本地 Vosk，不联网）。

## 为什么需要这一步

公网地址是 `http://123.58.43.162/groups/linsufan/`，明文 http + 非 localhost，浏览器判定它是**非安全上下文**（`isSecureContext = false`）。按浏览器硬规定，这种页面**根本不暴露麦克风接口** —— `navigator.mediaDevices` 是 `undefined`，不是 `undefined` 里的方法报错，而是整个对象不存在。

所以：

- 点麦克风报 `not-allowed`，跟耳机、权限弹窗、Google 能不能连，**都没有关系**
- 服务器端再怎么写代码也绕不过去，这是浏览器端的规定
- 本机 `http://127.0.0.1:5000/` 之所以能按住说话，是因为 `127.0.0.1` 本身算安全上下文

Chrome 给了一个口子：把**指定的 origin** 当作安全上下文对待。这就是本目录存在的唯一原因。

## 用法一：双击（推荐）

```
tools/public_mic/enable_public_mic.bat
```

脚本做的事：

1. 在常见路径里找 `chrome.exe`
2. 带 `--unsafely-treat-insecure-origin-as-secure=http://123.58.43.162` 启动
3. 用**独立的 `--user-data-dir`**（`%LOCALAPPDATA%\LessonMicProfile`）

第 3 点是必须的，也是最容易踩的坑：**Chrome 已经在运行时，新启动的进程会把命令行参数交给已有实例然后自己退出，flag 完全不生效**。独立 profile 才能保证起一个真正带参数的实例。

代价是这个窗口是新配置（没有你平时的书签和登录），但对课程演示没有任何影响，且只会创建一次。

## 用法二：手动设 flag（不用 bat 也行）

1. 地址栏输入 `chrome://flags/#unsafely-treat-insecure-origin-as-secure`
2. 在输入框里填 **`http://123.58.43.162`**
   - ⚠️ 只填到端口，**不要带路径**。填 `http://123.58.43.162/groups/linsufan` 是不生效的
3. 右侧下拉选 **Enabled**
4. 点右下 **Relaunch** 重启浏览器
5. 回到 `http://123.58.43.162/groups/linsufan/`，按住 🎙 说话

页面本身也放了这两个按钮：非安全上下文时，状态栏会直接显示「📋 复制本页地址」和「🔄 已启用，复测」，复制出来的就是精确的 origin，不用手打。

## 实测结论（2026-12-11）

`tools/capture_check/verify_public_mic_flag.mjs`，带同样的 flag，在真实公网页上按真实 UI 事件（`mousedown` / `mouseup` 打在 `#voice-btn` 上）跑出来的结果：

| 检查项 | 结果 |
|---|---|
| `isSecureContext` | `false` → **`true`** |
| `navigator.mediaDevices.getUserMedia` | 不存在 → **存在，拿到 live 轨道** |
| 按下后进入录音态 | ✅ `voice-status recording`，engine = `local-vosk` |
| 服务端 `/api/asr` 返回 | `ok=true`，`text="现在几点了现在几点了"`，`engine=public-vosk`，`elapsed_s=7.657`，`duration_s=4.35` |
| 识别文字进对话区 | ✅ |

关于测试方法要说明白的地方：

- 麦克风输入是 Chrome 的假设备注入的真实 WAV（三件套：`--use-fake-ui-for-media-stream` + `--use-fake-device-for-media-stream` + `--use-file-for-fake-audio-capture=<wav>`），走的是和真麦克风**完全相同**的 `getUserMedia → ScriptProcessor` 链路，只是采样来源换成了文件。
- 识别文本重复了两遍，是因为假音频在循环播放，4.35 秒里放了两次同一句。真麦克风不会这样。
- **真麦克风那一次必须由本人按**，任何脚本都代按不了。设好 flag 后按住说一句，页面状态栏会从「🔴 录音中…」变成「📝 识别结果: "..."」，并把它发进对话。

## 没设 flag 时的退路

不是死路。页面上还有两条已经实测可用的路径：

1. **📁 选择音频文件识别** —— 选一个 wav/mp3/m4a，前端解码成 16k PCM 上传，服务器本地 Vosk 识别。不受安全上下文限制，任何浏览器可用，不联网。
2. **文字输入** —— 直接打字，走同一套 NLP。

这两条都在 `evidence/week13/` 里有对应证据，不是纸面功能。
