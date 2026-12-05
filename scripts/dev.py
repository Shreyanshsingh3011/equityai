"""Start the local API and web development server; Ctrl+C stops both."""

import os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass
node = os.getenv("ALPHA_NODE_EXECUTABLE") or shutil.which("node")
next_cli = ROOT / "node_modules/next/dist/bin/next"
if not node or not next_cli.exists():
    raise SystemExit("Install Node.js 24 and run pnpm install in the repository first.")
env = os.environ.copy()
env["PYTHONPATH"] = str(ROOT / "apps/api") + os.pathsep + env.get("PYTHONPATH", "")
env["NEXT_TELEMETRY_DISABLED"] = "1"
sys.path.insert(0, str(ROOT / "apps/api"))
from alpha.store import initialize

initialize()
flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
children = []
try:
    children.append(
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "alpha.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
            ],
            cwd=ROOT,
            env=env,
            creationflags=flags,
        )
    )
    children.append(
        subprocess.Popen(
            [sys.executable, str(ROOT / "apps/worker/worker.py")],
            cwd=ROOT,
            env=env,
            creationflags=flags,
        )
    )
    children.append(
        subprocess.Popen(
            [node, str(next_cli), "dev", "--hostname", "127.0.0.1"],
            cwd=ROOT / "apps/web",
            env=env,
            creationflags=flags,
        )
    )
    print(
        "EquityAI: http://127.0.0.1:3000 | API: http://127.0.0.1:8000/api/docs",
        flush=True,
    )
    while all(c.poll() is None for c in children):
        time.sleep(0.5)
except KeyboardInterrupt:
    pass
finally:
    for child in children:
        if child.poll() is None:
            child.terminate()
    for child in children:
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
