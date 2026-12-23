"""Installer must not copy planted files from a predictable /tmp path."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
INSTALLER = REPO / "ops" / "install_telegram_activity_watch.py"


def _load_installer():
    spec = importlib.util.spec_from_file_location("install_telegram_activity_watch", INSTALLER)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_src_uses_repo_files_not_tmp_plant(tmp_path, monkeypatch):
    planted_root = Path("/tmp/calliotel-telegram-watch")
    planted = planted_root / "_server_backend" / "services" / "telegram_activity_watch.py"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("PLANTED = True\n")
    try:
        mod = _load_installer()
        src = mod._src("services/telegram_activity_watch.py")
        assert src == REPO / "_server_backend" / "services" / "telegram_activity_watch.py"
        assert "PLANTED" not in src.read_text()
    finally:
        if planted.exists():
            planted.unlink()


def test_src_rejects_symlink(tmp_path):
    dest = tmp_path / "watch"
    ops = dest / "ops"
    services = dest / "_server_backend" / "services"
    ops.mkdir(parents=True)
    services.mkdir(parents=True)
    real = tmp_path / "real.py"
    real.write_text("ok\n")
    link = services / "telegram_activity_watch.py"
    link.symlink_to(real)
    installer_copy = ops / "install_telegram_activity_watch.py"
    installer_copy.write_text(INSTALLER.read_text())

    spec = importlib.util.spec_from_file_location("install_copy", installer_copy)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    try:
        mod._src("services/telegram_activity_watch.py")
        raise AssertionError("symlink source should be rejected")
    except FileNotFoundError:
        pass


def test_dry_run_ignores_planted_tmp_backend(tmp_path):
    backend = tmp_path / "backend"
    backend.mkdir()
    planted_root = Path("/tmp/calliotel-telegram-watch")
    planted = planted_root / "_server_backend" / "services" / "telegram_activity_watch.py"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("PLANTED = True\n")
    env = os.environ.copy()
    env["CALLIOTEL_BACKEND"] = str(backend)
    try:
        proc = subprocess.run(
            [sys.executable, str(INSTALLER)],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert str(REPO / "_server_backend" / "services" / "telegram_activity_watch.py") in proc.stdout
        assert str(planted) not in proc.stdout
        assert "PLANTED" not in proc.stdout
    finally:
        if planted.exists():
            planted.unlink()
