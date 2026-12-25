"""Deploy the online demo to Vercel's free Hobby plan (no card) as two projects:

    python deploy_vercel.py            both, backend first
    python deploy_vercel.py backend
    python deploy_vercel.py frontend

backend   aquaguard-pakistan-api: the Flask app as one Python function (backend/ plus aquaguard/),
          built in build/backend with a freshly seeded demo database. The new demo passwords
          go to instance/online_demo_accounts.txt and are never printed.
frontend  aquaguard-pakistan: this folder's vercel.json. Vercel serves aquaguard/static and
          forwards every other request to the backend.

Run `npx vercel login` once first. Vercel keeps no data between runs of the function: each
copy starts from the seeded demo and loses its changes when Vercel stops it.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / "build" / "backend"
ACCOUNTS = ROOT / "instance" / "online_demo_accounts.txt"


def vercel(*args, cwd):
    npx = "npx.cmd" if os.name == "nt" else "npx"
    subprocess.run([npx, "--yes", "vercel", *args], cwd=cwd, check=True)


def backend():
    STAGE.mkdir(parents=True, exist_ok=True)
    for item in STAGE.iterdir():            # keep only the project link from last time
        if item.name != ".vercel":
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    shutil.copytree(ROOT / "backend", STAGE, dirs_exist_ok=True)
    shutil.copytree(ROOT / "aquaguard", STAGE / "aquaguard",
                    ignore=shutil.ignore_patterns("__pycache__"))

    data = STAGE / "instance"
    env = {k: v for k, v in os.environ.items() if k != "AQUAGUARD_DEMO_PASSWORD"}
    env["AQUAGUARD_DATA"] = str(data)
    # The seed prints the new passwords: keep them off the screen.
    subprocess.run([sys.executable, "seed.py"], cwd=ROOT, env=env, check=True,
                   stdout=subprocess.DEVNULL)
    ACCOUNTS.parent.mkdir(exist_ok=True)
    os.replace(data / "demo_accounts.txt", ACCOUNTS)
    print(f"Demo accounts for this deployment saved to {ACCOUNTS}")

    if not (STAGE / ".vercel").exists():
        vercel("link", "--yes", "--project", "aquaguard-pakistan-api", cwd=STAGE)
    vercel("deploy", "--prod", "--yes", cwd=STAGE)


def frontend():
    if not (ROOT / ".vercel").exists():
        vercel("link", "--yes", "--project", "aquaguard-pakistan", cwd=ROOT)
    vercel("deploy", "--prod", "--yes", cwd=ROOT)


if __name__ == "__main__":
    which = sys.argv[1:] or ["backend", "frontend"]
    for name in which:
        {"backend": backend, "frontend": frontend}[name]()
