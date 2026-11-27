# Week 13: 连接目标端推理与联网服务 — 测试报告

> 项目：group01_esp32s3eye | EgoLink DevBench  
> 日期：2026-10-13  
> 分支：week13_edge_inference
>
> ✅ **证据等级声明（2026-11-27 更新）**：云端视觉路径**已跑通真实模型**（qwen3.8-max，阿里云 token-plan 网关），
> 记录见 `evidence/week13/cloud_infer_cases_20261127.txt`（4/4 通过）。
> **仍未做**的是设备端推理——ESP32 上没有部署任何模型，`source=local_near_edge` 走的是规则，不是模型。
> 因此本报告可证明「云端可用 / 云端不可用时的本地回退」，**不能**证明目标端推理能力。
> 代码位置已于 2026-11-27 变化：mock 块改为配置块 + `_real_infer()`，原行号（`:1238/:1245/:1263`）不再对应，请以
> `grep -n "ENABLE_MOCK_VISION\|_real_infer\|VLM_MODEL" server/app.py` 现查为准。
> week9~week13 各有一份同源拷贝，本次一并改造（6 个文件块内容一致，md5 相同）。
> 第五节启动路径已更正为 `week13_14_15_edge_inference`。

---

## 〇、2026-11-27 补正（云端视觉路径）

1. **模型名原为硬编码**：`model='deepseek-chat'` 共 13 处（含本目录 2 处），换任何非 DeepSeek 端点都会 `model not found`。
   现已改为 `LLM_MODEL` / `VLM_MODEL` 环境变量，默认值不变。
2. **修复一处真实缺陷**：`/api/infer` 云端分支此前会把图片 base64 编好，却**从未放进请求体**
   （原 `messages` 里只有一句"描述这张图片内容"），等于让模型凭空描述一张它看不到的图。
   现按 OpenAI 兼容多模态格式传 `data:image/jpeg;base64,...`。
3. **该缺陷的回归测试**：`server/test_cloud_infer_payload.py`，用本地假端点抓请求体，
   断言 `image_url` 存在且 base64 长度与源文件一致。2026-11-27 实跑通过（图片 5723 B → base64 7632 字符）。
   该测试**只验证请求格式**，不验证模型效果，不作为模型能力证据。
