"""Local AI Studio 업데이트. 다운로드 무결성과 ZIP 파일 구성을 확인한 뒤 앱 파일만 교체한다."""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import PurePosixPath
from engine_core import APP_ROOT, TEMP_DIR

RELEASES_URL = "https://api.github.com/repos/ukbgotdyhoibtuito/las-desktop/releases?per_page=100"
RELEASE_PREFIX = "web-build-"
ASSET_NAME = "Local-AI-Studio-Windows-x64.zip"
EXE_NAME = "Local AI Studio.exe"
UPDATE_DIR = TEMP_DIR / "update"

APPLY_SCRIPT = r"""param([int]$AppPid, [string]$Source, [string]$Target)
$ErrorActionPreference = "Stop"
Wait-Process -Id $AppPid -Timeout 90 -ErrorAction SilentlyContinue
if (Get-Process -Id $AppPid -ErrorAction SilentlyContinue) { exit 1 }
Start-Sleep -Seconds 1
$backup = Join-Path (Split-Path $Target -Parent) "las-update-backup"
Remove-Item $backup -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $backup | Out-Null
$items = @("Local AI Studio.exe", "_internal", "runtime", "README.md", "build.txt")
foreach ($item in $items) {
  $old = Join-Path $Target $item
  if (Test-Path $old) {
    $saved = Join-Path $backup $item
    Move-Item $old $saved -Force
  }
}
try {
  foreach ($item in $items) {
    $incoming = Join-Path $Source $item
    if (Test-Path $incoming) { Copy-Item $incoming (Join-Path $Target $item) -Recurse -Force }
  }
  foreach ($required in @("Local AI Studio.exe", "_internal", "build.txt", "_internal/webui/index.html")) {
    if (!(Test-Path (Join-Path $Target $required))) { throw "필수 파일 복사 실패: $required" }
  }
} catch {
  foreach ($item in $items) {
    Remove-Item (Join-Path $Target $item) -Recurse -Force -ErrorAction SilentlyContinue
    $saved = Join-Path $backup $item
    if (Test-Path $saved) { Move-Item $saved (Join-Path $Target $item) -Force }
  }
  Add-Type -AssemblyName System.Windows.Forms
  [System.Windows.Forms.MessageBox]::Show("업데이트 적용에 실패해 기존 파일을 복원했습니다. 다시 시도해 주세요.") | Out-Null
  exit 1
}
foreach ($oldName in @("Local AI Studio Web UI.exe", "Web UI.exe")) {
  Remove-Item (Join-Path $Target $oldName) -Force -ErrorAction SilentlyContinue
}
Remove-Item $backup -Recurse -Force -ErrorAction SilentlyContinue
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
    request = urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Desktop", "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(request, timeout=60)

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
        asset = next((a for a in item.get("assets", []) if a.get("name") == ASSET_NAME and a.get("size", 0) > 0), None)
        if asset:
            candidates.append((build, asset))
    if not candidates:
        raise RuntimeError("Local AI Studio 업데이트 채널에서 배포 빌드를 찾을 수 없습니다.")
    build, asset = max(candidates, key=lambda pair: pair[0])
    return {"build": build, "url": asset["browser_download_url"], "size": int(asset["size"]), "digest": asset.get("digest") or ""}

def _safe_extract(package: zipfile.ZipFile, destination) -> None:
    names = package.namelist()
    if not names or EXE_NAME not in names:
        raise RuntimeError("업데이트 ZIP에 실행 파일이 없습니다.")
    for name in names:
        path = PurePosixPath(name)
        if "\\" in name or path.is_absolute() or ".." in path.parts or (path.parts and ":" in path.parts[0]):
            raise RuntimeError("업데이트 ZIP에 안전하지 않은 경로가 포함되어 있습니다.")
    corrupt = package.testzip()
    if corrupt:
        raise RuntimeError(f"업데이트 ZIP 손상: {corrupt}")
    package.extractall(destination)
    required = (EXE_NAME, "_internal", "build.txt", "_internal/webui/index.html", "runtime/llama", "runtime/sd")
    missing = [name for name in required if not (destination / name).exists()]
    if missing:
        raise RuntimeError("업데이트 필수 파일이 없습니다: " + ", ".join(missing))

def download_and_launch(release: dict, progress_callback=None) -> None:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    archive = TEMP_DIR / ASSET_NAME
    shutil.rmtree(UPDATE_DIR, ignore_errors=True)
    try:
        expected = int(release["size"])
        if expected <= 0:
            raise RuntimeError("업데이트 파일 크기를 확인할 수 없습니다.")
        digest = hashlib.sha256()
        downloaded = 0
        with _open(release["url"]) as response, archive.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    progress_callback(min(99, int(downloaded * 100 / expected)), "업데이트 파일을 다운로드하고 있습니다.")
        if downloaded != expected:
            raise RuntimeError("다운로드한 파일 크기가 원본과 일치하지 않습니다.")
        expected_digest = release.get("digest") or ""
        if expected_digest and expected_digest != "sha256:" + digest.hexdigest():
            raise RuntimeError("다운로드한 파일의 SHA-256 검증에 실패했습니다.")
        if progress_callback:
            progress_callback(99, "다운로드 완료 · 압축 파일을 검증하고 있습니다.")
        UPDATE_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as package:
            _safe_extract(package, UPDATE_DIR)
        if progress_callback:
            progress_callback(100, "파일 검증 완료 · 앱 교체를 준비하고 있습니다.")
    except Exception:
        shutil.rmtree(UPDATE_DIR, ignore_errors=True)
        raise
    finally:
        archive.unlink(missing_ok=True)
    script = TEMP_DIR / "apply-update.ps1"
    script.write_text(APPLY_SCRIPT, encoding="utf-8-sig")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-AppPid", str(os.getpid()), "-Source", str(UPDATE_DIR), "-Target", str(APP_ROOT)],
        cwd=str(TEMP_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
