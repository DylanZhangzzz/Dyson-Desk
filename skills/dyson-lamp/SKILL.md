---
name: dyson-lamp
description: 在用户的 Windows 电脑上直接用蓝牙控制戴森 Dyson Solarcycle Morph 桌灯。适用于开关灯、灯调亮或调暗、亮一点、暗一点、调色温、灯光状态、感应和日光同步。用户说“我要读会儿书”“我要看书了”或“我要打游戏”“开一局”也应直接进入对应灯光模式，即使没有提到灯。Use for desk light commands and immediate reading or gaming intent. Exclude unrelated requests for recommendations, quoted examples, future plans, game development and screen brightness.
---

# Dyson 台灯

只在已连接的这台 Windows 电脑上执行。用户明确调灯或直接表示自己现在要读书、打游戏时，立即调用。无需用户打开面板、手动点按钮或再确认。Dot 若在云端，将原意交给已连接电脑上的本地任务，指定 `$dyson-lamp`。没有本机访问时说明需要连接电脑，不能声称已执行。

在 PowerShell 运行下列命令，将最后的 `status` 替换成对应参数。无须先查询再调节，程序会读取实时状态并回读结果。

```powershell
python -I "$HOME\.agents\skills\dyson-lamp\scripts\control.py" status
```

| 用户当前的意思 | 参数 |
| --- | --- |
| 状态、灯亮着吗、色温多少 | `status` |
| 开灯、关灯 | `on`、`off` |
| 把灯调亮、再亮一点、太暗了 | `brighter` |
| 把灯调暗、暗一点、太亮了 | `dimmer` |
| 指定增减流明 | `brighter 50` 或 `dimmer 50`，步长 1–900，默认 100 lm |
| 设为某个亮度或色温 | `lumens 500`（100–1000 lm）或 `kelvin 4000`（2700–6500 K） |
| 我要读会书、看书、开始阅读、读书模式、学习模式 | `reading`，使用内置学习预设 |
| 我要打游戏、开一局、游戏模式 | `gaming`，自定义目标 250 lm 和 3500 K |
| 放松、精细照明 | `relax`、`precision` |
| 自动亮度、人体感应、日光同步 | `auto on`、`motion on`、`daylight on`，关闭用 `off` 替换 `on` |

区分实际意图与引用、假设或要求推荐书籍、开发游戏、调屏幕亮度等话题。独立说“我要读会书进”等口语或语音识别变体也算当前意图。如果整句话是在问问题或要推荐键盘、书等产品，只回答问题，除非还明确要求调灯。用户要求测试且不要改灯时，在指令前加入 `--dry-run`，仅模拟。

按命令返回的 JSON 简短回复。以 `state` 为实际读数，`requested` 为空表示未写入。若 `confirmed` 为 false，说明指令已发出但尚未确认目标。亮度会随自动模式变化，手动调节可能退出自动模式。不要擅自改变感应和其他偏好。失败或超时不要重发相对指令，可用 `status` 核实。授权失效时引导用户打开Desk Light 托盘面板。不要读取或展示凭据。
