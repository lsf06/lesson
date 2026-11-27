# 第7周 提交说明：按需获取一张环境图像

> 目录：`week7_image_capture/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**A（实机 9,434 B JPEG，SHA256 校验）**

## 1. 本周解决什么问题

用户要看"现在"的画面时，系统必须说清：**采到了没有**、**是哪一刻的**。
最容易犯的错是把上一张成功图当成这一次的成功。

## 2. 运行方式

```bash
cd week7_image_capture/server
pip install -r requirements.txt
python app.py             # 0.0.0.0:5000
```

板端：OV2640，`main.c` 中 `SERVER_URL` 指向本机；拍照后以 multipart 上传。

## 3. 流程与防作弊

```
网页 POST /api/capture_image → 建 collection_requests(action='capture')
        → 板端轮询取令 → 拍照 → POST 上传 JPEG → 落盘 static/captured/
        → 同一事务把该请求置 COMPLETED 并写 completed_at
```

**防作弊（核心）**：

| 规则 | 做法 |
| :--- | :--- |
| 旧图不得冒充新图 | 只认本次上传产生的文件（落盘时间 + `completed_at` 同窗口） |
| 失败要显式 | 镜头遮挡/上传失败 → 保持 `FAILED`/`TIMEOUT`，不回退显示上一张成功图 |
| 采集时间必须带 | 页面显示 `captured_at`，与文件 mtime 一致 |

接口：`POST /api/capture_image`、`GET /api/image_history`；表：`captured_images`。

## 4. 当堂验证怎么做

1. 网页点"拍一张"→ 画面更新，记下文件名与 `captured_at`；
2. **挡住镜头**再拍 → 应明确报"画面不可用/采集失败"，**不能**继续显示上一张；
3. 断网再拍 → 状态停在等待并最终超时，旧图不得被标为本次成功；
4. 对照 `static/captured/` 里文件的创建时间与库里的 `completed_at`。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| 2026-11-02 实拍：09:32:07 发起 → 板端 9,434 B → `CAPTURE: HTTP 200`（210 ms）→ `capture_20261102_093209.jpg` | 根 `README.md` §7.6；`evidence/week07/REAL_DEVICE_20261102.md` |
| SOI/EOI 完整、SHA256 `FA2DA623…B8790885` | 同上 |
| 历史实拍 59 张（3–8 KB，大小互不相同，人工确认为真实场景） | `week13_14_15_edge_inference/server/static/captured/` |

## 6. 与大纲的差距（不隐瞒）

- 曾有一处口径错误：上传落盘后没有把 `collection_requests` 置 `COMPLETED`，请求被
  `_check_timeouts()` 5 s 阈值误刷成 `TIMEOUT`。**已修复**（commit `7bdffca`），并在 11-02 复验。
- 采集权限/隐私：本周只在教学场景使用，无个人敏感信息；但**没有**写明"最少保留"策略的配置项。

---
**复现所需**：ESP32-S3-EYE（OV2640）、同网段 PC、能挡镜头的遮挡物。
