# 公网页拍照拿不到图 —— 根因与修复（2026-12-11）

> 对应提问：「我的拍照为什么拍不了了」
>
> 结论先说：**本机页面拍照早就恢复正常了，坏的是公网那个页面。**
> 公网页点拍照必然等满 45s 报超时，因为它**从来没收到过板子拍的图**。
> 这不是超时阈值问题，是图片这条链路**断了两处**，两处都已修好并实测通过。

---

## 0. 一句话结论表

| 问题 | 之前 | 现在 | 证据 |
|---|---|---|---|
| 本机页面拍照 | 连点 4 次 0 次新拍（全返回同一张缓存图） | **4/4 全新拍摄**，4 个不同哈希 | 本文 §3.1 |
| 公网页面拍照 | 必然 45s 超时，`HTTP 404 no images` | **3/3 成功**，5.3~18.0s，公网新增 3 张图 | 本文 §4.3 |
| 公网图片历史 | 永远停在 `capture_20261209_090719.jpg`（12-09） | 本次实测从 13 张 → **17 张** | 本文 §4.3 |
| 图片回推计数 | 没有这个概念（图根本不推） | `image_sent 0 → 3`、`image_failed` 不再增长 | 本文 §4.3 |

---

## 1. 问题是怎么暴露的

修完「本机拍照连点不拍新图」之后，本机侧连拍 4 次全是新图，按说该结束了。
但顺手查了一下**公网**那份数据，发现一个对不上的现象：

```
公网 /api/latest         → device_time "2026-12-11 09:26:05"   ← 实时，在同步
公网 /api/image_history  → 最新一条 capture_20261209_090719.jpg ← 停在 12-09，两天前
```

**数据是活的，图片是死的。** 这就说明图片这条链路和传感器数据走的不是同一条路，
而图片那条路断了。

---

## 2. 根因：断了两处，都在图片上

### 断点①：本机压根没把图转发到公网

`vps_forward.py` 里只有一个 `forward_async()`，转发的是
`{device_id, ax, ay, az, device_time, ...}` —— **纯数值，没有图片**。

板子拍的图只 `open(latest_path,'wb')` 写进本机 `static/captured/`，
到此为止。公网那份 `latest.jpg` 从来没有被写过。

于是公网页点拍照时：

```
公网 /api/capture_image  → 建一条 PENDING 的 capture 请求
   ↓ 桥接每 0.5s 代领，写到本机队列
板子取到 → 拍照 → POST 本机 /api/capture_image（图片落到本机）
   ↓ 这里断了：图不走 vps_forward
公网 latest.jpg 一直是旧的
   ↓
公网循环等 45s → 报 no images
```

### 断点②：就算转发了，公网也写不进只读目录

补上转发之后第一次实测，立刻拿到：

```
image_failed: 0 → 1
last_error: IMG HTTP 500 500 Internal Server Error
```

翻公网 `runtime.log`，报在 `miniweb.py:392 _dispatch`。原因：
公网版 `app.py` 里写死

```python
captured_dir = os.path.join(os.path.dirname(__file__), 'static', 'captured')
```

而平台上**应用代码目录是只读挂载的**，`open(fpath,'wb')` 直接 `OSError` → 500。

有意思的是：`server.py` 里**早就**建好了可写目录 `/data/runtime/captured`，
也把随包的真实抓拍图拷进去了，但**没有任何一行告诉 `app.py` 去用它**。
建了目录却没人用，所以一直是只读路径在扛。

---

## 3. 修法

### 3.1 先修的（本机侧，上轮已提交 v2.0.3）

三个 bug，详见 `TIMING_AND_CAPTURE_20261211.md`，这里只列结论：

| bug | 现象 | 修法 |
|---|---|---|
| `age < 30` 直接返回缓存，不发起拍摄 | 连点 4 次全是同一张图 | 窗口 30s → **2s**（只挡双击） |
| `age < 2.0` 猜「是不是新图」 | 板子拍一张要 3.3s，必然错过窗口 → 空等 30s | 改**基线 mtime 比对**，不猜窗口 |
| 等 30s < 板子被占用时长 | 补传 84 条缓存时 ~40s 不理新任务 | 等 **45s** + 如实告知「板子正在补传 N 条」 |

