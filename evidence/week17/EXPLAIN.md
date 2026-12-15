# week17_migration / module / delivery_status.py —— 5 分钟讲解稿

> 讲解对象：`week17_migration/module/delivery_status.py`（62 行）
> 配套证据：`CHANGE.diff`（Guardian-Star 独立改动）、`regression_before.txt` / `regression_after.txt`、`compare_threshold_before.txt` / `compare_threshold_after.txt`、运行截图 4 张（见第 9 节）
> 写作原则：只写代码里能指到行号的事实；没做到的明确写成"没做到"。

---

## 0. 一句话定位（15 秒）

这个模块只回答一个问题：**一条已经落到数据库里的传感记录，当初是"当场报上来的"，还是"断网憋了一阵、后来补传的"？**

答案只有三种，字段叫 `delivery_status`：`live` / `recovered` / `unknown`。页面靠它决定显示"✅ 已接收（实时）"还是"📦 已接收（补传） 原始时间：…"。

---

## 1. 输入：上行 payload（60 秒）

设备每采一次，就往 `POST /upload` 发一个 JSON。固件侧组包在 `week13_14_15_edge_inference/esp32_firmware/main/main.c:447-465`（`http_upload()`），**两个时间戳是分开的两个字段，不是靠字符串解析出来的**：

```c
/* main.c:100-115  缓存结构与深度 */
/* ====== Week14: Offline cache + retransmission ring buffer ======
 * 队列深度必须显著大于服务端判定 recovered 的阈值（app.py: delay > 30s），
 * 否则环形缓冲会先覆盖掉最老的记录：离线 1 条/秒时，20 条只能保住 ~20s，
 * 补传时所有记录 delay 都 < 30s，会被一律判成 'live'，"旧数据冒充实时"。
 * 90 条 ≈ 90~100s 的离线窗口（约 8KB RAM）...
 */
#define CACHE_QUEUE_SIZE    90
typedef struct {
    float ax, ay, az;
    char  time_str[32];
    char  request_id[64];
    const char *dev_label;          /* "static" / "moving" */
    long  original_ts;              /* epoch seconds, collected at */
    long  retransmit_ts;            /* 0 = live, >0 = retransmitted at */
} cached_record_t;
```

**这段注释本身就是一个必须讲的点**：缓存深度 90 条不是随便定的，它必须**显著大于**判定阈值。原因是环形缓冲满了会覆盖最老的记录，如果只留 20 条（≈20 秒窗口），补传时每条的延迟都小于阈值，会被全部判成 `live`——旧数据冒充实时，比报错更危险。90 条 ≈ 90–100 秒离线窗口，留出了 3 倍余量。

这也解释了为什么**阈值只能往小改、不能往大改**：30→20 时缓冲余量从 3 倍变成 4.5 倍，安全；反过来 30→60 就必须同步加深缓冲，否则上面那段注释描述的失效模式会真实发生。

```c
/* main.c:456-458  实际发出的 JSON 片段 */
"{\"device_id\":\"%s\",\"ax\":%.2f,\"ay\":%.2f,\"az\":%.2f,\"device_time\":\"%s\",\"request_id\":\"%s\","
"\"device_inference\":{\"label\":\"%s\",...},\"original_ts\":%ld,\"retransmit_ts\":%ld}"
```

三个字段的语义必须分清，这是整件事的地基：

| 字段 | 谁写 | 什么时候写 | 含义 |
|---|---|---|---|
| `original_ts` | 设备 | **采样那一刻**，写进缓存行 | 这条数据"真实发生"的时间。断网期间也不变 |
| `retransmit_ts` | 设备 | **发送那一刻** | `0` = 从来没进过缓存、直接就发出去了；`>0` = 这是从缓存里取出来补发的 |
| `device_time` | 设备 | 采样时格式化成 `%Y-%m-%d %H:%M:%S` | 给人看的字符串，用来拼文案 |

关键点：**`original_ts` 是这条数据的身份**。设备补传时 `request_id` 可能为空、可能已换，只有 `original_ts` 不变。主服务判重也用它（`week13_14_15_edge_inference/server/app.py:563-575`，判据 `(device_id, original_ts, data_origin)`）。

