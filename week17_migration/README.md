# 第17周：可迁移模块（双时间戳投递状态）

> **本目录是第17周的可执行代码部分。** 同周另有 `week17_migration_and_fix/`，是「改进落地 + 心率场景迁移方案 + 仿真验证」的说明文档部分。
> 两者合起来才是第17周完整交付，内容不重复：这里的 `module/` + `tests/` + `regression.py` 可直接跑，那份文档写的是迁移设计与证据等级。

从课程系统 `week13_14_15_edge_inference/server/app.py` 抽出的可复用模块，用于个人项目迁移。

## 内容
- `module/delivery_status.py`：`classify_delivery()`（live / recovered / unknown，延迟 >30s 判补传）、`dual_state()`（本地已保存/远端待接收）、`describe_state()`（新增可读描述）
- `tests/test_delivery_status.py`：8 条单测
- `regression.py`：旧规则 vs 新模块对照（变化用例 2/5）+ 单测

## 运行
```powershell
python week17_migration/regression.py
```

## 迁移落点（个人项目：守护星 Guardian-Star）

> ⚠️ 下面三个文件在**另一个仓库**（Guardian-Star），**不在本仓库内**，
> 因此在本仓库里搜不到它们；引用仅为说明"迁移到哪个位置"。
> 本仓库可复跑的是本目录的 `module/delivery_status.py` 与 `tests/`。

| 落点（守护星仓库） | 改动内容 |
| :--- | :--- |
| `src/delivery.py` | 离线补发队列 + `last_success` + recovered 判定（由本目录模块移植） |
| `src/voice.py` | 推送路径改造 |
| `src/guardian_main.py` | 启动时打印送达状态 |

- 守护星仓库本地提交：`e2ba184`（该提交不在本仓库，无法在此 clone 复核）
