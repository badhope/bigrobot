"""实时天气查询：Open-Meteo（免 Key），中文城市名自动地理编码。"""
from __future__ import annotations

import math
import os
import ssl
from datetime import date

import httpx

_GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

_WMO = {
    0: "晴", 1: "大部晴朗", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨", 56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "小阵雨", 81: "阵雨", 82: "强阵雨", 85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷阵雨伴冰雹",
}


def weather_label(code) -> str:
    try:
        return _WMO.get(int(code), f"天气代码 {code}")
    except (TypeError, ValueError):
        return "未知天气"


def _verify_option():
    """优先系统 CA 路径（worker 可能裁掉 SSL_CERT_FILE），由标准库给出平台默认值。"""
    defaults = ssl.get_default_verify_paths()
    for path in (os.environ.get("SSL_CERT_FILE"), defaults.cafile, defaults.openssl_cafile,
                 "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
                 "/etc/ssl/cert.pem"):
        if path and os.path.isfile(path):
            return path
    return True


def _weekday(date_str: str) -> str:
    try:
        return _WEEKDAYS[date.fromisoformat(str(date_str)).weekday()]
    except Exception:
        return ""


def _coord(value, lo: float, hi: float):
    """把经纬度/数值转成有限 float 并限制范围；非法值返回 None。"""
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num) or not lo <= num <= hi:
        return None
    return num


def _clamp_days(days) -> int:
    if isinstance(days, bool):
        return 1
    try:
        n = int(float(days))
    except (TypeError, ValueError, OverflowError):
        return 1
    return max(1, min(3, n))


def _timeout_value(timeout_s) -> float:
    if isinstance(timeout_s, bool) or timeout_s in (None, ""):
        return 12.0
    try:
        num = float(timeout_s)
    except (TypeError, ValueError, OverflowError):
        return 12.0
    if not math.isfinite(num):
        return 12.0
    return max(3.0, min(num, 30.0))


async def _geocode(client: httpx.AsyncClient, city: str) -> dict | None:
    candidates = [city]
    if not city.endswith(("市", "县", "区", "盟", "旗")):
        candidates.append(city + "市")
    for name in candidates:
        try:
            resp = await client.get(_GEO_URL, params={"name": name, "count": 1, "language": "zh", "format": "json"})
            if resp.status_code >= 400:
                continue
            payload = resp.json()
            if not isinstance(payload, dict):
                continue
            results = payload.get("results")
            if not isinstance(results, list):
                continue
            for item in results[:3]:
                if not isinstance(item, dict):
                    continue
                lat = _coord(item.get("latitude"), -90.0, 90.0)
                lon = _coord(item.get("longitude"), -180.0, 180.0)
                if lat is None or lon is None:
                    continue
                place = dict(item)
                place["latitude"], place["longitude"] = lat, lon
                return place
        except Exception:
            continue
    return None


async def fetch_weather(city: str, days: int = 1, timeout_s: float = 12.0, transport=None) -> dict:
    name = str(city or "").strip()[:80]
    if not name:
        return {"ok": False, "error": "缺城市名，比如 杭州、广州、北京"}
    n_days = _clamp_days(days)
    timeout = httpx.Timeout(_timeout_value(timeout_s))
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=_verify_option(), follow_redirects=True, transport=transport) as client:
            place = await _geocode(client, name)
            if not place:
                return {"ok": False, "error": f"没找到「{name}」这个城市，换个更完整的名字试试（比如 杭州市）"}
            lat = _coord(place.get("latitude"), -90.0, 90.0)
            lon = _coord(place.get("longitude"), -180.0, 180.0)
            if lat is None or lon is None:
                return {"ok": False, "error": "城市定位失败"}
            resp = await client.get(_FORECAST_URL, params={
                "latitude": lat, "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto", "forecast_days": n_days,
            })
            if resp.status_code >= 400:
                return {"ok": False, "error": f"天气服务返回 HTTP {resp.status_code}"}
            data = resp.json()
            if not isinstance(data, dict):
                return {"ok": False, "error": "天气服务返回格式异常"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "天气查询超时"}
    except httpx.HTTPError:
        return {"ok": False, "error": "天气服务连接失败"}
    except Exception:
        return {"ok": False, "error": "天气查询出错"}

    cur = data.get("current") if isinstance(data.get("current"), dict) else {}
    daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
    dates = daily.get("time") if isinstance(daily.get("time"), list) else []
    codes = daily.get("weather_code") if isinstance(daily.get("weather_code"), list) else []
    highs = daily.get("temperature_2m_max") if isinstance(daily.get("temperature_2m_max"), list) else []
    lows = daily.get("temperature_2m_min") if isinstance(daily.get("temperature_2m_min"), list) else []
    rains = daily.get("precipitation_probability_max") if isinstance(daily.get("precipitation_probability_max"), list) else []
    out_days = []
    for i, d in enumerate(dates[:n_days]):
        out_days.append({
            "date": str(d),
            "weekday": _weekday(d),
            "weather": weather_label(codes[i] if i < len(codes) else None),
            "max_c": highs[i] if i < len(highs) else None,
            "min_c": lows[i] if i < len(lows) else None,
            "precip_prob": rains[i] if i < len(rains) else None,
        })
    region = " ".join(str(x) for x in (place.get("admin1"), place.get("country")) if x)
    return {
        "ok": True,
        "city": str(place.get("name") or name),
        "region": region,
        "timezone": str(data.get("timezone") or ""),
        "current": {
            "time": cur.get("time") or "",
            "weather": weather_label(cur.get("weather_code")),
            "temperature_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "precipitation_mm": cur.get("precipitation"),
        },
        "daily": out_days,
        "source": "Open-Meteo",
    }