服务端取字段：`app.py:473-474`
```python
original_ts   = data.get('original_ts', 0)
retransmit_ts = data.get('retransmit_ts', 0)
```

---

## 2. 状态：`classify_delivery()` 怎么判（90 秒）

`delivery_status.py:12-28`，全部逻辑就这 10 行：

```python
RECOVERED_DELAY_S = 30  # delivery_status.py:9

def classify_delivery(original_ts, retransmit_ts, recovered_delay_s=RECOVERED_DELAY_S):
    try:
        rt = float(retransmit_ts or 0)
        ot = float(original_ts or 0)
    except (TypeError, ValueError):
        return 'unknown'          # ① 传进来不是数字 → 不敢猜
    if rt <= 0:
        return 'live'             # ② 根本没补传 → 必然是实时
    if ot <= 0:
        return 'recovered'        # ③ 补传了但没有原始时间 → 无法证明实时
    return 'recovered' if (rt - ot) > recovered_delay_s else 'live'   # ④ 看延迟
```

四个分支，逐个说：

**① 非数字 → `unknown`**
`float()` 抛 `TypeError` / `ValueError` 就返回 `unknown`。`unknown` 不是"出错"，是"这条记录的时间信息不可信，别拿它当实时数据用"。它出现在：老固件没这个字段、字段是 `None` 或空串、被手工改坏的数据行。

**② `retransmit_ts <= 0` → `live`**
设备只有在"直接发送、没进缓存"时才写 0。所以 0 是**结构性证据**，不是"延迟 0 秒"这种巧合。先判这一条，是为了让最常见的正常路径（实时上报）走最短分支。

**③ `retransmit_ts > 0` 但 `original_ts <= 0` → `recovered`**
这条要专门讲，因为它是**故意从严**：设备明明说了"我是补传的"，却给不出原始时间。这种情况无法证明数据是实时的，于是判 `recovered`（宁可标成补传，也不能冒充实时）。这是唯一一处"证据不足时倒向保守"的分支。

**④ 两个时间戳都有 → 比阈值**
`(rt - ot) > 30` 判 `recovered`，否则 `live`。

注意边界是**严格大于**，不是大于等于：
- 延迟正好 30s → `30 > 30` 为假 → **`live`**
- 延迟 31s → **`recovered`**

这一点在第 3 节的改动里变成最关键的一行。

**为什么"短延迟"也算 live？**
设备刚断网就恢复，缓存里躺了 3 秒的数据补发出去，业务上它就是"基本实时"。30 秒是**容忍窗口**——超过它，用户在页面上看到的就不是"现在"了，必须显式标注。

---

## 3. 输出：双时间戳文案（90 秒）

判定结果落到两个地方，**都保留原始时间**，这是"双时间戳"的核心。

### 3.1 落库
`app.py:588-590` 把 `original_ts / retransmit_ts / delivery_status` 一起写进 `accelerometer` 表。表结构在 `app.py:157` 补列。所以事后可以反查："这条为什么标成补传"。

库里现在有真实数据（`sensor_data.db`）：`live` 453 条、`recovered` 1353 条。真实样本：

```
id=1819  device_time=2026-12-14 20:06:37  original_ts=1797249997  retransmit_ts=1797250124  recovered
```
`1797250124 - 1797249997 = 127` 秒 > 30 → `recovered`。对得上。

### 3.2 页面文案

`index.html:2599-2604`：
```javascript
// Delay badge (Week14: 基于 transmission_status)
if (src.transmission_status === 'recovered') {
    delayHtml = '<div class="source-card-delay">📦 已接收（补传）'
        + ' 原始时间：' + (src.observation_time || '--') + '</div>';
} else if (src.transmission_status === 'live' && src.status === 'success') {
    delayHtml = '<div style="color:var(--green);...">✅ 已接收（实时）</div>';
}
```

三条设计规则：

1. **`recovered` 一定带原始时间**。不能只说"补传"，那用户会以为数据是刚采的。必须告诉他"这是 20:06:37 那条，现在才送到"。
2. **`live` 不给时间**。实时数据不需要解释，多一行字只是噪音。
3. **"最后更新"用的是 `observation_time`，不是 `receive_time`**（`index.html:2589` 注释原文：`Age display (uses observation_time, NOT receive_time)`）。这样"数据多旧"永远按真实采样时刻算，不会被补传时间戳美化。