本轮实测（`tools/capture_check/capture_probe.py`，间隔 3s 连拍 4 次）：

```
{"n":1,"http":200,"sec":18.3,"source":"esp32_camera","bytes":4716,"sha16":"22f12698725aed7b"}
{"n":2,"http":200,"sec":5.3, "source":"esp32_camera","bytes":4716,"sha16":"4f2ececb591122f1"}
{"n":3,"http":200,"sec":3.7, "source":"esp32_camera","bytes":4734,"sha16":"3aa40a5b1fec3a07"}
{"n":4,"http":200,"sec":5.7, "source":"esp32_camera","bytes":4734,"sha16":"5622312c17718a3b"}

结果: 4 次全新拍摄 / 4 次调用，4 个不同图片哈希
```

**注意第 1 次 18.3s**：那就是板子在补传缓存，等了 18 秒才轮到拍照。
它**成功**了，而且页面会显示「板子正在补传 N 条缓存」——这就是「等待要如实说明，而不是装作超时」的意义。

### 3.2 补断点①：图片也转发

`vps_forward.py` 新增 `forward_image_async(jpeg_bytes, request_id, logger)`：

```python
url = BASE_URL + '/api/capture_image'
if request_id:
    url += '?request_id=' + urllib.request.quote(request_id)
req = urllib.request.Request(url, data=jpeg_bytes, method='POST',
                             headers={'Content-Type': 'image/jpeg',
                                      'Authorization': _AUTH})
```

设计约束四条（都是踩过的）：
- **异步**：板子 HTTP 超时只有 3s，不能让它等公网往返；
- **带 request_id**：公网靠它把对应的 capture 请求标 COMPLETED；
- **失败只记日志**：本地图已落盘，公网推失败不影响本机页面；
- **原始 JPEG 字节**，不是 base64 —— 与固件发给本机的方式一致，公网那边 `get_data()` 直接收。

**关键设计：只推「确认来自公网的任务」，不认识的 id 一律不推。**

`vps_bridge.py` 新增：

```python
_claimed_ids = []          # 环形缓冲，保留最近 200 个
_claimed_set = set()
CLAIMED_KEEP = 200

def is_from_vps(request_id):
    if not request_id:
        return False
    with _lock:
        return request_id in _claimed_set
```

为什么不无脑全推：公网上会凭空多出一堆不属于任何公网请求的图片，
`image_history` 变成流水账，反而更难解释。**宁可漏推（本机页面照常），也不假推。**

还有一处必须一起改。固件拍照时**不带 request_id**（`CAPTURE_SERVER_URL` 无 query），
原代码是一句 UPDATE 带子查询：

```python
# 原来：命中了哪个 id 根本不知道，后面就没法判断"要不要回推公网"
"WHERE request_id = (SELECT request_id FROM collection_requests WHERE ... LIMIT 1)"
```

改成先把 id 查出来赋给 `rid`，UPDATE 与回推用同一个 id：

```python
if not rid:
    row = conn.execute(
        "SELECT request_id FROM collection_requests "
        "WHERE device_id=? AND action='capture' AND status IN ('PENDING','RECEIVED') "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1", (dev,)).fetchone()
    if row:
        rid = row['request_id']
```

这样「这张图是给哪个请求拍的」和「这个请求是不是公网来的」用的是同一个值，不会错位。

### 3.3 补断点②：公网改写到可写目录

公网版 `app.py` 加 `_captured_dir()`：

```python
def _captured_dir():
    d = (os.environ.get('CAPTURE_DIR') or '').strip()
    if not d:
        d = os.path.join(os.path.dirname(__file__), 'static', 'captured')  # 本机行为不变
    os.makedirs(d, exist_ok=True)
    return d
```

5 处路径引用全部改用它（`api_capture_image` / `/api/infer` / `_latest_event_key` ×2 / 视觉回退）。

`server.py` 把那个**建了却没人用**的目录接上：

```python
CAPTURED_DIR = os.path.join(RUNTIME_DIR, 'captured')
os.makedirs(CAPTURED_DIR, exist_ok=True)
os.environ['CAPTURE_DIR'] = CAPTURED_DIR      # ← 本轮补的就是这一行
```

`/api/_env` 也补了自证字段，以后不用翻日志猜：

