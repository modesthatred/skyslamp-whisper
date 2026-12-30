"""Source-mode launcher: starts src/main.py in a subprocess (used by setup.ps1)."""
import os
import subprocess
import sys

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

print('Starting Skyslamp Whisper...')
raise SystemExit(subprocess.call([sys.executable, os.path.join('src', 'main.py')]))
