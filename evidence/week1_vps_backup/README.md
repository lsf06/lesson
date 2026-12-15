# 烧录前备份：第13–15周可回滚固件（2026-12-15）

## 这是什么

2026-12-15 把 `week1_periodic_upload` 的固件改成**VPS 直传**并烧进板子之前，
先把板子上**原来那套**（第13–15周合并固件，能拍照 + 能离线缓存 + 能设备端推理）
完整备份下来。目的是：**任何一步出问题，都能刷回去，不必重新编译。**

## 目录结构

```
week13_flashable/
├── flash_args                       ← 三个分区的烧录地址与 flash 参数
├── qma6100_wifi_upload.bin          ← 主程序（app 分区）
├── bootloader/bootloader.bin        ← 二级引导
└── partition_table/partition-table.bin
```

`flash_args` 内容：

```
--flash_mode dio --flash_freq 80m --flash_size 8MB
0x0      bootloader/bootloader.bin
0x8000   partition_table/partition-table.bin
0x10000  qma6100_wifi_upload.bin
```

## 校验值（回滚前先核这个，别刷错文件）

| 文件 | 字节数 | SHA256 |
|---|---:|---|
| `qma6100_wifi_upload.bin` | 5,365,792 | `2e6728b92172a651da1962515327e953162198ac9faac7e997c02a5ff5f8dbf3` |
| `bootloader/bootloader.bin` | 20,928 | `f9d17351da65e4ffb60237b486692e72f960cb2efb20b62fe6fff7a328a2b15b` |
| `partition_table/partition-table.bin` | 3,072 | `8ac55cab5b5a356b5d1b0fa1ca828edf1fa2ae0cebcff47f77ba44aad0238e57` |

核对命令（Windows / Git Bash）：

```bash
sha256sum evidence/week1_vps_backup/week13_flashable/*.bin \
          evidence/week1_vps_backup/week13_flashable/*/*.bin
```

## 怎么回滚

**方式一：用 `flash_args` 一次写全三分区（推荐）**

```powershell
# 在 ESP-IDF 环境里（idf.py 可用）
cd "D:\lesson\xiaolin\lesson-main (1)\lesson-main\evidence\week1_vps_backup\week13_flashable"
esptool --chip esp32s3 -p COM4 -b 460800 write_flash @flash_args
```

**方式二：直接重新编译第13–15周固件**

```powershell
cd "D:\lesson\xiaolin\lesson-main (1)\lesson-main\week13_14_15_edge_inference\esp32_firmware"
idf.py build
idf.py -p COM4 flash
```

> 只要 `week13_14_15_edge_inference/esp32_firmware/main/main.c` 没被改动，
> 方式二编出来的固件与这里备份的是**同一份源码**（`git log` 可核对）。
> 备份的意义在于：**留一份已验证能跑的二进制**，避免"编译环境坏了就回不去"。

## 为什么 `.bin` 不进 git

- 5.3 MB 的构建产物，每换一次就多 5 MB，仓库会迅速膨胀；
- 二进制无法 diff/审阅，进库对"可核验"没有帮助；
- **本文件（清单 + 哈希 + 烧录参数 + 回滚步骤）已入库**，
  只要二进制还在本机这个目录，就能按上表核验真伪、按上面步骤刷回去。

若换机器/清理了本地文件，按「方式二」用同一份源码重新编译即可，结果等价。

## 相关记录

- 直传改造与烧录全过程：`evidence/week1_vps/WEEK1_VPS_DIRECT_20261215.md`
- 该备份的用途在报告 §2.2「先备份再刷」一节