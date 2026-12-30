# Windows release build

Build only from the reviewed public repository in a clean Windows 11 x64 environment. Use the official 64-bit Python 3.12 interpreter and the [NSIS 3.13 ZIP distribution](https://sourceforge.net/projects/nsis/files/NSIS%203/3.13/) with its `COPYING` file. Verify the archive against the checksum published by NSIS.

From the project root in PowerShell, adjust the NSIS path below.

```powershell
py -3.12 -m venv .build-env
$py = '.\.build-env\Scripts\python.exe'
& $py -m pip install --only-binary=:all: -r requirements.txt pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.11
& $py -m unittest discover -q
& $py packaging\build_windows.py --makensis 'C:\Tools\nsis-3.13\makensis.exe'
```

The build replaces the generated `dist\DysonDesk` folder. It freezes the GUI and CLI against a shared Python and Qt runtime, verifies the two license files downloaded from Qt's tagged source, collects wheel notices, and runs device-free smoke tests. It creates an unsigned installer, a portable ZIP and a checksum file under `dist`. Build tools and tests are excluded from the runtime.

Before publishing, verify a clean installation, the Start menu shortcut, command previews and uninstallation. Extract the ZIP to a second directory and run the same previews. Verify the staged files, third-party notices and [Qt source links](https://download.qt.io/archive/qt/6.12/6.12.1/) against the versions in the build. Never include a personal environment file, app code, device key or diagnostic log. Ensure the release tag matches the version in `build_windows.py`.

The packaged GUI supports `DysonDesk.exe --self-test`. It loads Qt, WinRT, TLS certificates and the sunrise calculator, renders an isolated sign-in panel and exits. It does not log in, read device credentials, pair a lamp or test actual Bluetooth operations.
