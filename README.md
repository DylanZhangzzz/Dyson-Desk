<h1 align="center">Dyson Desk</h1>

<p align="center">
  Control your <strong>Dyson Solarcycle Morph (CD06)</strong> from the Windows 11 system tray.<br>
  Adjust the light over Bluetooth LE, schedule a sunrise wake-up, or ask a local AI agent.
</p>

<p align="center">
  <a href="https://github.com/DylanZhangzzz/Dyson-Desk/releases/latest/download/Dyson-Desk-Setup-x64.exe"><strong>Download for Windows x64</strong></a> &nbsp;·&nbsp;
  <a href="#install-on-windows">Installation</a> &nbsp;·&nbsp;
  <a href="#connect-your-light">Connect your light</a> &nbsp;·&nbsp;
  <a href="#use-a-local-agent">Agent skill</a> &nbsp;·&nbsp;
  <a href="LICENSE">MIT license</a>
</p>

<p align="center">
  <a href="docs/screenshots/control-panel.png"><img src="docs/screenshots/control-panel.png" width="45%" alt="Dyson Desk control panel showing brightness at 420 lm, color temperature at 3600 K, presets and sensor switches"></a>
  &nbsp;&nbsp;
  <a href="docs/screenshots/daily-schedule.png"><img src="docs/screenshots/daily-schedule.png" width="45%" alt="Daily schedule showing a sunrise wake-up in London and a scheduled shutoff at 23:00"></a>
</p>

<p align="center"><sub>Control panel and daily schedule with demo settings. Select either image for a full-size view.</sub></p>

Dyson Desk is an independent community project. Dyson does not sponsor or endorse it. The interface supports English and Simplified Chinese.

> [!IMPORTANT]
> **First pairing requires a separate app authorization code.** The downloads do not include one. A MyDyson account and email verification code alone are insufficient. If you lack an authorized app code, you can launch the interface and preview commands, but you cannot pair a new lamp.

## Install on Windows

Both Windows 11 x64 downloads include Python, the desktop app, the command-line tool and the optional agent skill.

