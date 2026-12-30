# Dyson

Windows 11 桌面台灯控制工具，兼容 Dyson Solarcycle Morph CD06。提供中文系统托盘面板、蓝牙控制、命令行和可供本机 Agent 调用的 `dyson-lamp` 技能。

**独立社区项目，与 Dyson 无隶属、赞助或认证关系。** 产品名称仅用于说明兼容性。This is an unofficial Windows utility for the Dyson Solarcycle Morph desk light. It is not affiliated with or endorsed by Dyson.

## 功能

- 在 Windows 通知区域调节电源、亮度及色温，读取台灯返回的实际状态。
- 切换学习、放松、精细照明、人体感应、环境亮度和日光同步。可用功能取决于灯具固件。
- 按固定时间或本地日出时间安排开灯，可单独设置关灯时间。计划由电脑执行，需要保持电脑唤醒、用户登录和托盘程序运行。
- 用本地 Agent 执行「调暗一点」「我要读会儿书」「我要打游戏」等指令。阅读调用学习预设，游戏使用 250 流明和 3500 K 的自定义组合。

## 使用条件

本仓库提供源码，未随附账号、设备授权、应用认证值或安装包。首次连接依赖非官方云端集成。**新安装需要有权使用的应用认证值**，通过启动进程的 `DESK_LIGHT_API_AUTH_CODE` 环境变量提供。此项与用户密码、邮件验证码和设备密钥不同。未配置时，程序会在发起登录之前停止。仅有 MyDyson 账号无法直接完成此版本的首次配对。没有该配置仍可运行模拟命令和测试。

使用本人拥有或获授权的设备，先在 MyDyson 中绑定台灯。首次授权时在本机面板中输入邮箱、注册地区、邮件验证码和密码。登录流程使用 Dyson 服务，取得授权后通过本地蓝牙调灯。第三方接口可能变更。手机若占用连接，请先退出手机应用。

## 在 Windows 上运行

使用 Python 3.12，在仓库根目录打开 PowerShell。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe lamp_cli.py --dry-run gaming
.\.venv\Scripts\pythonw.exe panel.py
```

单击托盘图标可展开面板，右键可管理连接或退出。开启持续监控会占用蓝牙连接，手机可能暂时无法连接。

## Agent 技能

可选安装。只在受信任的本机 Agent 上启用。以下命令将技能目录链接到当前用户的技能目录，保留仓库和虚拟环境即可。已有同名技能时请先核对来源，命令不会替换它。

```powershell
$skills = Join-Path $HOME '.agents\skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
$dest = Join-Path $skills 'dyson-lamp'
if (Test-Path -LiteralPath $dest) { throw 'Skill already exists' }
New-Item -ItemType Junction -Path $dest -Target (Resolve-Path '.\skills\dyson-lamp').Path
py -3.12 -I "$dest\scripts\control.py" --dry-run reading
```

技能在表达当前读书或游戏意图时可自动调灯，包括开灯。仅希望手动操作时可跳过技能安装。需要运行本机命令的权限。云端 Agent 需另外连接到这台 Windows 电脑。

## 命令行与测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -q
.\.venv\Scripts\python.exe lamp_cli.py --dry-run dimmer
.\.venv\Scripts\python.exe lamp_cli.py status
```

模拟指令不连接设备。`status` 读取真灯，需已完成授权。调节命令示例见 [技能说明](skills/dyson-lamp/SKILL.md)。超时后先查看状态，避免重复调节。手动调整可能退出自动模式。

## 隐私与反馈

- 设备授权保存在当前 Windows 用户的凭据管理器中。计划和位置由本机 QSettings 保存。移除本机授权不会解除手机绑定。
- 开启监控后，事件和报告位于 `%LOCALAPPDATA%\DeskLightTray\monitor`，可反映作息。关闭监控不会自动清除历史。
- 请勿在代码、提交、Issue、截图或日志中附上真实邮箱、密码、验证码、序列号、坐标、令牌、密钥或完整网络响应。测试采用虚构账号与模拟设备。

## 第三方项目

蓝牙模块源自 [ha-dyson-lamps](https://github.com/alax/ha-dyson-lamps/tree/5d54159019890c4165e92fc372e57ce8a1ac73c6)，保留其 [MIT 许可](lamp_protocol/LICENSE)。台灯功能参考 [CD06 协议记录](https://github.com/rummeyer/homebridge-dyson-solarcycle-morph/blob/main/docs/PROTOCOL.md)。登录依赖 [libdyson-rest](https://pypi.org/project/libdyson-rest/)，界面使用 [Qt for Python](https://doc.qt.io/qtforpython-6/)。各依赖遵循各自许可。