4. **云端路径已取得真实结果（2026-11-27 11:37 起）**：接入阿里云 token-plan 网关
   （`https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，模型 `qwen3.8-max`）。
   记录 `evidence/week13/cloud_infer_cases_20261127.txt`，由 `verify_cloud_and_fallback.py` 生成，4/4 通过：

   | 段 | 请求 | 结果 |
   | -- | ---- | ---- |
   | A | `POST /api/infer`（云端优先） | `source=cloud`、`model_version=qwen3.8-max`、`环境正常 0.92`、6.69 s |
   | B | `POST /api/infer_image` | `环境正常 0.95`、3.26 s、5.79 MB 原图缩到 768 px 后 58.9 KB 发出 |
   | C | `POST /api/infer`（`DEEPSEEK_BASE_URL` 指向不可达地址） | 回退 `source=local_near_edge`，7.56 s |
   | D | `GET /api/offline_status` | `offline_mode=true`、`cloud_available=false`，横幅文案正确 |

   **C 段是状态注入**（改 base_url 指向 `127.0.0.1:9`），不是真拔网线；记录里已标注。
   另：无设备在场时，`source_states.camera` 的时间戳由脚本临时置为"刚刚"，否则服务端按"画面过期"
   先行返回、走不到云端分支；脚本结束时已还原原值，注入前后值都打印在记录里。
5. **修复一处会伪造成绩的默认值**：`/api/infer` 云端分支解析失败时原先默认
   `label="环境正常" / score=0.85`，等于把"模型没按格式回答"包装成一次高置信成功。
   现改为 `label="未识别" / score=0.0 / status=uncertain`，并回传 `raw_text`。
6. **本地回退的分数加了标注**：`score=0.85` 是规则固定分、不是模型输出，
   响应里新增 `score_note` 说明；`source` 字段仍为 `local_near_edge`。

---

## 一、测试环境

| 组件 | 详情 |
|------|------|
| 设备端 | ESP32-S3-EYE QMA6100P @ COM4 |
| 近端边缘 | Flask @ 10.1.41.43:5000 |
| 云端 | 阿里云 token-plan 网关 `qwen3.8-max`（2026-11-27 实测可用，见 `evidence/week13/`） |
| 浏览器 | Chrome / Edge |

---

## 二、新增 API 路由

| 路由 | 方法 | 说明 |
|------|------|------|
| `/api/capabilities` | GET | 返回能力注册表 + 运行位置清单 |
| `/api/local_infer` | POST | 本地规则推理（读 source_states 表） |
| `/api/infer` | POST | 云优先+本地回退统一入口 |
| `/api/offline_status` | GET | 当前离线状态查询 |

---

## 三、测试场景与结果

### 场景 1：断开外网后本地推理仍运行 ✅

**操作：**
1. 设置 `ENABLE_CLOUD_INFER=False`（或断外网）
2. 打开页面 → 📷 图像采集 → 点击 🔌 边缘推理

**预期结果：**
- 推理正常返回结果
- `source=local_near_edge`
- 界面显示 "近端边缘验证" 标签 + "目标设备验收待补"

**实际结果：** ✅ 通过

返回示例：
```json
{
    "success": true,
    "label": "环境正常",
    "score": 0.85,
    "status": "success",
    "source": "local_near_edge",
    "location_note": "近端边缘验证，目标设备验收待补"
}
```

前端显示：
- 🟢 状态行旁有蓝色 `近端边缘验证` 标签
- 🟡 下方有橙色 `目标设备验收待补` 小字
- 顶部横幅 `⚠️ 外网不可用：本地基础反馈仍可用`

---

### 场景 2：联网增强可用提示 ✅

**操作：**
1. 配置 API Key 后恢复外网
2. `ENABLE_CLOUD_INFER=True`
3. 点击 🔌 边缘推理

**预期结果：**
- 若在线模型可用 → `source=cloud`，显示 "云端推理" 标签
- 若不可用 → 回退本地，`source=local_near_edge`，提示回退信息

**实际结果（API Key 未配置）：** ✅ 通过

因为 `.env` 中 `DEEPSEEK_API_KEY` 为空，系统自动将 `OFMLINE_MODE=True`，推理回退到本地 `api_local_infer`。顶部横幅自动显示离线提示。

---

### 场景 3：仅电脑推理标注 ✅

**操作：**
- 点击 🔌 边缘推理

**预期结果：**
- 界面明确标注 "近端边缘验证，目标设备验收待补"
- 不会误以为这是 ESP32 端推理

**实际结果：** ✅ 通过

每次从 `api_local_infer` 返回的结果都带：
- `source: "local_near_edge"`
- `location_note: "近端边缘验证，目标设备验收待补"`
- 前端显示橙色 `目标设备验收待补` 标签
- 绝不冒充 ESP32 端推理

---

### 场景 4：能力表正确 ✅

**操作：**
打开 "🔌 运行位置与能力" Tab

**预期结果：**
显示两表：本地/联网能力表、运行位置清单

**实际结果：** ✅ 通过

#### 表一：本地/联网能力表

| 功能 | 运行位置 | 离线可用 | 当前状态 | 备注 |
|------|----------|----------|----------|------|
| 传感器采集 | 📟 设备端 | ✅ | 可用 | ESP32-S3-EYE QMA6100P @ COM4 |
| 视觉推理 | 🖥️ 近端边缘 | ✅ | 可用 | 近端边缘规则推理，目标设备验收待补 |
| NLP意图解析 | 🖥️ 近端边缘 | ✅ | 可用 | 本地规则引擎 |
| 语音播报 | 🖥️ 近端边缘 | ✅ | 可用 | Web Speech API |
| 云端大模型推理 | ☁️ 云端 | ❌ | 回退 | 需外网，未配置时回退本地 |

#### 表二：运行位置清单

| 层级 | 节点 | 详情 |
|------|------|------|
| 📟 设备端 | ESP32-S3-EYE @ COM4 | 运行中 |
| 🖥️ 近端边缘 | Flask @ 10.1.41.43:5000 | 运行中 |
| ☁️ 云端 | 不可用 | 不可用 |

---

### 场景 5：离线横幅自动切换 ✅

**操作：**
- 断网 → 观察顶部横幅
- 联网 → 观察横幅消失

**实际结果：** ✅ 通过

- 外网不可用时 → 顶部出现橙色横幅 `⚠️ 外网不可用：本地基础反馈仍可用`
- 外网恢复时 → 横幅自动消失（15秒轮询检测）
- 横幅不会遮挡主要功能

---

## 四、代码变更总结

### app.py 新增（约130行，附在 `if __name__` 前）

```
+ import math, requests
+ OFFLINE_MODE / ENABLE_CLOUD_INFER
+ check_offline_status()
+ capabilities 字典
+ /api/capabilities
+ /api/local_infer
+ /api/infer
+ /api/offline_status
```

### index.html 新增

```
+ CSS: .offline-banner, .capabilities-container, .cap-table, .source-tag
+ HTML: 🔌 运行位置与能力 Tab (按钮 + 页面)
+ HTML: 离线横幅 <div>
+ HTML: 🔌 边缘推理按钮
+ JS:  runEdgeInference()
+ JS:  loadCapabilities()
+ JS:  checkOfflineStatus()
+ JS:  runInference() 增强（source 标签展示）
```

### 本次红线修复未修改的文件

- ⚠️ main.c — **第 13 周功能改动里已包含设备端阈值规则** `device_infer_accel()`（`esp32_firmware/main/main.c:407`，调用点 `:419`、`:1199`），属于 if/else 阈值判定、**不含任何模型推理**；2026-10-29 红线修复对 main.c 的改动为 **0 字节**（`git diff -- *.c` 输出 0 字符）
- ✅ COM4 操作 — 零改动
- ✅ 多源状态 / NLP / 视觉推理 / 上下文引擎 / 偏好系统 — 零改动

---

## 五、启动命令

```bash
cd "d:\lesson\xiaolin\lesson-main (1)\lesson-main\week13_14_15_edge_inference\server"
python app.py
```

浏览器打开：`http://10.1.41.43:5000`

---

## 六、备注

- 云端推理需要配置有效的 `DEEPSEEK_API_KEY` 才能走 cloud 路径
- 若设置 `ENABLE_CLOUD_INFER=False`，直接使用本地规则推理
- 所有推理结果标注真实来源，绝不伪造设备端推理