# 各组自助发布使用说明

账号由管理员单独分发，不要分享其他组的密码。

## 登录上传

使用 WinSCP 或 FileZilla，选择 **SFTP**（不是 FTP）：

- 主机：123.58.43.162
- 端口：22
- 用户名：管理员发给你的姓名拼音账号（例如 liyuxin）
- 密码：管理员发给你的随机密码

首次连接应核对 SSH 主机指纹。账号只能使用 SFTP，不能获得服务器终端或 Docker 管理权限。

登录后目录：

- `/workspace/app/`：程序及依赖，只能在本地准备，运行时只读。
- `/workspace/data/`：数据库及需要持久化的小文件；程序内路径是 `/data`。
- `/workspace/control/`：发布配置。
- `/status/status.json`：平台发布结果、容器运行状态。
- `/status/runtime.log`：最近的程序日志。

每组 app、data、control 合计在 256 MiB 独立文件系统内，文件系统元数据也计入容量。满后无法继续写入，需先清理本组文件。禁止长期存放大量图片、视频或录音。

## 第一次发布

每组已放一个无外部依赖的 Python 示例 `app/server.py`。

把 `/workspace/control/deploy.example.json` 下载到电脑，命名为 `deploy.json`，上传回 `/workspace/control/`：

```json
{"action":"start","runtime":"python","entry":"server.py"}
```

平台约每 20 秒处理一次。随后查看 `/status/`，网页访问：

`http://123.58.43.162/groups/你的账号/`

浏览器提示账号密码时，使用本组账号密码。HTTP 暂未加密，当前仅试运行，不放敏感数据；SFTP 上传是加密连接。

## 上传自己的程序

程序必须监听 `0.0.0.0:8000`，不能只监听 127.0.0.1。平台会设置 `PORT=8000`。

| 类型 | 发布配置 runtime | 入口示例 | 环境 |
| --- | --- | --- | --- |
| Node.js | node | server.js | Node 22，Linux Debian |
| Python | python | server.py | Python 3.12，Linux Debian |
| Java | java | app.jar | Java 21 JRE，Linux Ubuntu |

entry 只能是 app 目录下的单个文件名，不接受目录、命令或命令参数。

- Node.js：上传程序与准备好的依赖。原生模块必须适配 Linux x86_64，Windows 的 node_modules 不能直接使用。纯静态站也需要配一个 HTTP 服务入口。
- Python：脚本不需要预编译；第三方依赖需要在本地准备为适配 Linux/Python 3.12 的随包依赖，不会在服务器执行 pip install。
- Java：上传包含依赖的可运行 JAR；服务器不提供 Maven、Gradle、javac。JVM 初始堆内存会按容器内存限制约束，大型框架可能超过配额。
- 当前只提供这三种运行环境。其他语言可后续申请，不能上传任意 Docker 镜像或自行选择系统镜像。

前端部署在 `/groups/你的拼音账号/` 子路径。资源和 API 使用相对路径，不能直接写 `/api/...` 指向服务器根；框架路由需配置相应 base。服务收到的路径已去掉 `/groups/你的拼音账号/` 前缀。

每组初始内存 384 MiB，CPU 上限 0.25 核，最多 64 个进程/线程，临时内存盘 32 MiB。超限可能导致程序被终止。当前网络只允许平台转发进入本组应用，应用不能主动访问外网或其他组；外部 AI 服务调用先申请开放。

## 更新和停止

更新前先把 deploy.json 的 action 改为 stop 并上传，查看状态停止。上传新文件后，将 action 改回 start 并再次上传。不要在程序正在运行时逐个覆盖大量代码文件。

即使配置内容相同，重新上传 deploy.json 也会触发重新发布；每组启动至少间隔 60 秒。最好在本地写完整 JSON，用 SFTP 临时文件上传后重命名为 deploy.json，避免平台读到半个文件。

```json
{"action":"stop","runtime":"python","entry":"server.py"}
```

发布只替换运行程序，不自动清空 `/data`。自行备份自己的数据，试运行平台不承诺自动备份和高可用。

## ESP32 接入

每组自己实现和部署设备 API，然后把本组访问地址、认证方式写入自己的固件。仅有账号不会自动接入 ESP32。

所有本组网页/API都经过组认证，设备 HTTP 请求也需要携带本组 Basic 认证，或另行申请独立设备凭据。试运行 HTTP 不提供传输加密，不在 URL 中放密码；正式使用需 HTTPS。固件内凭据不要提交公开仓库。设备数据的 device_id 仍需要在本组应用中校验。

原有教师设备 709C 与当前独立 /esp32/ 控制台继续运行，不自动迁移进 group01。


## 姓名账号更新

现已使用21个个人拼音账号，覃红妍为 qinhongyan。网站入口例如 http://123.58.43.162/groups/liyuxin/ 。原group01等仅为服务器内部编号，不能再作为登录名。SFTP内目录不变。
