"""웹 UI 버전의 앱 내 업데이트 (Qt 없이). data/ 폴더는 건드리지 않는다."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

from engine_core import APP_ROOT, TEMP_DIR

LATEST_URL = "https://api.github.com/repos/ukbgotdyhoibtuito/las-desktop/releases/latest"
ASSET_NAME = "Local-AI-Studio-WebUI-Preview-Windows-x64.zip"
EXE_NAME = "Local AI Studio Web.exe"
UPDATE_DIR = TEMP_DIR / "update"

APPLY_SCRIPT = r"""param([int]$AppPid, [string]$Source, [string]$Target)
Wait-Process -Id $AppPid -Timeout 90 -ErrorAction SilentlyContinue
if (Get-Process -Id $AppPid -ErrorAction SilentlyContinue) { exit 1 }
Start-Sleep -Seconds 1
foreach ($dir in "_internal", "runtime") {
  if (Test-Path (Join-Path $Source $dir)) {
    robocopy (Join-Path $Source $dir) (Join-Path $Target $dir) /MIR /R:5 /W:1
    if ($LASTEXITCODE -ge 8) { $failed = $true }
  }
}
robocopy $Source $Target /E /R:5 /W:1 /XD (Join-Path $Source "data") (Join-Path $Source "_internal") (Join-Path $Source "runtime")
if ($LASTEXITCODE -ge 8) { $failed = $true }
if ($failed) {
  Add-Type -AssemblyName System.Windows.Forms
  [System.Windows.Forms.MessageBox]::Show("업데이트에 실패했습니다. 최신 ZIP을 직접 받아 덮어써 주세요.") | Out-Null
  exit 1
}
Start-Process (Join-Path $Target "Local AI Studio Web.exe")
Remove-Item $Source -Recurse -Force -ErrorAction SilentlyContinue
"""


def can_update() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def current_build() -> int:
    try:
        return int((APP_ROOT / "build.txt").read_text(encoding="utf-8-sig").strip())
    except (OSError, ValueError):
        return 0


def _open(url: str):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop"}), timeout=60)


def latest_release() -> dict:
    with _open(LATEST_URL) as response:
        payload = json.loads(response.read().decode("utf-8"))
    asset = next((a for a in payload.get("assets", []) if a.get("name") == ASSET_NAME), None)
    if asset is None:
        raise RuntimeError("최신 빌드에 웹 버전 파일이 아직 없어요.")
    return {"build": int(str(payload.get("tag_name", "")).removeprefix("build-")),
            "url": asset["browser_download_url"], "size": asset["size"], "digest": asset.get("digest") or ""}


def download_and_launch(release: dict) -> None:
    """받아서 확인한 뒤 교체 스크립트를 띄운다. 호출한 쪽이 앱을 종료해야 한다."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    archive = TEMP_DIR / ASSET_NAME
    shutil.rmtree(UPDATE_DIR, ignore_errors=True)
    try:
        digest, done = hashlib.sha256(), 0
        with _open(release["url"]) as response, archive.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
                done += len(chunk)
        if done != release["size"] or (release["digest"] and release["digest"] != "sha256:" + digest.hexdigest()):
            raise RuntimeError("받은 파일이 원본과 다릅니다. 다시 시도해 주세요.")
        with zipfile.ZipFile(archive) as package:
            package.extractall(UPDATE_DIR)
        if not (UPDATE_DIR / EXE_NAME).is_file():
            raise RuntimeError("업데이트 파일 구성이 올바르지 않습니다.")
    finally:
        archive.unlink(missing_ok=True)
    script = TEMP_DIR / "apply-update.ps1"
    script.write_text(APPLY_SCRIPT, encoding="utf-8-sig")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-AppPid", str(os.getpid()), "-Source", str(UPDATE_DIR), "-Target", str(APP_ROOT)],
        cwd=str(TEMP_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
