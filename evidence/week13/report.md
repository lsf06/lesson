# 用例证据：第13周能力表「目标端视觉推理（ESP-DL）」双状态（未尝试 / 可用）真实渲染

- 用例 ID：`week13_dev_infer_capability`
- 结论：**PASS**（断言 14 条，失败 0 条）
- 运行开始：2026-12-11T02:54:17.442Z（耗时 0.7 s）
- 被测地址：http://127.0.0.1:5014/
- 服务进程：python -u -c "import app; app.app.run(...port=5014)" (PID 22312)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 被测能力：/api/capabilities 的「目标端视觉推理（ESP-DL）」条目 + 页面能力表渲染
- 判定逻辑：app.py 读 source_states.device_vision；有 success 记录→available，无→not_attempted
- 注意：本用例验证「状态判定与渲染链路」两个分支，不重新跑板端推理（真机记录见 device_infer_20261130.txt）
- 状态还原：阶段 2 注入的记录在 finally 中删除/还原，不影响仓库库文件

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 阶段1 /api/capabilities 返回 200 | PASS | status=200 |
| 2 | 阶段1 存在「目标端视觉推理（ESP-DL）」条目 | PASS | name=目标端视觉推理（ESP-DL） |
| 3 | 阶段1 无记录时 status=not_attempted（不能报 available） | PASS | status=not_attempted |
| 4 | 阶段1 备注不含 "None"（不能把空值渲染成 None） | PASS | note=ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；尚未收到过板端视觉推理结果（device_vision 无有效记录）；标签集 cat/dog，非本课程场景标签 |
| 5 | 阶段1 页面渲染出该行 | PASS | 目标端视觉推理（ESP-DL）	📟 设备端	✅	未尝试	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；尚未收到过板端视觉推理结果（device_vision 无有效记录）；标签集 cat/dog，非本课程场景标签 |
| 6 | 阶段1 页面状态显示「未尝试」（不能显示「回退」） | PASS | 目标端视觉推理（ESP-DL）	📟 设备端	✅	未尝试	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；尚未收到过板端视觉推理结果（device_vision 无有效记录）；标签集 cat/dog，非本课程场景标签 |
| 7 | 阶段2 有记录时 status=available | PASS | status=available |
| 8 | 阶段2 该条目 location=device（设备端，不是近端边缘） | PASS | location=device |
| 9 | 阶段2 备注里"最近一次"是 cat 而非 moving | PASS | note=ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；最近一次：{"label":"cat","score":0.7341,"infer_ms":3310,"model":"catdog_mobilenet_v2","framework":"ESP-DL (esp32-s3, on-device)","（2026-11-30T13 |
| 10 | 阶段2 备注明示标签集 cat/dog 限制 | PASS | ok |
| 11 | 阶段2 页面状态显示「可用」 | PASS | 目标端视觉推理（ESP-DL）	📟 设备端	✅	可用	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；最近一次：{"label":"cat","score":0.7341,"infer_ms":3310,"model":"catdog_mobi |
| 12 | 阶段2 页面标注运行位置为设备端 | PASS | 目标端视觉推理（ESP-DL）	📟 设备端	✅	可用	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；最近一次：{"label":"cat","score":0.7341,"infer_ms":3310,"model":"catdog_mobi |
| 13 | 阶段2 页面备注写明 cat/dog 标签限制 | PASS | 目标端视觉推理（ESP-DL）	📟 设备端	✅	可用	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；最近一次：{"label":"cat","score":0.7341,"infer_ms":3310,"model":"catdog_mobilenet_v2","framework":"ESP-DL (esp32-s3, on-device)","（2026-11-30T13:06:48）；标签集  |
| 14 | 无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week13/w13_dev_infer_capability.png`（113287 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +127 ms | 2026-12-11T02:54:17.569Z | 备份 source_states 原值 | {"id":268,"source_name":"device_vision","last_observation_time":"2026-12-11T10:46:50","last_receive_time":"2026-12-11T10:46:50.287905","status":"success","latest_value":"{\"label\": \"cat\", \"score\": 0.8888, \"infer_ms\": 3307, \"model\": \"catdog_mobilenet_v2\", \"framework\": \"ESP-DL (esp32-s3, on-device)\", \"label_scope\": \"cat/dog —— 非本课程场景标签，仅作\\\"目标端真实推理已接入\\\"的证据\", \"image\": \"capture_20261211_104650.jpg\"}","source_location":"ESP32-S3-EYE @ COM4 (ESP-DL)","previous_value":null,"previous_observation_time":null,"transmission_status":"live"} |
| +127 ms | 2026-12-11T02:54:17.569Z | 阶段 1 | 清空 device_vision，模拟「从未跑过板端视觉推理」 |
| +270 ms | 2026-12-11T02:54:17.712Z | 阶段1 页面该行 | 目标端视觉推理（ESP-DL）	📟 设备端	✅	未尝试	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；尚未收到过板端视觉推理结果（device_vision 无有效记录）；标签集 cat/dog，非本课程场景标签 |
| +270 ms | 2026-12-11T02:54:17.712Z | 阶段 2 | 注入一条 label=cat 的 ESP-DL 记录 |
| +515 ms | 2026-12-11T02:54:17.957Z | 阶段2 页面该行 | 目标端视觉推理（ESP-DL）	📟 设备端	✅	可用	ESP32-S3 上跑 ESP-DL 量化模型 catdog_mobilenet_v2（2.37MB，嵌入 flash）；最近一次：{"label":"cat","score":0.7341,"infer_ms":3310,"model":"catdog_mobilenet_v2","framework":"ESP-DL (esp32-s3, on-device)","（2026-11-30T13:06:48）；标签集 cat/dog，非本课程场景标签，仅作「目标端真实推理已接入」证据 |
| +682 ms | 2026-12-11T02:54:18.124Z | 还原 device_vision | 已按测试前快照还原 |

## 说明 / 数据来源标注

- 阶段 2 注入的 label=cat 记录只用于验证「有记录→可用」这条渲染分支，不是新的真机数据。板端 8 次真实推理的服务端记录见 evidence/week13/device_infer_20261130.txt。
- 阶段 1 的「未尝试」验证是 2026-11-30 修复后的行为：修复前前端把 not_attempted 一律显示成「回退」，会把"从没跑过"看成"跑过但降级了"。
