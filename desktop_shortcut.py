"""Windows 바탕화면에 현재 실행 중인 Local AI Studio 바로가기를 만든다."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def ensure_desktop_shortcut() -> bool:
    """포터블 앱의 첫 실행/매 실행 시 바로가기를 현재 실행 파일로 동기화한다."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False

    target = Path(sys.executable).resolve()
    if not target.is_file():
        return False

    script = r"""
$ErrorActionPreference = "Stop"
$target = $env:LAS_SHORTCUT_TARGET
$desktop = [Environment]::GetFolderPath("Desktop")
if ([string]::IsNullOrWhiteSpace($desktop) -or !(Test-Path $target -PathType Leaf)) {
    throw "바탕화면 경로 또는 실행 파일을 확인할 수 없습니다."
}
$linkPath = Join-Path $desktop "Local AI Studio.lnk"
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($linkPath)
$link.TargetPath = $target
$link.WorkingDirectory = Split-Path -Parent $target
$link.IconLocation = "$target,0"
$link.Description = "Local AI Studio"
$link.Save()
"""
    env = os.environ.copy()
    env["LAS_SHORTCUT_TARGET"] = str(target)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.run(
            [
                "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-Command", script,
            ],
            check=True,
            timeout=20,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False
