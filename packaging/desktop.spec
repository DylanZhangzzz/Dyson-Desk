# Build both entry points against one set of dynamically linked Qt libraries.
from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "panel.py"), str(root / "lamp_cli.py")],
    pathex=[str(root)],
    hiddenimports=[
        "bleak.backends.winrt.client",
        "bleak.backends.winrt.scanner",
        "bleak.backends.winrt.adapter",
        "win32timezone",
        "tzdata",
    ],
    excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore"],
)
pyz = PYZ(a.pure)
# This tray is a raster QWidget app. It never uses Qt Quick, OpenGL or external
# images. Keep the Windows platform, native style and ICO support.
def runtime_file(item):
    name = item[0].replace("\\", "/").lower()
    if name.endswith(("/opengl32sw.dll", "/qt6svg.dll")):
        return False
    if name.startswith("pyside6/plugins/"):
        return name.endswith(("/qwindows.dll", "/qoffscreen.dll", "/qico.dll", "/qmodernwindowsstyle.dll"))
    return not name.startswith("pyside6/translations/")


a.binaries = list(filter(runtime_file, a.binaries))
a.datas = list(filter(runtime_file, a.datas))
hooks = [entry for entry in a.scripts if entry[0] not in ("panel", "lamp_cli")]


def program(entry, name, console):
    script, = [item for item in a.scripts if item[0] == entry]
    return EXE(
        pyz, hooks + [script], [], exclude_binaries=True,
        name=name, console=console, upx=False,
        icon=str(Path(workpath).parent / "desk.ico"),
    )


gui = program("panel", "DysonDesk", False)
cli = program("lamp_cli", "dyson-desk-cli", True)
bundle = COLLECT(gui, cli, a.binaries, a.datas, name="DysonDesk", upx=False)
