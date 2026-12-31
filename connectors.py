"""커넥터 도구. 연결한 커넥터의 도구만 모델에게 알려 준다. 날씨는 웹(app.js getWeather)과 같은 동작."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

WMO = {0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림", 45: "안개", 48: "안개", 51: "약한 이슬비", 53: "이슬비",
       55: "강한 이슬비", 56: "어는 이슬비", 57: "어는 이슬비", 61: "약한 비", 63: "비", 65: "강한 비", 66: "어는 비",
       67: "어는 비", 71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈", 80: "약한 소나기", 81: "소나기",
       82: "강한 소나기", 85: "눈 소나기", 86: "강한 눈 소나기", 95: "뇌우", 96: "우박 동반 뇌우", 99: "우박 동반 뇌우"}


def _get_json(url: str) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return json.load(response)
    except Exception as exc:
        raise RuntimeError(f"서버에 연결하지 못했어요: {exc}") from exc


def weather(arguments: dict) -> dict:
    city = str(arguments.get("city", "")).strip()
    if not city:
        raise ValueError("지역 이름이 없어요. 사용자에게 어느 지역인지 물어보세요")
    found = _get_json("https://geocoding-api.open-meteo.com/v1/search?count=1&language=ko&name="
                      + urllib.parse.quote(city)).get("results")
    if not found:
        raise ValueError(f'"{city}" 지역을 못 찾았어요. 영어 도시 이름으로 다시 시도하세요')
    place = found[0]
    data = _get_json(
        f"https://api.open-meteo.com/v1/forecast?latitude={place['latitude']}&longitude={place['longitude']}"
        "&timezone=auto&forecast_days=7&current=temperature_2m,apparent_temperature,relative_humidity_2m,"
        "precipitation,weather_code,wind_speed_10m&daily=weather_code,temperature_2m_max,temperature_2m_min,"
        "precipitation_probability_max")
    now, days = data["current"], data["daily"]
    return {
        "지역": ", ".join(filter(None, (place.get("name"), place.get("country")))),
        "지금": f"{now['time'].replace('T', ' ')} {WMO.get(now['weather_code'], '알 수 없음')}, "
                f"기온 {now['temperature_2m']}°C(체감 {now['apparent_temperature']}°C), "
                f"습도 {now['relative_humidity_2m']}%, 강수 {now['precipitation']}mm, 바람 {now['wind_speed_10m']}km/h",
        "예보": [f"{day}: {WMO.get(days['weather_code'][i], '')} {days['temperature_2m_min'][i]}~"
                 f"{days['temperature_2m_max'][i]}°C, 강수 확률 {days['precipitation_probability_max'][i]}%"
                 for i, day in enumerate(days["time"])],
    }


# 커넥터 이름 -> (TOOL_SPECS 와 같은 모양의 도구 설명, 화면 표시 이름, 실행 함수)
CONNECTOR_TOOLS = {
    "날씨": (("get_weather", "도시의 현재 날씨와 7일 예보를 확인합니다. 사용자가 지역을 말하지 않았으면 먼저 물어보세요.",
             {"city": {"type": "string"}}, ["city"]), "날씨", weather),
}


# 브라우저는 읽을 수 없는 항목들. 일련번호·계정 이름 같은 식별 정보는 뺀다.
WINDOWS_QUERY = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$ErrorActionPreference='SilentlyContinue'
$os=Get-CimInstance Win32_OperatingSystem
[ordered]@{
 '제조사·모델'=Get-CimInstance Win32_ComputerSystem | % { "$($_.Manufacturer) $($_.Model)" }
 '메인보드'=Get-CimInstance Win32_BaseBoard | % { "$($_.Manufacturer) $($_.Product)" }
 'BIOS'=Get-CimInstance Win32_BIOS | % { "$($_.SMBIOSBIOSVersion)" }
 'CPU 상세'=@(Get-CimInstance Win32_Processor | % { "$($_.Name.Trim()) · $($_.NumberOfCores)코어 $($_.NumberOfLogicalProcessors)스레드 · 최대 $($_.MaxClockSpeed)MHz · 사용률 $($_.LoadPercentage)%" })
 'GPU'=@(Get-CimInstance Win32_VideoController | % { "$($_.Name) · 드라이버 $($_.DriverVersion) · $($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution) $($_.CurrentRefreshRate)Hz" })
 '메모리 모듈'=@(Get-CimInstance Win32_PhysicalMemory | % { "$([math]::Round($_.Capacity/1GB))GB $($_.Speed)MHz" })
 '물리 디스크'=@(Get-PhysicalDisk | % { "$($_.FriendlyName) · $($_.MediaType) · $([math]::Round($_.Size/1GB))GB · 상태 $($_.HealthStatus)" })
 '드라이브'=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2 or DriveType=3' | % { "$($_.DeviceID) $([math]::Round($_.FreeSpace/1GB))GB 남음 / $([math]::Round($_.Size/1GB))GB" })
 '네트워크'=@(Get-NetAdapter -Physical | ? Status -eq 'Up' | % { "$($_.InterfaceDescription) · $($_.LinkSpeed)" })
 '켜진 시간'=$(if($os){ $t=(Get-Date)-$os.LastBootUpTime; "$($t.Days)일 $($t.Hours)시간 $($t.Minutes)분" })
 '메모리를 많이 쓰는 프로그램'=@(Get-Process | Group-Object ProcessName | % { [pscustomobject]@{n=$_.Name;m=($_.Group|Measure-Object WorkingSet64 -Sum).Sum} } | Sort-Object m -Descending | Select-Object -First 5 | % { "$($_.n) $([math]::Round($_.m/1MB))MB" })
} | ConvertTo-Json -Compress
"""


def _windows_details() -> dict:
    command = base64.b64encode(WINDOWS_QUERY.encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                                capture_output=True, timeout=40,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = result.stdout.decode("utf-8", "replace")
        return {key: value for key, value in json.loads(text[text.index("{"):]).items() if value}
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {"상세 정보": f"읽지 못했습니다: {exc}"}


def device_info(arguments: dict) -> dict:
    """이 PC 의 사양과 상태. 밖으로 보내는 것은 없다."""
    info: dict = {"운영체제": f"{platform.system()} {platform.release()} ({platform.version()})",
                  "CPU": platform.processor() or platform.machine(), "논리 코어": os.cpu_count()}
    disk = shutil.disk_usage(os.path.abspath(os.sep))
    info["저장공간"] = f"{disk.free / 1024 ** 3:.0f}GB 남음 / 전체 {disk.total / 1024 ** 3:.0f}GB"
    if sys.platform == "win32":
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in
                ("total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended")]

        class Power(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                        ("saver", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]

        memory, power = Memory(length=ctypes.sizeof(Memory)), Power()
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            info["메모리"] = f"{memory.free / 1024 ** 3:.1f}GB 여유 / 전체 {memory.total / 1024 ** 3:.1f}GB"
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)):
            charging = "전원 연결됨" if power.ac == 1 else "배터리 사용 중"
            info["배터리"] = "없음" if power.flag & 128 or power.percent > 100 else f"{power.percent}% · {charging}"
        info.update(_windows_details())
    return info


CONNECTOR_TOOLS["Device Inspector+"] = (
    ("device_info", "이 PC의 CPU·GPU·메모리·디스크·배터리·네트워크·실행 중인 프로그램 상태를 확인합니다.", {}, []), "기기 확인", device_info)