还有一处更细的：`index.html:1951` 在表格行上挂了 `<span class="origin-badge rec">📦 补传</span>` 徽标；`delivery_status.py:54-62` 的 `describe_state()` 把一行记录翻译成一句话：

```python
if st == 'recovered': return '%s 的观测为补传（原始时间保留）' % when
if st == 'live':      return '%s 的观测为实时上报' % when
return '%s 的时间信息不完整' % when
```

这就是"输出"的完整形状：**状态词 + 原始时间 + 一句人话**。

---

## 4. 失败处理：>30s 判补传，以及"本地已保存/远端待接收"（90 秒）

### 4.1 阈值这一侧的失败处理

`> 30s 判 recovered` 本身就是失败处理策略，它承认三件事：

| 现实 | 代码怎么应对 |
|---|---|
| 设备会断网 | 数据先进 90 条环形缓存（`main.c:106` `#define CACHE_QUEUE_SIZE 90`），联网后取出补发 |
| 补发的东西不是"现在" | 用 `original_ts` 记住真实采样时刻，>30s 就标 `recovered`，不许冒充实时 |
| 缓存会满 | `g_cache_drops` 计数（`main.c:119`），随轮询上报，页面显式提示"未静默隐藏" |

第三条值得单独说：缓存满了会丢数据，代码**不吞掉这个事实**，而是把丢弃条数上报，让页面说出来。

### 4.2 `dual_state()`：另一层状态

`delivery_status.py:31-51`。它解决的是**比单条记录更大的问题**：设备本地还有一堆没送出去的，用户看到的"最新数据"其实已经断层了。

```python
if cache_count > 0:
    return {'state': 'pending', ...
            'text': '设备本地已保存 %d 条，远端尚未接收（联网后自动补传）；远端已接收累计 %s 条'}
return {'state': 'synced', ...
        'text': '本地已保存记录均已送达：远端累计接收 %s 条（设备本地缓存 0/%d）'}
```

- `pending`：本地还有 `cache_count` 条没送出去。**这时候页面上的"最新"是陈旧的**，必须说清楚。
- `synced`：本地全送完了。
- 传进来的参数不是数字 → `unknown`，文案 `设备缓存状态未知`。

这一层的意义：`classify_delivery` 只判**单条**记录的时间属性，`dual_state` 判**整体**同步状态。两个都缺一不可——单条都是 `live`，但本地还有 50 条没发，整体依然是"要断"的。

**但必须说清楚：`dual_state()` 目前没有任何调用点。**
`grep -rn "dual_state" --include=*.py --include=*.html .` 在课程仓库里只命中它自己的定义，线上跑的是两份**独立重复实现**：

| 层 | 位置 | 做法 |
|---|---|---|
| 服务端 | `app.py:3180-3204` | 自己读 `source_states` 里的 `device_cache`、`COUNT(*) FROM accelerometer`，塞进 JSON 返回，不进这个模块 |
| 前端 | `index.html:2846-2860` | 自己用 `c.count > 0` 拼文案（见下） |

```javascript
// index.html:2849-2857
if (c && c.count > 0) {
    stxt.innerHTML = '📦 设备本地已保存 <b>' + c.count + '</b> 条，远端尚未接收'
        + '（联网后自动补传）；远端已接收累计 ' + recv + ' 条';
} else {
    stxt.innerHTML = '✅ 本地已保存记录均已送达：远端累计接收 <b>' + recv + '</b> 条'
        + (c ? '（设备本地缓存 0/' + c.capacity + '）' : '');
}
```

所以 `dual_state()` 是**这次迁移抽出来的候选实现，还没接上线**。它的文案与上面这段 JS 逐字对应，但接线是后续工作，本轮没做。讲的时候不能把它说成"已经在用的逻辑"。

