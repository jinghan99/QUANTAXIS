"""Compatibility entry for the unified Vue portal; pass the Nginx options."""
import runpy
from pathlib import Path

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parents[1] / 'run/start_portal.py'), run_name='__main__')