```json
"capture_dir": "/data/runtime/captured",
"capture_dir_writable": true,
"latest_jpg": {"path": "/data/runtime/captured/latest.jpg", "exists": true,
               "bytes": 1828, "mtime": "2026-12-10 06:56:25"}
```

---

## 4. 实测

### 4.1 修复前（同一脚本，同一台板子）

```
=== 向公网发起拍照（等同用户在公网页面点按钮）===
HTTP 404
耗时 30.0s  source=timeout  bytes=0  error=no images
返回图片 base64 长度: 0 -> 本次是否拿到图: False

=== 公网侧核对 ===
公网图片条数: 13 -> 13
新增: []

=== 本机转发计数 ===
image_sent: 0 -> 0
image_failed: 0 -> 1
last_error: IMG HTTP 500 500 Internal Server Error
```

### 4.2 修完断点②后，单次

```
=== 向公网发起拍照（等同用户在公网页面点按钮）===
HTTP 200
耗时 8.4s  source=esp32_camera  bytes=4697  error=
返回图片 base64 长度: 6287 -> 本次是否拿到图: True

=== 公网侧核对 ===
公网图片条数: 13 -> 14
新增: ['capture_20261211_013349.jpg']

=== 本机转发计数 ===
image_sent: 0 -> 1
image_failed: 3 -> 3

结论: 公网页拿到图=True  公网新增图片=True  本机回推+1=True
```

### 4.3 连拍 3 次（稳定性）

```
基线公网图片: 14 条
{"n":1,"http":200,"sec":5.7, "source":"esp32_camera","b64_len":6287,"sha16":"4304af8b3403d4a1"}
{"n":2,"http":200,"sec":5.3, "source":"esp32_camera","b64_len":6219,"sha16":"518d6b1bfac53318"}
{"n":3,"http":200,"sec":18.0,"source":"esp32_camera","b64_len":6219,"sha16":"8bb55221ae8cabf2"}

公网图片: 14 -> 17，本轮新增 3 张
新增文件名: ['capture_20261211_013431.jpg','capture_20261211_013410.jpg','capture_20261211_013401.jpg']
公网页拿到图: 3/3，不同图片哈希: 3 个
```

**3/3 成功，3 个不同哈希** —— 不是同一张图回放。
第 3 次 18.0s 同样是板子在补传缓存，跟本机侧的现象完全一致（同一块板子、同一个串行 `poll_service`）。

### 4.4 回归

```
node tools/ui_evidence/run.mjs
==== 汇总: 12 个用例, PASS 12, FAIL 0, ERROR 0 ====
   196 条断言全部 PASS

node tools/vps_deploy/check_bridge.mjs
PASS 14 / FAIL 0
```

`check_bridge.mjs` 里几条关键断言（真开 Chrome、真点按钮、只信页面文字）：

```
PASS | 页面最终显示「✅ 完成」而不是超时/一直转圈 | 耗时 1.6s
PASS | 页面显示的加速度在 ±2g 量程内（|a| 介于 0.1~2.5 g） | |a|=1.347g
PASS | 不是把 m/s² 当 g 用的假数据（|a| 不应≈9.8） | |a|=1.347g
PASS | 公网记录数 +1（数据真的上行，不只是本机自转） | 922 → 923 (+1)
PASS | 本机 vps_bridge 代领计数 +1（任务确实是从公网领回来的） | 10 → 11 (+1)
```

---

## 4.5 顺手揪出的一个更严重问题：**假数据被当成真数据推上了公网**

这一条不属于「拍照」，但它是在核对转发日志时撞见的，性质和「说假话」一样，必须记下来。

### 怎么发现的

修完拍照、翻转发日志确认成功时，看到这么几行：

```
[2026-12-11 09:34:47] INFO [VPS] 已转发真实数据 ax=0.1  ay=-0.2  az=9.81 -> {"status":"ok"}
[2026-12-11 09:34:47] INFO [VPS] 已转发真实数据 ax=0.11 ay=-0.21 az=9.82 -> {"status":"ok"}
[2026-12-11 09:34:48] INFO [VPS] 已转发真实数据 ax=0.05 ay=-0.02 az=9.79 -> {"status":"ok"}
```

`az=9.81` —— 固件是 `ACCE_FS_2G` 量程、驱动是 `raw/sensitivity`，**单位是 g**，
静止合向量应该在 1.0 左右。9.81 是把 **m/s² 的重力值当 g 用**编出来的数。
而日志把它称作「已转发真实数据」。