（顺带修正一条旧记录：`evidence/week14/` 的用例 note 里写着"页面里不存在「本地已保存、远端待接收」这句字面文案"，这句不准确——`index.html:2849-2850` 就是这个字面文案，只是它需要设备上报 `cache_count > 0` 才会渲染。第14周用例当时没构造这个条件，所以没看到。本轮不改第14周产物，仅在此注明。）

### 4.3 "补传"和"丢弃"的边界

补传不是万能的。90 条缓存满了之后新采的数据会被丢弃，`g_cache_drops` 加一。所以：
- 补传成功 → `recovered`，数据在，只是晚
- 缓存溢出 → **数据不在**，只有一个丢弃计数

代码从不把这两种情况混为一谈。页面文案（`index.html:2833`）也分开写：`数据未丢失的部分已按原始时间补传`。

---

## 5. 独立改动：阈值 30s → 20s（60 秒）

改动落在 **Guardian-Star 仓库**（个人项目），提交 `1f39b78`，diff 见 `CHANGE.diff`。

**为什么改这个数？** 30s 的容忍窗口对"环境监护"场景太宽——用户看到的是 30 秒前的温湿度，却以为"现在"。20s 更贴合"打开页面就看当前"的预期。

**改动连带影响了什么（必须说）**：只改常量会让边界单测必然失败。实测 `AssertionError: 'recovered' != 'live'`。所以同步改了 Guardian-Star 仓库里的 tests/test_delivery.py（不属本仓库，此处仅引述）：

```python
self.assertEqual(delivery.classify_delivery(1000, 1019), "live")       # 19s <= 20
self.assertEqual(delivery.classify_delivery(1000, 1021), "recovered")  # 21s > 20
self.assertEqual(delivery.classify_delivery(1000, 1029), "recovered")  # 29s：本次新增的判定变化
```
结果 10/10 通过。**这是两处改动，不是一处**——但第二处是改常量导致的必然结果，不是我顺手加的。

---

## 6. 两套"前后对照"，为什么需要两套（60 秒）

这里有个坑，我如实交代：

### 6.1 `regression.py` 前后两份输出**逐字相同**

按任务要求跑了 `python week17_migration/regression.py`，改动前后各存一份。结果 `diff` 完全一致。**这个"相同"不是"改动无副作用"的好消息，是"这个脚本测不到本次改动"**。

根因两条：
1. `regression.py:5` 导入的是**本仓库**的 `module/delivery_status.py`（阈值仍是 30），不是 Guardian-Star 里被改的那份。
2. 它的 5 个样本延迟是 `0 / 12 / 31 / 120 / 无补传`，**没有一个落在 20–30s 之间**——而阈值 30→20 只在 `(20, 30]` 区间产生差异。

### 6.2 `regression.py` 真正测的是什么（我一开始也看错了）

它的 `old_rule` 是：
```python
def old_rule(original_ts, retransmit_ts):
    return 'recovered' if (retransmit_ts or 0) > 0 else 'live'
```
这**不是**"阈值 30 的旧版本"，是**迁移前第14周的更粗糙逻辑**：只要有过补传时间就一律算补传，完全不管延迟。所以它的 2/5 变化（`实时上报`、`延迟 12s 补传` 从 `recovered` 变成 `live`）证明的是**迁移本身**有价值——短延迟不再被误标成补传。

它服务的是"迁移前 vs 迁移后"，不是"阈值 30 vs 阈值 20"。两者都重要，但不能互相顶替。

### 6.3 补一套真的能测到阈值的对照

`compare_threshold_20261215.py`：同一份脚本、同一套 9 个样本（12/19/20/21/25/29/30/31/120 秒，覆盖三个区间），只换被测模块。

| 文件 | 被测模块 | 结果 |
|---|---|---|
| `compare_threshold_before.txt` | 改动前模块（阈值 30，用 `git show b8d03b3` 从 Guardian-Star 取出，放在 `_local_scratch/gs_before/`） | 探测边界 = 30s，**0/9 变化**，`[OK]` 基线 |
| `compare_threshold_after.txt` | Guardian-Star 当前（`RECOVERED_DELAY_S=20`） | 探测边界 = 20s，**4/9 变化**，`[OK]` |

4 处变化全部落在 `(20, 30]`：**21s / 25s / 29s / 30s**，全部 `live → recovered`。区间外 0 处变化。

