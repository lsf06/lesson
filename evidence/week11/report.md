# 用例证据：第11周 三层上下文：原始/派生/决策 + 证据来源 + 规则版本

- 用例 ID：`week11_context_layers`
- 结论：**PASS**（断言 25 条，失败 0 条）
- 运行开始：2026-12-16T01:27:38.284Z（耗时 1.5 s）
- 被测地址：http://127.0.0.1:5011/
- 服务进程：python -u -c "import app; app.app.run(...port=5011)" (PID 17404)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 数据来源：库内既有 source_states（gps 为「无有效解」演示态 + 回放坐标；camera 为历史批次）
- 是否改库：否（只读；未调用 /api/simulate_no_fix）
- 三层口径：原始观测=各源 latest_value + 自身观测时间；派生状态=由原始算出的 is_moving 等；交互决策=known_facts/uncertain_items/question
- gps 状态说明：库内为 failed（2026-10-29 改代码前的历史残留，非当前代码产物）；断言按红线判定 {failed,no_fix} 同等处理

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | /api/context 返回成功 | PASS | status=200 success=true |
| 2 | 返回三层结构：raw_observations / derived_states / interaction | PASS | raw=true derived=true interaction=true |
| 3 | 规则版本号存在（可追溯是哪版规则给的结论） | PASS | rule_version=v1.0 |
| 4 | 原始观测至少 4 个源（sensor/network/camera/gps） | PASS | 源=["camera","gps","network","sensor"] |
| 5 | gps 原始观测处于「无有效解」态（no_fix 或历史残留 failed，均非 success） | PASS | status=failed（当前库内值，见下方落库核对） |
| 6 | 每个源都带 observation_time（原始观测时间，不用接收时间冒充） | PASS | [["camera","2026-10-10T09:27:07.664168"],["gps","2026-10-10T09:14:26.015703"],["network","2026-11-30T12:46:05.689210"],["sensor","2026-10-10T09:27:00"]] |
| 7 | 每个源都带 age_seconds（数据年龄可计算） | PASS | [["camera",5788830.6],["gps",5789592.3],["network",1370492.6],["sensor",5788838.3]] |
| 8 | 派生状态含 is_moving（由加速度幅值判定） | PASS | is_moving=静止 |
| 9 | 派生状态含 accel_magnitude（判定依据可核对，不是黑箱结论） | PASS | accel_magnitude=1.383 |
| 10 | 派生状态区分 position_trustworthy（位置是否可信） | PASS | position_trustworthy=false |
| 11 | 已知事实非空且每条都带 source（证据来源） | PASS | [["上次观测到可能静止（96480分钟前）","规则推断"]] |
| 12 | 已知事实带 observed_at（更新时间） | PASS | ["09:27:00"] |
| 13 | 规则推断被标注为「规则推断」（模型/规则推断与观测明确区分） | PASS | ["规则推断"] |
| 14 | GPS 无有效解 → 列入「待确认」而不是直接断言当前位置 | PASS | [{"item":"当前运动状态","reason":"传感器上次更新在96480分钟前，已过期"},{"item":"当前位置","reason":"GPS 无有效解，非故障"},{"item":"画面内容","reason":"画面不可用"}] |
| 15 | GPS 无有效解的原因写明「非故障」（不写成设备故障） | PASS | reason=GPS 无有效解，非故障 |
| 16 | 没有把遮挡/画面不可用解释成「危险」 | PASS | ✅ 全文无「危险」推断 |
| 17 | 没有把回放坐标包装成「当前位置」（位置进了待确认） | PASS | 位置在待确认项中；回放坐标未被当作当前定位 |
| 18 | 存在待确认项时生成追问句（不是默默给个结论） | PASS | question=需要确认：当前运动状态，当前位置，画面内容。需要我重新采集吗？ |
| 19 | 页面渲染出三个块：原始观测 / 已知事实 / 待确认信息 | PASS | ["📊 原始观测","✅ 已知事实","❓ 待确认信息"] |
| 20 | 页面上「证据来源」标签可见（每条事实后面有来源小标签） | PASS | ["规则推断"] |
| 21 | 页面上「规则推断」来源用了不同于观测的样式（.inferred） | PASS | inferred 标签数=1 |
| 22 | 页面待确认块显示 GPS 无有效解且标注非故障 | PASS | ❓ 待确认信息 ⚠ 当前运动状态 传感器上次更新在96480分钟前，已过期 ⚠ 当前位置 GPS 无有效解，非故障 ⚠ 画面内容 画面不可用 💬 需要确认：当前运动状态，当前位置，画面内容。需要我重新采集吗？ |
| 23 | 页面显示追问句（需要确认…） | PASS | 需要确认：当前运动状态，当前位置，画面内容。需要我重新采集吗？ |
| 24 | 库内 gps 行与接口状态一致，且不是 success（无有效解未被伪装成有定位） | PASS | db=failed api=failed obs=2026-10-10T09:14:26.015703 |
| 25 | 全程无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week11/01_context_three_layers.png`（111261 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +15 ms | 2026-12-16T01:27:38.299Z | /api/context | status=200 keys=["derived_states","interaction","raw_observations","success"] |
| +15 ms | 2026-12-16T01:27:38.299Z | 派生状态 | {"accel_magnitude":1.383,"camera_usable":false,"is_moving":"静止","position_trustworthy":false} |
| +15 ms | 2026-12-16T01:27:38.299Z | 已知事实 | [{"fact":"上次观测到可能静止（96480分钟前）","observed_at":"09:27:00","source":"规则推断"}] |
| +15 ms | 2026-12-16T01:27:38.299Z | 待确认项 | [{"item":"当前运动状态","reason":"传感器上次更新在96480分钟前，已过期"},{"item":"当前位置","reason":"GPS 无有效解，非故障"},{"item":"画面内容","reason":"画面不可用"}] |
| +1343 ms | 2026-12-16T01:27:39.627Z | 页面三个块 | ["📊 原始观测","✅ 已知事实","❓ 待确认信息"] |
| +1539 ms | 2026-12-16T01:27:39.823Z | gps 落库明细 | {"status":"failed","obs":"2026-10-10T09:14:26.015703","value":"无有效解，非故障"} |

## 说明 / 数据来源标注

- 本用例只读，未调用 /api/simulate_no_fix；gps 的「无有效解」态与回放坐标是库内既有演示数据。
- 库内 gps.status=failed。若为 failed，是 2026-10-29 改代码前的历史残留（旧版 /api/simulate_no_fix 写 failed，新版写 no_fix，但未迁移旧行），不是当前代码缺陷；已在服务端副本实测当前代码写 no_fix。
- 「位置」列入待确认、原因写「非故障」，是本周两条红线（陈旧坐标不冒充当前位置、无解不当故障）的证据。
- 原始观测的 observation_time 来自各源自身的 last_observation_time，不是服务端 now——这是与第10周同一套时间口径。
- 规则版本 rule_version 由服务端返回并落库，便于回答「这个结论是哪版规则给的」。