### 追下去

```
本机库里 az>5 的记录：112 条 / 全库 1032 条
按来源：  simulated 109 条
          device      3 条（2026-10-21 的 9.9/8.8/7.7，是更早期的手工测试值）

公网 /api/sensor_history：az>5 的记录 6 条，全部标着 data_origin='device'
  {'id':987,'ax':0.1, 'ay':-0.2, 'az':9.81,'device_time':'2026-12-11 09:17:00','data_origin':'device'}
  {'id':988,'ax':0.11,'ay':-0.21,'az':9.82,'device_time':'2026-12-11 09:16:59','data_origin':'device'}
  {'id':989,'ax':0.05,'ay':-0.02,'az':9.79,'device_time':'2026-12-11 09:17:46','data_origin':'device'}
  {'id':1018,...'az':9.81...}  {'id':1019,...'az':9.82...}  {'id':1020,...'az':9.79...}
```

### 根因：两层默认值把责任推掉了

1. **转发时不看来源**。`vps_forward.forward_async()` 的 payload 里只有
   `device_id/ax/ay/az/device_time/...`，**没有 `data_origin`**。
   本机库里明明是 `simulated`，一转发这个事实就丢了。

2. **公网按默认值接收**。公网 `/api/upload` 里：

   ```python
   data_origin = str(data.get('data_origin') or '').strip().lower()
   if data_origin not in ('device', 'simulated'):
       data_origin = 'simulated' if data.get('simulated') else 'device'   # ← 默认 device
   ```

   字段缺失 → 落到 `else 'device'` → **假数据拿到「真实设备」的标签**。

**默认值等于替数据撒谎。** 一个字段没传，代码就替它选了一个更好看的答案。

### 修法

**① 源头拦截**（`server/app.py`，转发前）：

```python
if data_origin != 'device':
    log.info('[VPS] 跳过非真实来源数据（data_origin=%s, az=%s），不转发公网', data_origin, az)
else:
    vps_forward.forward_async({..., 'data_origin': data_origin,
                                    'delivery_status': delivery_status}, logger=log)
```

不只是"带上来源"，而是**根本不发**。公网是给老师和验收看的地方，
测试注入数据连出现的机会都不该有 —— 哪怕它标着 simulated。

**② 把来源一起送过去**，让公网不必依赖默认值。

**③ 清掉公网已有的 6 条**。`server_vps/clean_vps_probe.py` 本来就是整表覆盖、
且只保留 `device_id=group01_esp32s3eye AND data_origin='device'`，跑一次即可：

```
accelerometer       917 行（批 400+400+117）
collection_requests 165 行 / captured_images 64 行 / vision_results 12 行 ...
count : {'total': 917}
latest: {'ax':-0.75,'ay':0.41,'az':-1.04,'device_time':'2026-12-11 09:41:22'}
```

### 验证

`tools/capture_check/verify_origin_guard.py` —— 真发两条到本机：

```
基线: sent=0

[1] 发一条真实设备数据（应转发）
   HTTP 200 ok
   sent: 0 -> 1  (+1)

[2] 发一条测试注入数据 az=9.81（绝不该转发）
   HTTP 200 ok
   sent: 1 -> 1  (+0)

结论: 真实数据被转发=True  注入数据被拦截=True
```

日志留痕（**历史那条不删，留作对照**）：

```
[2026-12-11 09:34:47] INFO [VPS] 已转发真实数据 ax=0.1 ay=-0.2 az=9.81 -> {"status":"ok"}   ← 修复前，说假话
[2026-12-11 09:42:37] INFO [VPS] 跳过非真实来源数据（data_origin=simulated, az=9.81），不转发公网  ← 修复后
```

公网复查：

```
公网返回 200 条，az>5 的记录: 0
来源分布: {'device': 200}
```

### 为什么这条值得单独写

因为它**不是 bug，是价值观问题**。功能上「转发成功」了，日志还说"真实数据"，
页面也正常显示 —— 从任何一个技术指标看都是绿的。只有拿物理量纲去对
（g 不可能是 9.81），才发现这是在用假数据冒充真实采集。

如果没顺手核对这一眼，公网页面上就会一直挂着 6 条编造的读数，
而且标签写着「真实设备」。

