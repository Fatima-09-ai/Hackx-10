"""Vercel entry point for the backend: the Flask app as one Python function.

Vercel can only write to /tmp, so each copy of the function starts from the demo data
seeded by deploy_vercel.py (instance/) and loses its changes when Vercel stops it.
"""
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DATA = Path("/tmp/aquaguard")
if not (DATA / "aquaguard.db").exists():
    shutil.copytree(HERE / "instance", DATA, dirs_exist_ok=True)

os.environ.setdefault("AQUAGUARD_DATA", str(DATA))
os.environ.setdefault("AQUAGUARD_SECURE_COOKIES", "1")
os.environ.setdefault("AQUAGUARD_AGENT_SYNC", "1")          # no background threads here
os.environ.setdefault("AQUAGUARD_MAX_UPLOAD_MB", "4.5")     # Vercel's request size limit
os.environ.setdefault("AQUAGUARD_PUBLIC_HOST", "aquaguard-pakistan.vercel.app")  # the frontend
sys.path.insert(0, str(HERE))

from aquaguard import create_app  # noqa: E402

app = create_app()
