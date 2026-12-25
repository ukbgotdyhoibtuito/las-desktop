"""GitHub Release 에 올라온 최신 빌드를 받아 앱 폴더를 교체한다. data/ 폴더는 건드리지 않는다."""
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

LATEST_URL = "https://api.github.com/repos/ukbgotdyhoibtuito/las-desktop/releases/latest"
ASSET_NAME = "Local-AI-Studio-Windows-x64.zip"
UPDATE_DIR = TEMP_DIR / "update"

# 앱이 완전히 꺼진 뒤 파일을 바꾸고 다시 켜는 스크립트.
# _internal 과 runtime 은 통째로 맞추고(/MIR), 나머지는 덮어쓰기만 한다. data 는 복사에서 뺀다.
APPLY_SCRIPT = r"""param([int]$AppPid, [string]$Source, [string]$Target)
Wait-Process -Id $AppPid -Timeout 90 -ErrorAction SilentlyContinue
if (Get-Process -Id $AppPid -ErrorAction SilentlyContinue) { exit 1 }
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
    """배포 ZIP(exe)에서만 가능. 소스 실행은 git pull 로 받는다."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def current_build() -> int:
    try:
        return int((APP_ROOT / "build.txt").read_text(encoding="utf-8-sig").strip())
    except (OSError, ValueError):
        return 0


def _open(url: str):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop"}), timeout=60)


def parse_release(payload: dict) -> dict:
    build = int(str(payload.get("tag_name", "")).removeprefix("build-"))
    asset = next(a for a in payload.get("assets", []) if a.get("name") == ASSET_NAME)
    return {"build": build, "url": asset["browser_download_url"], "size": asset["size"],
            "digest": asset.get("digest") or ""}


class UpdateCheckWorker(QThread):
    completed = Signal(bool, str, object)

    def run(self) -> None:
        try:
            with _open(LATEST_URL) as response:
                release = parse_release(json.loads(response.read().decode("utf-8")))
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
    """교체 스크립트를 띄운다. 호출한 뒤 앱을 종료해야 한다."""
    script = TEMP_DIR / "apply-update.ps1"
    script.write_text(APPLY_SCRIPT, encoding="utf-8-sig")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-AppPid", str(os.getpid()), "-Source", str(UPDATE_DIR), "-Target", str(APP_ROOT)],
        cwd=str(TEMP_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
