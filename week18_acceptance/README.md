# 第18周：现场验收运行器

> **本目录是第18周的可执行脚本部分。** 同周另有 `week18_final_acceptance/`，是归档与复盘报告（运行环境、能力清单、未做项、证据索引）。
> 两者合起来才是第18周完整交付，内容不重复：这里的 `acceptance_runner.py` 可直接跑，那份写的是验收结论。

## 用法
```powershell
# 前提：第13–15周合并服务已在 5000 端口运行，板子在线
python week18_acceptance/acceptance_runner.py
```

## 三个用例（真实 HTTP）
| 用例 | 期望 |
|---|---|
| A 正常任务 | Web 创建采集 → 真机执行 → COMPLETED 且带原始时间（新观测） |
| B 失败任务 | 设备不可达 → TIMEOUT、旧值不被标成本次完成、不新增观测 |
| C 异常恢复 | 重复上传幂等 + 过期命令 EXPIRED + 之后仍能正常完成 |

## 结果
- `report.json`：`all_pass: true` 时表示 3/3 通过（含 git HEAD、时间、每例明细）；
- 2026-11-30 实测：**3/3 PASS**（A 真机 COMPLETED、B TIMEOUT 5.9s、C duplicate+EXPIRED+恢复完成）。
