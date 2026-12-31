# bigrobot-tools

BigRobot（QQ 群聊机器人）的日常工具箱插件（v0.0.4，插件名 `badhope/bigrobot-tools`），给机器人补上几项轻量能力：

| 工具 | 作用 | 实现 |
| --- | --- | --- |
| `get_weather` | 查城市实时天气 + 未来 1-3 天预报 | Open-Meteo 地理编码 + 天气预报，免 Key |
| `get_time` | 当前日期、时间、星期 | Python `zoneinfo`，默认 `Asia/Shanghai` |
| `calculate` | 安全数学计算 | `simpleeval` 安全求值（指数/结果限额），不执行任意代码 |
| `convert_units` | 常用单位换算 | `pint` 量纲库 + 中文别名（长度/重量/面积/体积/速度/数据量/时间/温度） |

## 安装

```bash
lbp install dist/badhope-bigrobot-tools-0.0.4.lbpkg
pip install -r requirements.txt   # httpx / simpleeval / pint
```

权限：无（不需要插件存储，也不调用宿主平台 API）。

## 配置

配置解析在 `bigrobot_tools_core/config.py`，默认值与 `manifest.yaml` 保持一致：

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `weather_enabled` | 开 | 是否开启天气工具 |
| `default_timezone` | `Asia/Shanghai` | 默认时区（IANA 名称） |
| `timeout_s` | `12` | 天气接口超时秒数（3–30） |

## 开发与测试

```bash
cd bigrobot-tools
python3 -m pytest tests -q   # 8 passed
ruff check --select F,E9,B .
lbp build
```

## 依赖

- `httpx`（天气查询）
- `simpleeval`（计算器）
- `pint`（单位换算）
