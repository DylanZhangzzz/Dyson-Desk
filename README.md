# Dyson Desk

Control a **Dyson Solarcycle Morph desk light (CD06)** from the Windows 11 system tray, PowerShell, or a local AI agent. The desktop interface is in **Simplified Chinese**. The optional agent skill understands English and Chinese.

Dyson Desk is an independent community project. Dyson does not sponsor or endorse it.

> [!IMPORTANT]
> **First-time setup requires an application authorization code.** This source distribution does not include one. A MyDyson account alone is insufficient for pairing. You can run the tests and preview commands without an account, a code, or a lamp.

## Try it without a lamp

From the repository root, run these commands in PowerShell with Python 3.12 installed.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe lamp_cli.py --dry-run gaming
```

The preview uses simulated readings and returns the proposed settings. It never contacts the light.

```json
{"ok": true, "dry_run": true, "action": "gaming", "requested": {"lumens": 250, "kelvin": 3500}}
```

## Connect your light

1. Register your light in MyDyson. Enable Bluetooth on the PC and keep the light powered and nearby.
2. If you have an application code you are authorized to use, make it available to the launch process through `DESK_LIGHT_API_AUTH_CODE`. Keep your password, email verification code and device key out of this variable. Without the application code, the app stops before sending a sign-in request.
3. Run `.\.venv\Scripts\pythonw.exe panel.py`. Click the tray icon, enter your MyDyson email and two-letter account region, then select **发送邮箱验证码** (Send verification code).
4. Enter the emailed code and your account password in their respective fields. Choose **验证并连接台灯** (Verify and connect), then select your light if prompted.

Initial authorization uses an unofficial integration with Dyson's cloud service. Once authorized, the PC controls the lamp over Bluetooth LE. If the phone holds the connection, close MyDyson and select **刷新** (Refresh) on the PC.

## Use the Chinese interface

| Panel label | What it does |
| --- | --- |
| 电源 · 刷新 | Switch the lamp on or off, or read its current settings. |
| 亮度 · 色温 · 应用调节 | Move the brightness and color temperature sliders, then apply the changes. Manual changes may exit automatic mode. |
| 学习 · 放松 · 精细 | Select the lamp's Study, Relax or Precision preset. |
| 自动亮度 · 人体感应 · 日光同步 | Adjust brightness for ambient light, react to motion, or follow the daylight cycle. Availability depends on firmware. |
| 每日计划 · 保存计划 | Set a fixed or sunrise-relative start time, add an optional switch-off time, and save the schedule. |
| 移除本机授权 | Clear the local authorization and schedule. The phone remains paired. |

The PC calculates sunrise locally. For schedules to run, keep the computer awake, stay signed in and leave the tray app running.

Right-click the tray icon to manage the connection. **持续监控异常关灯** tracks unexpected shutoffs and can keep the lamp busy. Choose **立即断开蓝牙** to release the connection for your phone.

## Use a local agent

The optional [dyson-lamp skill](skills/dyson-lamp/SKILL.md) lets a trusted agent run commands on this PC. Reading and gaming requests can turn the lamp on even when you do not explicitly mention the light.

| English | 中文 | Action |
| --- | --- | --- |
| “Dim the lamp a little.” | 把灯调暗一点 | Lower brightness by 100 lm, down to 100 lm. |
| “I'm going to read now.” | 我要读会儿书 | Activate the built-in Study preset. |
| “Time to play a game.” | 我要打游戏了 | Set the light to 250 lm and 3500 K. |
| “Is the lamp on?” | 灯开着吗？ | Read the current state without changing it. |

Run this once from the repository root. It creates a Windows directory junction to the skill. Keep the checkout and its virtual environment in place. If another skill already uses this name, the command stops.

```powershell
$skills = Join-Path $HOME '.agents\skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
$dest = Join-Path $skills 'dyson-lamp'
if (Test-Path -LiteralPath $dest) { throw 'Skill already exists' }
New-Item -ItemType Junction -Path $dest -Target (Resolve-Path '.\skills\dyson-lamp').Path
py -3.12 -I "$dest\scripts\control.py" --dry-run reading
```

Cloud agents need separate permission to run local tasks on the connected PC. Skip the skill installation if you prefer manual control.

## CLI and tests

```powershell
# Run the test suite and simulate a brightness change.
.\.venv\Scripts\python.exe -m unittest discover -q
.\.venv\Scripts\python.exe lamp_cli.py --dry-run dimmer

# Read the paired lamp over Bluetooth.
.\.venv\Scripts\python.exe lamp_cli.py status
```

The CLI shares the tray app's connection when available and connects directly otherwise. Check `state` for actual readings. If a command times out, check `status` before trying another adjustment.

## Privacy

Windows Credential Manager stores the device authorization for the current user. Local settings hold the schedule and location. Monitoring records timestamps and lamp activity under `%LOCALAPPDATA%\DeskLightTray\monitor`. Disabling monitoring leaves those files in place.

Before sharing an issue, screenshot or log, remove personal details, device identifiers, locations, verification codes, credentials and raw network responses. The tests use fictional accounts and simulated devices.

## Credits

The Bluetooth module comes from [ha-dyson-lamps](https://github.com/alax/ha-dyson-lamps/tree/5d54159019890c4165e92fc372e57ce8a1ac73c6) and retains its [MIT license](lamp_protocol/LICENSE). The [CD06 protocol notes](https://github.com/rummeyer/homebridge-dyson-solarcycle-morph/blob/main/docs/PROTOCOL.md) informed the lighting controls. The app uses [libdyson-rest](https://pypi.org/project/libdyson-rest/) for sign-in and [Qt for Python](https://doc.qt.io/qtforpython-6/) for the interface. Each dependency retains its own license.
