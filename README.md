# score_client 勾连器

把「现成的 `score_client.py`」当模块加载，复用它自己的服务器地址与协议，用任意「姓名 + 分数」调用提交函数；并带**连接级网络监测**（`netstat` 快照 diff，普通权限），用来验证数据到底有没有真的发出去。

## 下载

- **Cloudflare Pages**：<https://score-client-gui.pages.dev>
- **GitHub 备用**：[score-client-gui.zip](https://github.com/w32394045-dotcom/score-client-gui/releases/latest/download/score-client-gui.zip)

## 文件

| 文件 | 说明 |
|---|---|
| `score_client_gui.py` | 主程序（单文件，仅需 Python 3.6+ 标准库 tkinter） |
| `启动-勾连器.bat` | 双击启动；自动查找可用的 Python |
| `score-client-gui.zip` | 上述文件 + 使用说明的打包 |

## 用法

1. 解压，双击 `启动-勾连器.bat`。
2. 顶部填 `score_client.py` 的路径（文件或文件夹），点「加载模块」。
3. 选「单次 / 批量 / 压测」，填姓名与分数，点「开始提交」。
4. 确认是否真的发出：点「网络监测」→「开始监测」，或勾选「提交时监测」。出现 `ESTABLISHED / TIME_WAIT` 的新连接即说明数据已发出且对方有响应；全程不需要管理员。

手头没有模块时可勾选「模拟模式」先试通界面与流程；勾选「只打印不提交」则只显示将要发起的调用。

## 声明

仅用于**自有服务器 / 已授权环境**的链路测试与安全自查，请勿用于伪造真实成绩或其他未经授权的用途。

## 集成模式（v1.1 新增）

勾选「集成模式（子进程直跑，不 import）」后，程序不 import 目标文件，
而是直接以 `python score_client.py 姓名 分数` 跑它的命令行模式，读取它 stdout 的 JSON 结果。
目标进程崩溃/挂死都不影响本程序，结果和原程序退出时完全一致。
集成模式下网络监测会自动切到「包含所有进程」，因为子进程的连接不属于本程序进程。
