# bigrobot-tools

BigRobot（QQ 群聊机器人）的日常工具箱插件（v0.0.6，插件名 `badhope/bigrobot-tools`），给机器人补上几项轻量能力：

| 工具 | 作用 | 实现 |
| --- | --- | --- |
| `get_weather` | 查城市实时天气 + 未来 1-3 天预报 | Open-Meteo 地理编码 + 天气预报，免 Key |
| `get_time` | 当前日期、时间、星期 | Python `zoneinfo`，默认 `Asia/Shanghai` |
| `calculate` | 安全数学计算 | `simpleeval` 安全求值（指数/结果限额），不执行任意代码 |
| `convert_units` | 常用单位换算 | `pint` 量纲库 + 中文别名（长度/重量/面积/体积/速度/数据量/时间/温度） |

## 安装

```bash
lbp install dist/badhope-bigrobot-tools-0.0.6.lbpkg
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
python3 -m pytest tests -q   # 17 passed
ruff check --select F,E9,B .
lbp build
```

测试覆盖：计算器（安全求值、指数/结果上限、异常表达式）、单位换算（中英文别名、量纲校验、布尔/NaN/Inf/溢出拒绝）、时间时区（含空白与非法时区）、天气（MockTransport 模拟城市后缀回退、非法坐标/非字典响应/HTTP 错误/超时/断网兜底）、4 个 Tool 组件包装、`/tools` 命令、配置解析与 manifest 默认值一致性、依赖与组件清单。

## 依赖

- `httpx`（天气查询）
- `simpleeval`（计算器）
- `pint`（单位换算）

天气 HTTPS 证书优先采用标准库 `ssl.get_default_verify_paths()` 给出的系统 CA 路径（兼容插件 worker 裁掉环境变量）。

## 更新记录

- **0.0.6**：天气证书路径改用标准库 `ssl.get_default_verify_paths()`，补 2 项 CA 路径回退单测；测试 15 → 17 passed。
