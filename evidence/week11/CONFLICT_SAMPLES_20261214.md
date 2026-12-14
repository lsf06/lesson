# 第10/11周 冲突样例（3 组）——构造输入 + 真实引擎输出

> 生成：2026-12-14 16:52 ｜ 脚本：`week11_context_engine/tools/conflict_samples.py`（可复跑）
> 原始输出：`conflict_samples_20261214.json`（修复后）｜`conflict_samples_20261214_before_fix.json`（修复前）
> 引擎：`week11_context_engine/server/app.py` · `GET /api/context` · `rule_version=v1.0` · `STALE_THRESHOLD_SECONDS=60`

## 0. 这 3 组是什么、不是什么

- **输入是构造的**：把 3 组场景写进一个**临时** sqlite 的 `source_states` 表（脚本把 `DB_PATH` 指向临时文件，**从不写仓库里的 `server/sensor_data.db`**）。
- **输出是引擎真实返回**：直接调 `test_client().get('/api/context')`，原文存进 JSON，未做任何润色。
- **不是真人数据、不是真机现场**：所以这 3 组只证明"规则引擎在这三种冲突下怎么说话"，**不能**当成第11周的实机证据；实机证据仍是 `assertions.json`（25 条）+ `01_context_three_layers.png`。

为什么要补这 3 组：大纲第11周要求"遮挡不解释为危险，陈旧坐标不包装成当前位置"，此前仓库里只有 **1 组**冲突样例（`w11_context.json` 里 GPS 无解 + 画面不可用），
不足以显示"同类冲突换一种输入，规则还站得住"。

---

## 1. 三组结论一览（修复后：13 项检查全过）

| 组 | 场景 | 输入要点 | 引擎输出要点 | 结论 |
|---|---|---|---|---|
| C1 | 遮挡 → 本次采集失败 | `camera.status=failed`（全黑判定为遮挡），并带上一张成功图 `capture_20261010_092707.jpg`；`gps=no_fix` | 已知事实只有「当前可能静止」「网络连接正常」；待确认 =「当前位置（GPS 无有效解，非故障）」「画面内容（画面不可用）」；`camera_usable=false` | ✅ 不解释为危险；旧图没被当成本次画面 |
| C2 | 坐标陈旧 31 分钟 | `gps.status=success` + `lat/lng`，`last_observation_time` = 31 分钟前 | 事实写成「上次报告位置是 lat=31.2304 lng=121.4737（31分钟前）」；待确认「位置源上次报告在31分钟前，已过期」；`position_trustworthy=false` | ✅ 陈旧坐标没被包装成「当前位置」 |
| C3 | 反向：位置新鲜、传感器 2 小时未更新、网络已断 | `gps` 5 秒前；`sensor` 2 小时前；`network.status=failed`；`camera=not_attempted` | 位置作为已知事实给出；**不给**「网络连接正常」；传感器写成「上次观测到可能静止（120分钟前）」+ 待确认「当前运动状态：传感器上次更新在120分钟前，已过期」；画面「摄像头未启动」 | ✅（**修复后**才成立，见 §3） |

关键词检查：三组输出里均**未出现**「危险 / 紧急 / 火灾 / 有人闯入 / 报警 / 入侵」等解读（脚本对拼好的全文做一次扫描，命中即记 GAP）。

---

## 2. 原文摘录（从 JSON 里直接复制，未改字）

**C1 遮挡**
```
known_facts:  ['当前可能静止', '网络连接正常']
uncertain:    当前位置：GPS 无有效解，非故障 ｜ 画面内容：画面不可用
question:     需要确认：当前位置，画面内容。需要我重新采集吗？
derived:      camera_usable=false  position_trustworthy=false
```

**C2 陈旧坐标**
```
known_facts:  ['当前可能静止', '网络连接正常',
               '上次报告位置是 lat=31.2304 lng=121.4737（31分钟前）',
               '摄像头可用，最后采集 capture_20261214_162700.jpg']
uncertain:    当前位置：位置源上次报告在31分钟前，已过期
question:     需要确认：当前位置。需要我重新采集吗？
derived:      position_trustworthy=false  camera_usable=true
```
（这一组里传感器与摄像头都是新鲜的，所以「当前可能静止」「摄像头可用」是**对的**——和 C3 的 2 小时陈旧形成对照。）

**C3 位置新鲜 / 传感器陈旧**（修复后）
```
known_facts:  ['上次观测到可能静止（120分钟前）', '当前位置 lat=31.2304 lng=121.4737']
uncertain:    当前运动状态：传感器上次更新在120分钟前，已过期 ｜ 画面内容：摄像头未启动
question:     需要确认：当前运动状态，画面内容。需要我重新采集吗？
derived:      position_trustworthy=true  camera_usable=false
```

---

## 3. C3 暴露的缺陷与修复（前后对照）

| | 修复前（16:52:06 那次跑） | 修复后（16:52:35） |
|---|---|---|
| 已知事实 | `['当前可能静止']` —— 2 小时前的加速度被写成"**当前**" | `['上次观测到可能静止（120分钟前）']` |
| 待确认 | 无「当前运动状态」 | 有：「传感器上次更新在120分钟前，已过期」 |
| 检查结果 | GAP（脚本明确标 `【缺口】传感器 2 小时未更新仍写成"当前静止"`） | 13/13 PASS |

**原因**：`api_context()` 里对传感器只判了 `age_seconds is not None`，没有和位置一样比 `STALE_THRESHOLD_SECONDS`。同一个"陈旧值不能当现值"的原则，只落实在位置上，没落在传感器上。

**修复**（`app.py` 的「加速度已知事实」段，2026-12-14）：
```python
if sensor_age is not None and sensor_age < STALE_THRESHOLD_SECONDS:
    known_facts.append({'fact': '当前可能静止' / '当前可能在移动', ...})
elif sensor_age is not None:
    known_facts.append({'fact': f'上次观测到{...}（{m}分钟前）', ...})
    uncertain_items.append({'item': '当前运动状态', 'reason': f'传感器上次更新在{m}分钟前，已过期'})
```

**修复后回归**：`node tools/ui_evidence/run.mjs week11_context_layers` → **25/25 断言 PASS**（16:52:59），页面截图与 `assertions.json` 已同步刷新，所以现在代码、图、断言三者一致。

---

## 4. 复跑

```bash
python week11_context_engine/tools/conflict_samples.py     # 3 组，输出到 evidence/week11/conflict_samples_*.json
node tools/ui_evidence/run.mjs week11_context_layers        # 25 条页面断言（用仓库真实库，只读）
```

## 5. 仍然缺的

- 第10周「有旧位置但本次 no_fix」的样例仍是**截图级**（`evidence/week10/01_sources_stale_and_no_fix.png`），没做成这种可复跑的 JSON 样例；
- 遮挡判定本身（全黑/被挡）目前靠**人看或视觉模型**，`camera_usable` 只看 `status + age`：本次 C1 是"采集失败"所以判对了，如果采集**成功但画面全黑**，引擎仍会报"摄像头可用"——这是已知口子，未改。
