"""GitHub의 Qt 전용 Release에서 최신 빌드를 받아 앱 폴더를 교체한다. data/ 폴더는 보존한다."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

from PySide6.QtCore import QThread, Signal
from engine_runtime import APP_ROOT, TEMP_DIR

RELEASES_URL = "https://api.github.com/repos/ukbgotdyhoibtuito/las-desktop/releases?per_page=100"
RELEASE_PREFIX = "qt-build-"
ASSET_NAME = "Local-AI-Studio-Windows-x64.zip"
UPDATE_DIR = TEMP_DIR / "update"

APPLY_SCRIPT = r"""param([int]$AppPid, [string]$Source, [string]$Target)
Wait-Process -Id $AppPid -Timeout 20 -ErrorAction SilentlyContinue
# 창을 닫아도 남은 앱·엔진 프로세스는 파일을 잠그므로 끝낸다
Stop-Process -Id $AppPid -Force -ErrorAction SilentlyContinue
Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($Target + "\", "OrdinalIgnoreCase") } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 1
$log = Join-Path $Target "data\logs\update.log"
foreach ($dir in "_internal", "runtime") {
  if (Test-Path (Join-Path $Source $dir)) {
    robocopy (Join-Path $Source $dir) (Join-Path $Target $dir) /MIR /R:5 /W:1 >> $log
    if ($LASTEXITCODE -ge 8) { $failed = $true }
  }
}
robocopy $Source $Target /E /R:5 /W:1 /XD (Join-Path $Source "data") (Join-Path $Source "_internal") (Join-Path $Source "runtime") >> $log
if ($LASTEXITCODE -ge 8) { $failed = $true }
if ($failed) {
  Add-Type -AssemblyName System.Windows.Forms
  [System.Windows.Forms.MessageBox]::Show("업데이트에 실패했습니다. 최신 ZIP을 직접 받아 덮어써 주세요.`n로그: $log") | Out-Null
  exit 1
}
Start-Process (Join-Path $Target "Local AI Studio.exe")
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
    request = urllib.request.Request(url, headers={
        "User-Agent": "Local-AI-Studio-Desktop",
        "Accept": "application/vnd.github+json",
    })
    return urllib.request.urlopen(request, timeout=60)


def parse_release(payload: dict) -> dict:
    tag = str(payload.get("tag_name", ""))
    if not tag.startswith(RELEASE_PREFIX):
        raise RuntimeError("Qt 업데이트 채널의 Release가 아닙니다.")
    build = int(tag.removeprefix(RELEASE_PREFIX))
    asset = next(a for a in payload.get("assets", []) if a.get("name") == ASSET_NAME)
    return {"build": build, "url": asset["browser_download_url"], "size": asset["size"],
            "digest": asset.get("digest") or ""}


def latest_release() -> dict:
    with _open(RELEASES_URL) as response:
        releases = json.loads(response.read().decode("utf-8"))
    candidates = []
    for item in releases:
        tag = str(item.get("tag_name", ""))
        if item.get("draft") or item.get("prerelease") or not tag.startswith(RELEASE_PREFIX):
            continue
        try:
            build = int(tag.removeprefix(RELEASE_PREFIX))
        except ValueError:
            continue
        if any(a.get("name") == ASSET_NAME for a in item.get("assets", [])):
            candidates.append((build, item))
    if not candidates:
        raise RuntimeError("Qt 채널의 배포 빌드를 찾을 수 없습니다.")
    return parse_release(max(candidates, key=lambda x: x[0])[1])


class UpdateCheckWorker(QThread):
    completed = Signal(bool, str, object)

    def run(self) -> None:
        try:
            release = latest_release()
            self.completed.emit(True, "", release)
        except Exception as exc:
            self.completed.emit(False, f"업데이트를 확인하지 못했습니다: {exc}", None)


class UpdateDownloadWorker(QThread):
    progress = Signal(int)
    completed = Signal(bool, str)

    def __init__(self, release: dict):
        super().__init__()
        self.release = release
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:
        archive = TEMP_DIR / ASSET_NAME
        try:
            shutil.rmtree(UPDATE_DIR, ignore_errors=True)
            TEMP_DIR.mkdir(parents=True, exist_ok=True)
            total, done, digest = self.release["size"], 0, hashlib.sha256()
            with _open(self.release["url"]) as response, archive.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    if self.cancelled:
                        raise RuntimeError("업데이트를 취소했습니다.")
                    output.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    self.progress.emit(min(100, done * 100 // max(total, 1)))
            expected = self.release["digest"]
            if done != total or (expected and expected != "sha256:" + digest.hexdigest()):
                raise RuntimeError("받은 파일이 원본과 다릅니다. 다시 시도해 주세요.")
            with zipfile.ZipFile(archive) as package:
                package.extractall(UPDATE_DIR)
            if not (UPDATE_DIR / "Local AI Studio.exe").is_file():
                raise RuntimeError("업데이트 파일 구성이 올바르지 않습니다.")
            self.completed.emit(True, "")
        except Exception as exc:
            shutil.rmtree(UPDATE_DIR, ignore_errors=True)
            self.completed.emit(False, str(exc))
        finally:
            archive.unlink(missing_ok=True)


def launch_apply() -> None:
    script = TEMP_DIR / "apply-update.ps1"
    script.write_text(APPLY_SCRIPT, encoding="utf-8-sig")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-AppPid", str(os.getpid()), "-Source", str(UPDATE_DIR), "-Target", str(APP_ROOT)],
        cwd=str(TEMP_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
