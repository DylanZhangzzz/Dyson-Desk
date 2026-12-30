"""Launch the installed Solarcycle controller independently of the working directory."""

import subprocess
import sys
from pathlib import Path


def main():
    project = Path(__file__).resolve().parents[3]
    python = project / ".venv" / "Scripts" / "python.exe"
    entry = project / "lamp_cli.py"
    if not python.is_file() or not entry.is_file():
        print(
            '{"ok":false,"error":"Dyson control must run on the configured Windows PC."}'
        )
        return 1
    return subprocess.run(
        [str(python), "-E", "-s", str(entry), *sys.argv[1:]], cwd=project, check=False
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
