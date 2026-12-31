# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2", "psutil==7.2.2; sys_platform == 'win32'"]
# ///
"""Start a single Oasis iroh CLI without inheriting HTTP or SOCKS proxies."""
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_access import clear_proxy

TOOLS = {"idle": "wan_idle.py", "pose": "wan_probe.py", "direct": "wan_direct.py"}


def launch(args):
    if not args or args[0] not in TOOLS:
        raise ValueError("expected idle, pose or direct")
    env = os.environ.copy()
    clear_proxy(env)
    command = [sys.executable, "-IB", str(HERE / TOOLS[args[0]]), *args[1:]]
    return subprocess.run(command, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(launch(sys.argv[1:]))