脚本会先**探测被测模块的实际边界**再决定用哪套断言：探到 30 就走"基线模式"（0 差异才对），探到 20 才走"必须恰好 4 处变化"。探到别的值直接 `FAIL`，拒绝出结论——防止拿到一份"看起来跑通了"但其实测错对象的输出。

---

## 7. 这套代码没做到什么（必须列）

1. **主服务没有 import 这个迁移模块**。`week13_14_15_edge_inference/server/app.py:480-491` 是硬编码的同一套逻辑（`if delay_s > 30`），`grep` 不到 `from module import ...`。所以本次改动**不影响课程主服务**，只影响 Guardian-Star。迁移是"抽出来复用"，还没做"反向替换"。
2. **`dual_state()` 没有调用点**（第 4.2 节）。抽出来了，但服务端和前端各自还在用自己的重复实现。这是迁移只做了一半。
3. **阈值是写死的常量，没有配置入口**。改 20 要改代码 + 改测试 + 重新部署，不能按设备/按场景下发。
4. **`unknown` 没有任何告警**。判成 `unknown` 的记录只是静静躺在库里，页面不会提示"有 N 条时间信息不可信"。
5. **时钟不同步问题没处理**。如果设备时钟比服务器快 1 分钟，`rt - ot` 可能是负数，此时 `(rt-ot) > 30` 为假 → 判 `live`。负数延迟不会被识别成"时钟异常"。
6. **`dual_state` 的 `capacity` 是设备上报的，服务端不复核**。设备报错容量，文案就照着错的算。
7. **90 条缓存溢出后的数据永久丢失**，只有一个计数，无法补回。

---

## 8. 五分钟怎么分配（演讲节奏）

| 段落 | 时长 | 只讲这一件事 |
|---|---|---|
| 定位 | 15s | 三状态，回答"实时还是补传" |
| 输入 | 60s | `original_ts` 是身份，`retransmit_ts` 是"有没有补传"，两者不能混 |
| 状态 | 90s | 四个分支，重点讲 ③ 从严 和 ④ 严格大于（30s 是 live） |
| 输出 | 90s | 双时间戳：`recovered` 必带原始时间；"多久以前"按 `observation_time` 算 |
| 失败处理 | 90s | 阈值 + `dual_state` 两层；缓存溢出丢数据不偷偷藏 |
| 改动与对照 | 60s | 30→20，连带改测试；`regression.py` 测不到，另做了真对照 |
| 没做到的 | 15s | 主服务没接入；`unknown` 无告警；时钟异常不识别 |

**可能被追问的三个问题，先想好答案：**

- **"为什么 30 秒算实时？"** 30 秒是容忍窗口的经验值，不是推导出来的。它的作用不是精确，是给用户一个"这数据还算现在"的心理界限。真正的判据是 `original_ts`，阈值只是把"多晚算晚"量化。
- **"延迟是负数怎么办？"** 现在会判 `live`。这是缺陷（第 7 节第 4 条），正确做法是 `abs(rt-ot)` 超过一定范围就判 `unknown`。我没改，因为那是另一个判断标准，不该混进这次改动。
- **"`regression.py` 前后一样，是不是说明改错了？"** 不是。它导入的是课程仓库那份（阈值仍 30），而且 5 个样本没有一个落在 20–30s。要测这次改动必须换被测模块，所以另写了 `compare_threshold`，结果 4/9 变化。
---

## 9. 证据清单（每个文件对应哪句话）

