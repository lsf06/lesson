# 第17周：可迁移模块（双时间戳投递状态）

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
- 已迁移 `src/delivery.py`（离线补发队列 + last_success + recovered 判定）
- `src/voice.py` 推送路径改造；`src/guardian_main.py` 启动打印送达状态
- 守护星仓库本地提交：`e2ba184`
