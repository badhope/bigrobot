import asyncio

import httpx

from bigrobot_tools_core.calc import calculate
from bigrobot_tools_core.timeutil import current_time
from bigrobot_tools_core.units import convert_units
from bigrobot_tools_core.weather import fetch_weather, weather_label


def test_calculate_basic_and_safe():
    assert calculate("(1200*0.85+99)/3")["result"] == 373.0
    assert calculate("sqrt(144)+2^10")["result"] == 1036.0
    assert calculate("2**10")["result"] == 1024
    assert not calculate("__import__('os').system('id')")["ok"]
    assert not calculate("1/0")["ok"]
    assert not calculate("10**2000")["ok"]
    assert not calculate("(-1)**0.5")["ok"]


def test_convert_units():
    r = convert_units(5, "公里", "英里")
    assert r["ok"] and abs(r["result"] - 3.106856) < 1e-4
    assert convert_units(1, "斤", "g")["result"] == 500
    assert convert_units(100, "c", "f")["result"] == 212
    assert convert_units(1, "gb", "mb")["result"] == 1024
    assert not convert_units(1, "kg", "km")["ok"]
    assert not convert_units("nan", "m", "cm")["ok"]
    assert convert_units(1, "亩", "m2")["result"] == 666.666667


def test_time():
    r = current_time("Asia/Shanghai")
    assert r["ok"] and len(r["date"]) == 10 and r["weekday"].startswith("周")
    assert not current_time("No/Such_Zone")["ok"]


def test_weather_mock_fallback_city_suffix():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if "geocoding-api" in str(request.url):
            if request.url.params.get("name") == "杭州市":
                return httpx.Response(200, json={"results": [{
                    "name": "杭州市", "latitude": 30.2741, "longitude": 120.1551,
                    "admin1": "浙江省", "country": "中国",
                }]})
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={
            "timezone": "Asia/Shanghai",
            "current": {"time": "2026-12-25T03:30", "temperature_2m": 17.6,
                        "apparent_temperature": 15.7, "relative_humidity_2m": 74,
                        "wind_speed_10m": 18.6, "precipitation": 0.0, "weather_code": 3},
            "daily": {"time": ["2026-12-25"], "weather_code": [3],
                      "temperature_2m_max": [19.0], "temperature_2m_min": [12.0],
                      "precipitation_probability_max": [31]},
        })

    res = asyncio.run(fetch_weather("杭州", days=1, transport=httpx.MockTransport(handler)))
    assert res["ok"], res
    assert res["city"] == "杭州市" and res["current"]["weather"] == "阴"
    assert res["daily"][0]["weekday"] == "周五"
    assert any("name=%e6%9d%ad%e5%b7%9e%e5%b8%82" in u.lower() for u in seen)


def test_weather_label():
    assert weather_label(0) == "晴"
    assert weather_label(95) == "雷阵雨"
    assert "天气代码" in weather_label(999)


def test_config_module_parses_and_clamps_values():
    from bigrobot_tools_core.config import as_bool, as_float, as_int, load_config

    cfg = load_config({
        "weather_enabled": "off",
        "default_timezone": "  UTC  ",
        "timeout_s": "999",
    })
    assert cfg.weather_enabled is False
    assert cfg.default_timezone == "UTC"
    assert cfg.timeout_s == 30.0
    defaults = load_config(None)
    assert defaults.weather_enabled is True and defaults.default_timezone == "Asia/Shanghai"
    assert load_config({"timeout_s": "nan"}).timeout_s == 12.0
    assert load_config({"timeout_s": True}).timeout_s == 12.0
    assert as_bool(1, False) is True and as_bool("maybe", True) is True
    assert as_int("7.9", 0, 1, 5) == 5 and as_int(True, 9) == 9
    assert as_float("-1", 0.0, 0.0, 1.0) == 0.0


def test_manifest_config_defaults_match_code():
    from pathlib import Path

    import yaml

    from bigrobot_tools_core.config import load_config

    root = Path(__file__).resolve().parents[1]
    manifest = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    defaults = {c["name"]: c.get("default") for c in manifest["spec"]["config"]}
    cfg = load_config({})
    assert defaults == {
        "weather_enabled": cfg.weather_enabled,
        "default_timezone": cfg.default_timezone,
        "timeout_s": cfg.timeout_s,
    }