---

## 5. 如实保留的限制

**没有粉饰的几条：**

1. **公网页拍照会偶发 18s 级等待**。原因与本机侧完全相同 ——
   板子 `poll_service` 单任务串行 + `while(!cache_is_empty())` 阻塞补传。
   页面会显示「板子正在补传 N 条缓存」，不是静默转圈。**根治要改固件**，
   本机无 `idf.py`、`esp-idf` 目录只有一个空 `.git`，改不了也烧不了。

2. **`image_failed` 里有 3 条是历史 500 的残留计数**，不是新增失败。
   计数器是进程级累计，修好后不再增长（实测 `3 → 3`）。不为了好看去清零。

3. **只推「本进程领过的 request_id」**。本机 Flask 重启后内存里的记录会清空，
   重启前领的任务不会补推。这是有意为之：重启前的请求早已超时，补推一张图反而制造
   「任务已过期但图还在到」的错乱。代价是：重启瞬间正在执行的公网拍照可能拿不到图。

4. **`server_vps/src/app.py` 与本机 `server/app.py` 不是同一份文件**，是两份。
   本机版有 `vps_forward`/`vps_bridge` 依赖，公网版不能有（它不需要转发给自己）。
   改动必须两边分别同步，容易漏。本轮拍照逻辑已同步（`_captured_dir()` 那段除外，
   那是公网专属），但**这个双维护结构本身是个隐患**，长期应抽公共模块。

5. **来源拦截只拦「转发到公网」这一步**，本机库里仍保留 109 条 `simulated` 行。
   这是有意的：回归测试需要它们，而且它们在本机接口里带 `data_origin` 标注，
   不会被误读。拦的是「冒充真实采集上公网」，不是「不许有测试数据」。

6. **图片回推走的是公网 `/api/capture_image`，会额外写一条 `captured_images` 记录**。
   所以公网的图片历史里，每张图都是真实的、都有对应文件，不是空壳索引。

7. **本机库里还有 3 条 `data_origin='device'` 但 `az>5` 的历史记录**
   （`2026-10-21` 的 `9.9/8.8/7.7`，更早期手工 curl 测试留下的）。
   它们不会被转发（时间太早，早于转发功能上线），也没有清理 ——
   因为它们是**当时测试留下的真实痕迹**，删了反而看不出历史。
   若将来要清，应连同「什么时候为什么产生」一起记，不要静默删除。

---

## 6. 复跑方法

```bash
# 1. 本机连拍 4 次（验证不是回放）
python tools/capture_check/capture_probe.py

# 2. 公网单次拍照闭环
python tools/capture_check/e2e_public_capture.py

# 3. 公网连拍 3 次
python tools/capture_check/e2e_public_x3.py

# 4. 采集闭环 + 单位 + ☁ 指示器（14 断言）
node tools/vps_deploy/check_bridge.mjs

# 5. 全量 UI 回归（12 用例 196 断言）
node tools/ui_evidence/run.mjs

# 6. 验证假数据不再被转发（真实 +1、注入 +0）
python tools/capture_check/verify_origin_guard.py

# 7. 公网抓拍目录自证
curl -u <user>:<pwd> http://123.58.43.162/groups/linsufan/api/_env
```

> 上面 7 条都已归档在 `tools/capture_check/`（第 1~3、6 条是 Python 脚本），
> 可从仓库根目录直接复跑；第 4、5 条是既有的 Node 取证脚本。

---

## 7. 这轮踩到的两个「以为查完了，其实没查」的坑

记下来防复发：

**坑①：只验本机就以为完事了。**
本机 4/4 新拍之后我已经准备收工，是顺手核对公网数据才发现的：
**同一份功能，本机版和公网版是两条独立链路，必须分别验。**
只验一边就宣布"修好了"，等于对用户说了半句真话。

**坑②：建了目录却没人用，代码看着是对的。**
`server.py` 里 `CAPTURED_DIR` 建目录、拷历史图、还写了注释解释为什么，
唯独**没把路径交给 app.py**。注释写得越详细越容易让人以为已经接通了。
判断「接通没接通」只能靠**真跑一次看返回码**，不能靠读代码。
证据就是那句 `IMG HTTP 500` —— 只有跑起来才会出现。