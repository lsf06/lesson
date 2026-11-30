# 视觉负样本采集协议（需人工 10 分钟）

> 目的：把 `frame_usability_stats_20261130.md` 的样本量从 58 帧补到每类 ≥10 帧，并补上真实运动模糊 / 局部遮挡。
> 设备：ESP32-S3-EYE（COM4，IP 见串口 `Got IP`），服务端 `week13_14_15_edge_inference/server/app.py` 跑在 `10.1.41.43:5000`。

## 步骤

1. 启动服务端（同一局域网、同一网段）：
   ```powershell
   cd week13_14_15_edge_inference\server
   python app.py
   ```
2. 浏览器打开 `http://10.1.41.43:5000/` → "图像采集" 页 → 点"采集一次最新数据"。
3. 按下面 4 组各拍 10 张（每张间隔 2 s，页面会自动落盘并写 `captured_images`）：

| 组 | 操作 | 期望标签 |
|---|---|---|
| A 全黑/遮挡 | 手掌完全盖住镜头 | 画面不可用 |
| B 局部遮挡 | 手指遮住约 1/3 画面 | 画面不可用 / 低分 |
| C 运动模糊 | 手持板子快速横向晃动的同时按采集 | 画面不可用（模糊） |
| D 过曝/逆光 | 镜头正对窗户或台灯 | 画面不可用 / 低分 |
| E 正常对照 | 正常拍摄桌面/走廊 | 环境正常 |

4. 采集完跑统计（会把新帧并入 CSV）：
   ```powershell
   python tools\frame_usability\collect_negative_samples.py --out evidence\week08\frame_usability_stats_$(Get-Date -Format yyyyMMdd).csv
   ```
   （脚本在 `tools/frame_usability/`，首次运行见该目录 README；若尚未生成，用 `evidence/week08` 里同款指标定义手算亦可。）

## 必须留的四件套（每次验收）

1. 页面截图（显示采集时间 + 标签 + 分数）
2. `captured_images` 新增行（id、filename、created_at）
3. 图片文件本身（sha256）
4. 服务端日志（`VLM infer | model=... label=... score=...`）
