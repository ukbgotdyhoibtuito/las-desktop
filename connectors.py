"""커넥터 도구. 연결한 커넥터의 도구만 모델에게 알려 준다. 날씨는 웹(app.js getWeather)과 같은 동작."""
from __future__ import annotations

import json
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
