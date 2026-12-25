"""Backend for the online demo on PythonAnywhere's free plan (no card). Data is kept.

In a PythonAnywhere Bash console:

    git clone -b deploy https://github.com/Fatima-09-ai/Hackx-10.git
    cd Hackx-10
    python3.12 pythonanywhere_app.py

That installs the packages, seeds the demo data (demo passwords are printed and saved in
instance/demo_accounts.txt) and prints the three lines for the web app's WSGI file, which
imports `application` from here. The Vercel frontend (vercel.json) forwards to this app.
To update later: `git pull` in the Hackx-10 folder, then Reload on the Web tab (the database is
upgraded on start, after a backup in instance/backups). New demo data, add-only:
`python3.12 pythonanywhere_app.py seed`.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETTINGS = {
    "AQUAGUARD_AGENT_SYNC": "1",             # web apps here don't run background threads
    "AQUAGUARD_SQLITE_JOURNAL": "DELETE",    # the disk is a network disk: no WAL
    "AQUAGUARD_SECURE_COOKIES": "1",
    "AQUAGUARD_PUBLIC_HOST": "aquaguard-pakistan.vercel.app",   # the Vercel frontend
    # Vercel's proxy forwards bigger requests (5 MB tested), but phones on slow links upload a
    # shrunk copy far faster. Photos over the limit lose their date/GPS clues for reviewers.
    "AQUAGUARD_MAX_UPLOAD_MB": "4.5",
}
for key, value in SETTINGS.items():
    os.environ.setdefault(key, value)


def setup():
    import getpass
    import subprocess
    py = sys.executable
    subprocess.run([py, "-m", "pip", "install", "--user", "--no-cache-dir",
                    "-r", str(HERE / "backend" / "requirements.txt")], check=True)
    subprocess.run([py, "seed.py"], cwd=HERE, check=True)
    print(f"""
------------------------------------------------------------------
Packages and demo data are ready. On the Web tab, open the WSGI configuration file,
delete everything in it, paste these three lines, save, and press Reload:

import sys
sys.path.insert(0, "{HERE}")
from pythonanywhere_app import application

Backend address: https://{getpass.getuser()}.pythonanywhere.com
------------------------------------------------------------------""")


def seed():
    """Add any missing demo data (add-only) with this host's settings (no WAL journal)."""
    import subprocess
    subprocess.run([sys.executable, "seed.py"], cwd=HERE, check=True)


if __name__ == "__main__":
    seed() if sys.argv[1:] == ["seed"] else setup()
else:
    sys.path.insert(0, str(HERE))
    from aquaguard import create_app

    application = create_app()