| 文件 | 证明什么 | 怎么读 |
|---|---|---|
| `CHANGE.diff` | Guardian-Star 里真的只改了这一处（含连带单测） | `git format-patch -1 HEAD --stdout`，73 行，提交 `1f39b78` |
| `regression_before.txt` | `regression.py` 改动前的输出 | 8 个测试 OK，`2/5` 样本变化——它测的是**迁移前规则 vs 迁移后模块** |
| `regression_after.txt` | `regression.py` 改动后的输出 | **与 before 逐字相同**。原因见 6.1，不是"改动无副作用"的证明 |
| `compare_threshold_before.txt` | 改动前模块（阈值 30）的基线 | 探测边界 30s → `0/9` 变化，`[OK]` |
| `compare_threshold_after.txt` | 改动后模块（阈值 20）的真实差异 | 探测边界 20s → `4/9` 变化，全在 `(20,30]`，`[OK]` |
| `01_explain_compare.png` | 上面两份 txt 的左右并排对照 | 左 0/9、右 4/9，变化行标黄。**这是终端输出的等宽排版还原，不是终端窗口原截图** |
| `02_ui_recovered_card.png` | 「📦 已接收（补传） 原始时间：…」在真实页面上渲染 | 多源状态页，加速度传感器卡片显示 `原始时间：2026-12-14T20:06:37` |
| `03_ui_history_badge.png` | 历史表整页（徽标偏小，看清用 04） | 200 行里有 197 行带补传徽标 |
| `04_history_badge_zoom.png` | 「📡 真实设备」+「📦 补传」并列，逐行可读 | 从 03 里按表格区域裁切放大 1.6 倍，行内字号临时放大（只影响渲染，未改文件） |
| `report.md` / `assertions.json` | 8 条断言全 PASS 的原始记录 | 用例 `week17_delivery_status`，端口 5017，全程只读 |

**截图是怎么来的（不能含糊）：**
- `02` / `03` / `04` 由 `node tools/ui_evidence/run.mjs week17_delivery_status` 真实驱动 Chrome 打开 `http://127.0.0.1:5017/` 截取，**没有任何 POST 注入**，读的是库里已有记录。
- `01` 是 headless Chrome 渲染一份等宽排版 HTML 得到的图，内容与两份 txt 逐字一致，页脚已注明"非终端窗口原始截图"。
- `04` 的放大是靠 `Page.captureScreenshot` 的 `clip` 参数 + 临时 `style`，截完即恢复，不碰仓库文件。

**8 条断言的原值（摘自 `report.md`）：**
```
1 库里存在 recovered 且带双时间戳的记录        PASS  行数=197
2 库里同时存在 live 记录                       PASS  行数=3
3 recovered 行 延迟全部 > 30s                 PASS  197/197，样本 [340,336,332,328,...]
4 卡片出现「📦 已接收（补传）」                 PASS  3 张卡片命中
5 补传卡片给出「原始时间：」                    PASS  2026-12-14T20:06:37
6 卡片同时展示数据年龄（按 observation_time）    PASS  1015分5秒前 [已过期]
7 历史表渲染「📦 补传」徽标                     PASS  197 个
8 无 JS 控制台错误                             PASS  0 条
```

抽查一条真实记录，算式写在 `report.md` 里，可自行核对：
```
id=1819  original_ts=1797249997  retransmit_ts=1797250124
1797250124 - 1797249997 = 127s > 30  →  recovered ✅
```

---

## 10. 本次交付的边界（说清楚，别夸大）

**做到的：**
- 讲稿四要素齐全，每个结论都能指到具体文件行号
- Guardian-Star 阈值 30→20 已提交（`1f39b78`），diff 已导出
- `regression.py` 前后各存一份（如实保留"两份相同"这个事实，并解释了原因）
- 另建 `compare_threshold` 给出真正能测到阈值变化的 before/after 对照（0/9 vs 4/9）
- 4 张运行截图，文件来源和生成方式均已标注
- 8 条 UI 断言全 PASS，全程只读、零注入

**没做到 / 需要当面说清楚的：**
1. **`regression.py` 的两份输出相同**，它们不构成本次改动的对照证据。真正的对照是 `compare_threshold_*`。如果只交那两份 txt 就说"前后对照完成"，是假话。
2. **主服务仍未接入迁移模块**，改动只在 Guardian-Star 生效，课程主服务行为不变。
3. **`dual_state()` 没有任何调用点**，是"抽出来但没接线"。
4. **阈值改动没有回归到硬件**：延迟 20–30s 的补传在真机上的实际表现（尤其是缓存 90 条的覆盖窗口）没有实测，只有单元级验证。
5. **没有真人参与本周验证**。所有截图、断言都是我（AI 代理）跑的。第16周要求的"真人可用性测试"与本周不冲突，但本周也不因此变成"真人验证过"。
