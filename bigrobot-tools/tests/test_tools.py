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


def test_time_and_units_reject_edge_values():
    assert current_time("   ")["ok"] is True
    assert not current_time(123)["ok"]
    assert not convert_units(True, "m", "cm")["ok"]
    assert not convert_units(float("inf"), "m", "cm")["ok"]
    r = convert_units("1e308", "km", "mm")
    assert r["ok"] is False and "不是有效数字" in r["error"]


def test_weather_malformed_responses_are_handled_without_raising():
    calls = {"forecast_days": None}

    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
            return httpx.Response(200, json={"results": [
                "not-a-dict",
                {"name": "坏坐标", "latitude": "oops", "longitude": 999},
                {"name": "杭州市", "latitude": "30.27", "longitude": "120.15",
                 "admin1": "浙江省", "country": "中国"},
            ]})
        calls["forecast_days"] = request.url.params.get("forecast_days")
        return httpx.Response(200, json={
            "timezone": "Asia/Shanghai",
            "current": "bad",
            "daily": {"time": "not-a-list"},
        })

    r = asyncio.run(fetch_weather("杭州", days=float("inf"), timeout_s="bad",
                                  transport=httpx.MockTransport(handler)))
    assert r["ok"] is True and r["city"] == "杭州市" and r["daily"] == []
    assert calls["forecast_days"] == "1"
    assert r["current"]["weather"] == "未知天气"

    def non_dict(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
            return httpx.Response(200, json={"results": [{"latitude": 1, "longitude": 2}]})
        return httpx.Response(200, json=["not", "an", "object"])

    r2 = asyncio.run(fetch_weather("杭州", transport=httpx.MockTransport(non_dict)))
    assert r2["ok"] is False and "格式异常" in r2["error"]

    def bad_geocode(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
            return httpx.Response(200, json={"results": [{"latitude": True, "longitude": 2},
                                                         {"latitude": 100, "longitude": 2}]})
        raise AssertionError("不应请求天气接口")

    r3 = asyncio.run(fetch_weather("不存在", transport=httpx.MockTransport(bad_geocode)))
    assert r3["ok"] is False and "没找到" in r3["error"]

    assert asyncio.run(fetch_weather(""))["ok"] is False


def test_weather_http_and_network_errors():
    def geocode_ok(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
            return httpx.Response(200, json={"results": [{"name": "杭州", "latitude": 30, "longitude": 120}]})
        return httpx.Response(500)

    r = asyncio.run(fetch_weather("杭州", transport=httpx.MockTransport(geocode_ok)))
    assert r["ok"] is False and "HTTP 500" in r["error"]

    def geocode_timeout(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
            return httpx.Response(200, json={"results": [{"name": "杭州", "latitude": 30, "longitude": 120}]})
        raise httpx.ReadTimeout("slow", request=request)

    r2 = asyncio.run(fetch_weather("杭州", transport=httpx.MockTransport(geocode_timeout)))
    assert r2["ok"] is False and "超时" in r2["error"]

    def geocode_conn_error(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
            return httpx.Response(200, json={"results": [{"name": "杭州", "latitude": 30, "longitude": 120}]})
        raise httpx.ConnectError("down", request=request)

    r3 = asyncio.run(fetch_weather("杭州", transport=httpx.MockTransport(geocode_conn_error)))
    assert r3["ok"] is False and "连接失败" in r3["error"]


def test_weather_verify_option_uses_ssl_default_ca_path(tmp_path, monkeypatch):
    import ssl
    from bigrobot_tools_core import weather

    ca = tmp_path / "custom-ca.pem"
    ca.write_text("dummy", encoding="utf-8")
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    from types import SimpleNamespace
    monkeypatch.setattr(ssl, "get_default_verify_paths",
                        lambda: SimpleNamespace(cafile=str(ca), openssl_cafile=""))
    assert weather._verify_option() == str(ca)


def test_weather_verify_option_returns_true_without_any_ca_file(monkeypatch):
    import os
    import ssl
    from bigrobot_tools_core import weather

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    from types import SimpleNamespace
    monkeypatch.setattr(ssl, "get_default_verify_paths",
                        lambda: SimpleNamespace(cafile=None, openssl_cafile=""))
    monkeypatch.setattr(os.path, "isfile", lambda _p: False)
    assert weather._verify_option() is True
