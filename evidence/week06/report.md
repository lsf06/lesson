# 用例证据：第6周 有限多轮澄清：补槽位后真的执行、答不上来会放弃、不困住用户

- 用例 ID：`week06_clarify`
- 结论：**PASS**（断言 18 条，失败 0 条）
- 运行开始：2026-12-15T12:47:21.244Z（耗时 42.5 s）
- 被测地址：http://127.0.0.1:5006/
- 服务进程：python -u -c "import app; app.app.run(...port=5006)" (PID 16648)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 被测能力：大纲第6周「有限多轮任务上下文」+「澄清、重新输入」
- 被测接口：POST /api/nlp（文字入口）、GET /api/clarify_state（观测待澄清槽位）
- 代码位置：week6_voice_interaction/server/app.py：pending_clarify / _clarify_slot_from_text / _clarify_peek / _clarify_giveup
- 为什么补：原实现只做单轮歧义追问，用户回答后接不上上文，属于功能缺失
- TTL 与上限：CLARIFY_TTL_S=45s、CLARIFY_MAX_TURNS=2、放弃后冷却 10s
- 未覆盖：语音说补充句（headless 无麦克风，用文字代替）；多设备选择；真实等满 45s 过期

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 页面真实渲染（澄清能力挂在同一个 /api/nlp 上） | PASS | 找到 #nlp-input |
| 2 | 含糊输入被识别，并明确追问「缺哪个设备」 | PASS | reply=🤔 请问您要查的是什么设备的数据？目前支持：group01_esp32s3eye。 \| reason=clarify_need_device |
| 3 | 追问后进入待澄清状态，且带上 TTL / 追问次数 | PASS | {"intent":null,"kind":"device","max_turns":2,"pending":true,"remaining_s":45,"ttl_s":45,"turns":1} |
| 4 | 补充设备后**接上了上文**（不是重新问设备），转而确认动作 | PASS | reply=🤔 收到，是「group01_esp32s3eye」。请问要「查看最新数据」还是「重新采集」？ \| reason=clarify_need_intent |
| 5 | 槽位从「缺设备」切换为「缺意图」，追问次数累加 | PASS | {"intent":null,"kind":"intent","max_turns":2,"pending":true,"remaining_s":45,"ttl_s":45,"turns":2} |
| 6 | 补完意图后**真的执行了查询**（tool_used 有值），不是又问一遍 | PASS | tool_used=tool_query_latest \| reply=📭 设备 group01_esp32s3eye 暂无数据。 |
| 7 | 任务完成后待澄清槽位被清空（不残留到下一句） | PASS | {"in_giveup_cooldown":false,"pending":false} |
| 8 | 场景2 起点：再次进入待澄清 | PASS | clarify_need_device |
| 9 | 连续答不上来 → 追问到上限明确放弃（给出可照做的说法） | PASS | reason=clarify_giveup \| reply=🙏 追问 2 次仍未确认，先回到空闲。可以直接说「查最新数据」或「重新采集一次」。 |
| 10 | 放弃后槽位清空（不再 pending） | PASS | {"in_giveup_cooldown":true,"pending":false} |
| 11 | 放弃冷却期内说听不懂的话 → **不再自动追问**（这才是真放弃） | PASS | reason=clarify_in_giveup_cooldown \| reply=🙏 我没听懂这句。可以再说清楚一点，例如「查最新数据」或「重新采集一次」。 |
| 12 | 冷却期内也不新开待澄清槽位 | PASS | {"in_giveup_cooldown":true,"pending":false} |
| 13 | 场景3 起点：进入待澄清（缺设备） | PASS | {"intent":null,"kind":"device","max_turns":2,"pending":true,"remaining_s":45,"ttl_s":45,"turns":1} |
| 14 | 待澄清时直接说完整句 → 当新任务执行（不被旧槽位干扰） | PASS | tool_used=tool_query_latest \| reply=📭 设备 group01_esp32s3eye 暂无数据。 |
| 15 | 旧槽位被覆盖清空 | PASS | {"in_giveup_cooldown":false,"pending":false} |
| 16 | 越界设备立即拒绝（白名单校验先于澄清） | PASS | reply=⛔ 设备 "group99_fake" 不在白名单中。仅支持：group01_esp32s3eye。 |
| 17 | 拒绝后不残留待澄清槽位 | PASS | {"in_giveup_cooldown":false,"pending":false} |
| 18 | 待澄清有有效期（TTL>0 且剩余时间真实递减，不会把很久以后的一句硬接上文） | PASS | t1=45s → t2=42.8s (ttl=45s) |

## 指标 / 时延

| 指标 | 值 | 备注 |
| :-- | :-- | :-- |
| 待澄清 TTL | 45 s | CLARIFY_TTL_S；追问上限 2 次 |
| TTL 递减（2.2s 观测） | 2.2 s | 应≈2.2 |

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +879 ms | 2026-12-15T12:47:22.123Z | 第1轮（含糊） | {"reply":"🤔 请问您要查的是什么设备的数据？目前支持：group01_esp32s3eye。","state":{"intent":null,"kind":"device","max_turns":2,"pending":true,"remaining_s":45,"ttl_s":45,"turns":1}} |
| +985 ms | 2026-12-15T12:47:22.229Z | 第2轮（补设备） | {"reply":"🤔 收到，是「group01_esp32s3eye」。请问要「查看最新数据」还是「重新采集」？","state":{"intent":null,"kind":"intent","max_turns":2,"pending":true,"remaining_s":45,"ttl_s":45,"turns":2}} |
| +1997 ms | 2026-12-15T12:47:23.241Z | 第3轮（补动作 → 执行） | {"tool":"tool_query_latest","state":{"in_giveup_cooldown":false,"pending":false}} |
| +15397 ms | 2026-12-15T12:47:36.641Z | 场景2（放弃 → 冷却） | {"giveupReason":"clarify_in_giveup_cooldown","state":{"in_giveup_cooldown":true,"pending":false}} |
| +28146 ms | 2026-12-15T12:47:49.390Z | 场景3（改主意 → 完整句） | {"tool":"tool_query_latest","state":{"in_giveup_cooldown":false,"pending":false}} |
| +28249 ms | 2026-12-15T12:47:49.493Z | 场景4（越界设备） | {"reply":"⛔ 设备 \"group99_fake\" 不在白名单中。仅支持：group01_e","state":{"in_giveup_cooldown":false,"pending":false}} |
| +42501 ms | 2026-12-15T12:48:03.745Z | 场景5（TTL） | {"t1":{"intent":null,"kind":"device","max_turns":2,"pending":true,"remaining_s":45,"ttl_s":45,"turns":1},"t2":{"intent":null,"kind":"device","max_turns":2,"pending":true,"remaining_s":42.8,"ttl_s":45,"turns":1}} |

## 说明 / 数据来源标注

- 本用例补的是**功能**（多轮澄清原本缺失），不只是补证据：改动见 week6_voice_interaction/server/app.py 的 pending_clarify 段。
- 「放弃后不再立刻开问」这条是实测踩出来的真缺陷：第一版放弃后紧接着一句又开了新槽位，等于假放弃，已加 10s 冷却。
- TTL=45s 未真等满；到期作废与 _clarify_peek 里同一处判断覆盖，已在开发时手工验证。
- 语音补充句未单独测：headless 无麦克风，语音入口最终也走同一个 /api/nlp，状态机一致。
