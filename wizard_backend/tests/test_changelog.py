"""One changelog for all apps: the copies must match changelog.json."""

from __future__ import annotations

import subprocess
import sys

from conftest import BACKEND_DIR

ROOT = BACKEND_DIR.parent


def test_generated_files_and_app_version_are_up_to_date():
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "sync_changelog.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_runtime_module_is_deployed():
    """deploy.ps1 uploads a fixed list; a missing file takes the server down."""
    script = (BACKEND_DIR / "deploy.ps1").read_text(encoding="utf-8", errors="replace")
    for module in BACKEND_DIR.glob("*.py"):
        assert f'"{module.name}"' in script, module.name
