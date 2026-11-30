# 用例证据：第13周仪表盘真实渲染（ECharts canvas / 数值卡片 / 无 JS 错误）

- 用例 ID：`week13_dashboard`
- 结论：**PASS**（断言 13 条，失败 0 条）
- 运行开始：2026-11-30T01:19:37.784Z（耗时 0.6 s）
- 被测地址：http://127.0.0.1:5014/
- 服务进程：python -u -c "import app; app.app.run(...port=5014)" (PID 22328)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 数据来源：各周 SQLite 库内历史数据（accelerometer 最新行为 2026-11-02 的实机批次）；不是本次实测
- 服务启动开关：ENABLE_CLOUD_INFER=false（离线模式注入，见 week14 用例）

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 页面标题为设备仪表盘（非错误页） | PASS | title="group01_esp32s3eye \| QMA6100P EgoLink DevBench" |
| 2 | 页面主体有可见文本（不是空白壳） | PASS | innerText 长度=6425 |
| 3 | ECharts canvas 存在且有尺寸 | PASS | 1028x736 (css 1028x736) |
| 4 | canvas 有实际绘制内容（非透明像素占比 > 1%） | PASS | 非透明像素 41235/756608 = 5.45% |
| 5 | 绘制内容横跨画布（bbox 宽度 > 画布 50%，说明真的画了曲线而不是一角的小点） | PASS | {"minX":25,"maxX":1013,"minY":9,"maxY":718} / canvas 1028x736 |
| 6 | canvas 颜色数 > 3（画了曲线/网格，而不是纯色块） | PASS | 颜色数=2287 |
| 7 | ECharts 实例已挂载且 series 有数据点 | PASS | {"ok":true,"series":3,"dataLens":[86,86,86],"xs":86} |
| 8 | AX/AY/AZ 卡片显示数值文本 | PASS | AX=-0.75 / AY=0.37 / AZ=-1.05 |
| 9 | 累计记录数卡片显示数字 | PASS | total-records=85 |
| 10 | 无数据遮罩已隐藏（页面已进入有数据状态） | PASS | no-data-overlay display=none |
| 11 | 卡片数值与 /api/latest 返回一致（±0.006 四舍五入误差） | PASS | API ax=-0.75 ay=0.37 vs DOM -0.75 / 0.37 |
| 12 | 无 JS 控制台错误（含未捕获异常） | PASS | console.error / exceptionThrown 共 0 条 |
| 13 | 数据库中存在与页面同源的加速计行 | PASS | 最新行 id=85 server_time=2026-11-30 09:17:31 |

## 指标 / 时延

| 指标 | 值 | 备注 |
| :-- | :-- | :-- |
| JS 控制台错误数 | 0 条 |  |
| 资源加载 error 日志数（含 favicon 404，仅记录不判定） | 1 条 | [{"source":"network","text":"Failed to load resource: the server responded with a status of 404 (NOT FOUND)","url":"http://127.0.0.1:5014/favicon.ico","t":1796001578089}] |

## 截图

- `evidence/week13/01_dashboard_full.png`（92504 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +0 ms | 2026-11-30T01:19:37.784Z | 导航到仪表盘首页 | http://127.0.0.1:5014/ |
| +260 ms | 2026-11-30T01:19:38.044Z | 页面 load 事件 | 260 ms |
| +271 ms | 2026-11-30T01:19:38.055Z | ECharts canvas 出现 | 11 ms |
| +421 ms | 2026-11-30T01:19:38.205Z | 读取 canvas 像素统计 | {"width":1028,"height":736,"cssW":1028,"cssH":736,"pixels":756608,"nonTransparent":41235,"ratioPct":5.45,"colorCount":2287,"bbox":{"minX":25,"maxX":1013,"minY":9,"maxY":718}} |
| +425 ms | 2026-11-30T01:19:38.209Z | 读取数值卡片 | AX=-0.75 AY=0.37 AZ=-1.05 total=85 |
| +429 ms | 2026-11-30T01:19:38.213Z | /api/latest | status=200 body={"ax":-0.75,"ay":0.37,"az":-1.05,"device_id":"group01_esp32s3eye","device_time":"2026-11-30 09:17:19","server_time":"2026-11-30 09:17:31"} |

## 说明 / 数据来源标注

- 数值卡片与图表的数字来自本机共享 SQLite 库（最新行 server_time=2026-11-30 09:17:31 / device_time=2026-11-30 09:17:19，见 db_snapshot.json）。该库可能同时被主代理会话的真机联调写入，所以本证据只主张「页面能把库里的数渲染出来」，不主张这些行是本证据运行期间采集的。
- 页面是真实 Chrome 渲染：canvas 像素统计、series 数据点、DOM 文本都取自页面运行时，不是拼图。
