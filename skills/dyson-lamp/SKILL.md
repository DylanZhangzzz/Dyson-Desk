---
name: dyson-lamp
description: Control a Dyson Solarcycle Morph desk light on the paired Windows PC. Use for lamp power, brightness, color temperature, status, sensors and daylight sync in English or Chinese. Also activate reading or gaming lighting when the user says they are about to read or play now, including “我要读会儿书”, “我要看书了”, “我要打游戏” and “开一局”. Exclude recommendations, quotes, hypothetical examples, future plans, game development and screen brightness.
---

# Dyson Desk

Run on the Windows PC paired with the lamp. For a clear lighting request or immediate reading or gaming intent, act directly. A cloud agent such as Dot must route the task to the connected PC using `$dyson-lamp`. If the PC is unavailable, explain that local access is required. Never claim success without a result.

## Run one command

Use PowerShell and replace `status` with the arguments below. The controller reads the lamp before adjusting it and reports the result.

```powershell
$skill = Get-Item -LiteralPath "$HOME\.agents\skills\dyson-lamp"
$folder = if ($skill.LinkType -eq 'Junction') { @($skill.Target)[0] } else { $skill.FullName }
$cli = Join-Path $folder '..\..\dyson-desk-cli.exe'
if (Test-Path -LiteralPath $cli) {
    & $cli status
} else {
    py -3.12 -I "$folder\scripts\control.py" status
}
```

| Intent | Arguments |
| --- | --- |
| Check power, brightness or color temperature · 灯亮着吗 | `status` |
| Switch on or off · 开灯 / 关灯 | `on` or `off` |
| More light · 调亮一点 / 太暗了 | `brighter` |
| Less light · 调暗一点 / 太亮了 | `dimmer` |
| Change by a specific amount | `brighter 50` or `dimmer 50` (1–900 lm, default 100 lm) |
| Set brightness or color temperature | `lumens 500` (100–1000 lm) or `kelvin 4000` (2700–6500 K) |
| Read or study now · 我要读会儿书 / 学习模式 | `reading` (built-in Study preset) |
| Play a game now · 我要打游戏 / 开一局 | `gaming` (250 lm, 3500 K) |
| Relax or do detailed work · 放松模式 / 精细照明 | `relax` or `precision` |
| Auto brightness, motion sensing or daylight sync · 自动亮度 / 人体感应 / 日光同步 | `auto on`, `motion on` or `daylight on`. Use `off` to disable. |

Recognize casual wording and speech transcription variants such as “我要读会书进”. Leave the lamp alone for quoted examples, future plans, questions about books or games, product recommendations and screen settings unless the user also asks to adjust the light. For a simulation, put `--dry-run` before the command and describe the result as a preview.

## Report the result

Reply briefly in the user's language. Check `ok` first. Use `state` for measured values. An empty `requested` means no change was sent. If `confirmed` is false, report that the command was sent but the target is still unconfirmed. A preset acknowledgement does not verify a specific brightness or color temperature.

After a timeout or failure, use `status` to check the lamp. Never repeat a relative change automatically. Automatic brightness can shift the reading. Manual adjustments may exit automatic mode. Preserve unrelated sensor preferences. If authorization expires, direct the user to the Dyson Desk tray panel. Never read or display credentials.