| Download | How to run |
| --- | --- |
| [Setup EXE](https://github.com/DylanZhangzzz/Dyson-Desk/releases/latest/download/Dyson-Desk-Setup-x64.exe) | Install for your Windows account and open **Dyson Desk** from the Start menu. |
| [Portable ZIP](https://github.com/DylanZhangzzz/Dyson-Desk/releases/latest/download/Dyson-Desk-Portable-x64.zip) | Extract the entire folder, then open **DysonDesk.exe**. Keep the `_internal` folder beside it. |

The builds are unsigned. Windows may display an unknown publisher warning. Check the [release checksums](https://github.com/DylanZhangzzz/Dyson-Desk/releases/latest/download/SHA256SUMS.txt) with PowerShell's `Get-FileHash` before running the download.

Right-click the tray icon and choose **Quit** before upgrading or uninstalling. To clear the local pairing and schedule, select **Remove access** before uninstalling. Uninstalling leaves local preferences, authorization and monitoring history in place.

## Try it without a lamp

After installation, run this in PowerShell. For the portable edition, run `.\dyson-desk-cli.exe --dry-run gaming` from the extracted folder.

```powershell
& "$env:LOCALAPPDATA\Programs\Dyson Desk\dyson-desk-cli.exe" --dry-run gaming
```

To run from source instead, use PowerShell and Python 3.12 in the repository root.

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
2. Open **Dyson Desk**. For a source checkout, run `.\.venv\Scripts\pythonw.exe panel.py`. Click the tray icon and enter your MyDyson email and two-letter account region.
3. Enter an app authorization code you are authorized to use, then select **Send verification code**. This field is hidden if the launch process already has `DESK_LIGHT_API_AUTH_CODE` set. Never put your password, email verification code or device key in the app authorization field.
4. Enter the emailed code and your account password in their respective fields. Choose **Verify and connect**, then select your light if prompted.

Initial authorization uses an unofficial integration with Dyson's cloud service. Once authorized, the PC controls the lamp over Bluetooth LE. If the phone holds the connection, close MyDyson and select **Refresh** on the PC.

## Change the interface language

Click the language button in the upper-right corner of the sign-in or control panel. You can also right-click the tray icon and open **Language** to choose English or Simplified Chinese. The interface updates immediately and remembers your choice for the next launch.

## Control the lamp

| Panel label | What it does |
| --- | --- |
| Turn on / Turn off | Switch the lamp on or off. Select **Refresh** to check its current settings. |
| Brightness and Color temperature | Move either slider, then select **Apply**. Manual changes may exit automatic mode. |
| Study, Relax, Precision | Select a built-in preset. |
| Auto brightness, Motion sensing, Daylight sync | Adjust brightness for ambient light, react to motion, or follow the daylight cycle. Availability depends on firmware. |
| Daily schedule | Choose **Fixed time** or **At sunrise**, add an optional shutoff time, then select **Save schedule**. |
| Remove access | Clear the local authorization and schedule. The phone remains paired. |

The PC calculates sunrise locally. For schedules to run, keep the computer awake, stay signed in and leave the tray app running.

Right-click the tray icon to manage the connection. **Monitor unexpected shutoffs** keeps the Bluetooth connection open. Choose **Disconnect Bluetooth** to release the connection for your phone.

## Use a local agent

The optional [dyson-lamp skill](skills/dyson-lamp/SKILL.md) lets a trusted agent run commands on this PC. Reading and gaming requests can turn the lamp on even when you do not explicitly mention the light.

| Try saying | Action |
| --- | --- |
| “Dim the lamp a little.” | Lower brightness by 100 lm, down to 100 lm. |
| “I'm going to read now.” | Activate the built-in Study preset. |
| “Time to play a game.” | Set the light to 250 lm and 3500 K. |
| “Is the lamp on?” | Read the current state without changing it. |

Run this once in PowerShell. For a portable or source checkout, open PowerShell in its root and replace the first line with `$root = $PWD.Path`. The junction points to that copy of the skill. Keep it in place. The command stops if another skill already uses the name.

```powershell
$root = Join-Path $env:LOCALAPPDATA 'Programs\Dyson Desk'
$skills = Join-Path $HOME '.agents\skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
$dest = Join-Path $skills 'dyson-lamp'
if (Test-Path -LiteralPath $dest) { throw 'Skill already exists' }
$target = Resolve-Path -LiteralPath (Join-Path $root 'skills\dyson-lamp') -ErrorAction Stop
New-Item -ItemType Junction -Path $dest -Target $target.Path
```

Cloud agents need separate permission to run local tasks on the connected PC. Skip the skill installation if you prefer manual control.

## CLI and tests

In a packaged build, run `.\dyson-desk-cli.exe status` from the app folder. The installer uses `%LOCALAPPDATA%\Programs\Dyson Desk`. To run tests or [build a Windows package](packaging/README.md), use the source checkout.

```powershell
# Run the test suite and simulate a brightness change.
.\.venv\Scripts\python.exe -m unittest discover -q
.\.venv\Scripts\python.exe lamp_cli.py --dry-run dimmer

# Read the paired lamp over Bluetooth.
.\.venv\Scripts\python.exe lamp_cli.py status
```

The CLI shares the tray app's connection when available and connects directly otherwise. Check `state` for actual readings. If a command times out, check `status` before trying another adjustment.

## Privacy

Windows Credential Manager stores the device authorization for the current user. Local settings hold the schedule and location. Monitoring records timestamps and lamp activity under `%LOCALAPPDATA%\DeskLightTray\monitor`. Reports keep the language in use when the event occurred. Disabling monitoring leaves those files in place.

Before sharing an issue, screenshot or log, remove personal details, device identifiers, locations, verification codes, credentials and raw network responses. The tests use fictional accounts and simulated devices.

## License

Dyson Desk is available under the [MIT License](LICENSE). You can use, modify and redistribute the project's original code, including in commercial software, as long as you keep the copyright and permission notices with copies or substantial portions of the code.

## Credits

The Bluetooth module comes from [ha-dyson-lamps](https://github.com/alax/ha-dyson-lamps/tree/5d54159019890c4165e92fc372e57ce8a1ac73c6) and retains its [MIT license](lamp_protocol/LICENSE). The [CD06 protocol notes](https://github.com/rummeyer/homebridge-dyson-solarcycle-morph/blob/main/docs/PROTOCOL.md) informed the lighting controls. The app uses [libdyson-rest](https://pypi.org/project/libdyson-rest/) for sign-in and [Qt for Python](https://doc.qt.io/qtforpython-6/) for the interface. Each dependency retains its own license.
