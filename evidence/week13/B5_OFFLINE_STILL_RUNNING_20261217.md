# B5 第13周「断网后设备端仍运行」—— 真机实测（2026-12-17）

> 前置：与 `A5_OFFLINE_RECOVERY_20261217.md` 是**同一次实验**，这里只抽第13周关心的那部分。
> 执行：2026-12-17 13:23:56 断 WLAN → 13:24:49 恢复（断 53 秒）
> 串口原始日志：`evidence/week18/A5_reconnect_20261217.log`
> 板子：`group01_esp32s3eye` @ `192.168.31.137`

---

## 1. 大纲要求 vs 本次实测

第13周「当堂验证」要求证明：**断网后设备端仍在本地运行**，不是断电或卡死。

**本次证到的**（有串口逐条日志）：

- 断网 53 秒期间，板子**继续按 4 秒周期采样**，共 11 次 `REQUEST [LOCAL]`，一次未断；
- 每次采样都调用了板端的 `device_infer_accel()`（`main.c:439`，纯本地规则，不依赖网络）；
- 数据全部进环形缓存，队列 `8/90 → 10/90`；
- 联网后 11 条全部补传入库（`evidence/week18/A5_OFFLINE_RECOVERY_20261217.json`）。

```
13:24:35 W MAIN: Server unreachable (10 consecutive failures), collecting for local cache (queue=8/90)
13:24:36 REQUEST [LOCAL]: ax=-0.73 ay=0.33 az=-1.05 @ 2026-12-17 13:24:35
13:24:36 I MAIN: Cached locally (queue=9/90)
13:24:40 REQUEST [LOCAL]: ax=-0.73 ay=0.33 az=-1.06 @ 2026-12-17 13:24:39
13:24:40 I MAIN: Cached locally (queue=10/90)
```

**本次没能证的**（不能含糊）：

- **设备端「视觉」推理（ESP-DL）在断网下是否仍可用，本次没测**。
  `device_infer_accel` 只是加速度三轴规则（`mag` 偏离 1.0 超 0.3 判 `moving`，否则 `static`），
  是「设备端推理」的一个特例，但**不等于**大纲要求的端侧视觉模型推理。
  要证后者需要在断网状态下触发一次拍照并让板子跑 ESP-DL，本轮没做（原因见下）。

---

## 2. 为什么没测到端侧视觉推理

尝试过触发拍照：

```powershell
curl -X POST http://127.0.0.1:5000/api/capture_image -d '{"device_id":"group01_esp32s3eye"}'
# → {"success": true, "source": "esp32_camera", "bytes": 5769, "waited_seconds": 13.9}
```

在线状态下拍照链路是通的（真机 `source=esp32_camera`，落盘 `capture_20261217_133650.jpg`，id=140）。
但**断网期间拍照请求无法从服务端下发**——板子拿不到 `pending_request`，
拍照只能靠板端按键触发，而不是网页发起。本轮没有在断网窗口内按板子按键，所以这条没测。

顺带记一个易错点：`/api/request_collection` **不接受 action 参数**，它永远插入 `action='data'`
（`app.py:911`）。要发起拍照必须用 `/api/capture_image`（`app.py:2023`，第 2207 行才写 `action='capture'`）。
我第一次调错接口，误以为拍照挂了，实际是接口用错了。

---

## 3. 与之前 `OFFLINE_ATTEMPT_20261215.md` 的区别

| | 12-15 那次 | 本次 12-17 |
|---|---|---|
| 断网方式 | 想断但**外网仍可达** | 真断开 WLAN 53 秒 |
| 结论 | 「一条都没证到，不能加分」 | 证到采集不停 + 补传闭环 |
| 归档 `scenario` | `online`（诚实标注不可声称断网） | 可声称「板子与服务器断链后仍运行」 |

**仍然要保留的限定**：本次断的是**服务端主机的 WLAN**，不是板子自身的 WiFi。
两种情况下板子看到的都是"服务器不可达"，固件走同一分支（`main.c:1106` `wifi_ok == false`），
所以对"断网后仍运行"这个结论成立；但严格说，**"板子 WiFi 掉线"这个场景本次未覆盖**。

---

## 4. 复跑方式

```powershell
# 1. 确认板子在线
ping 192.168.31.137

# 2. 开一个终端抓串口
python evidence\week14\serial_capture.py COM4 evidence\week18\A5_reconnect_$(Get-Date -Format yyyyMMdd).log

# 3. 另一个终端断网 40~60 秒再恢复
netsh wlan disconnect
# 等 50 秒
netsh wlan connect name="Xiaomi_037C"

# 4. 看日志里有没有 REQUEST [LOCAL] 连续出现 + 恢复后 RETRANSMIT
```