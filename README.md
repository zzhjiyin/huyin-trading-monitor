# 沪银量化监控项目

一个面向沪银/白银交易场景的 Python 项目，核心能力包括：

- 基于分钟级行情的实时信号监控
- 基于新闻和宏观因子的白银情绪打分
- 将实时状态与宏观状态汇总到桌面 GUI 面板
- 支持将新闻打分结果落库到 MySQL

这个仓库更接近一套个人交易监控工具，而不是单一脚本。主运行链路由 4 个核心文件组成：

- `ag_realtime_signaler.py`：抓取 AG 分钟级行情，计算双向开仓信号、止损止盈和持仓状态
- `silver_news_signal.py`：抓取白银相关新闻，按关键词和主题权重计算利多/利空分数
- `macro_news_refresh.py`：定时刷新宏观新闻信号，并写入 `macro_news_state.json`
- `ag_monitor_gui.py`：读取实时状态、宏观状态和日志，展示成 Tkinter 仪表盘

## 项目结构

```text
.
├─ ag_monitor_gui.py              # 仪表盘 GUI
├─ ag_realtime_signaler.py        # 分钟级实时信号
├─ silver_news_signal.py          # 新闻抓取与情绪打分
├─ macro_news_refresh.py          # 宏观信号定时刷新
├─ run_ag_dashboard.bat           # 一键启动 GUI + 两个后台循环
├─ run_realtime_price_loop.bat    # 循环运行实时价格信号
├─ run_macro_news_loop.bat        # 宏观新闻定时刷新
├─ silver_news_schema.sql         # MySQL 建表 SQL
├─ README_silver_news_signal.md   # 新闻信号模块补充说明
└─ 其他研究/回测脚本              # 用于验证策略、季节性、预测和报表解析
```

## 核心流程图

```mermaid
flowchart TD
    A[启动 run_ag_dashboard.bat] --> B[启动实时价格循环]
    A --> C[启动宏观新闻循环]
    A --> D[打开 ag_monitor_gui.py]

    B --> E[ag_realtime_signaler.py]
    E --> F[拉取 AG 分钟级行情]
    F --> G[计算均线趋势/放量/突破]
    G --> H[更新持仓状态与止损止盈逻辑]
    H --> I[写入 ag_realtime_state.json]

    C --> J[macro_news_refresh.py]
    J --> K[silver_news_signal.py 抓取新闻]
    K --> L[关键词与主题权重打分]
    L --> M[生成宏观偏多/偏空/中性判断]
    M --> N[写入 macro_news_state.json]
    M --> O[可选写入 MySQL]

    D --> P[读取实时状态/宏观状态/日志]
    I --> P
    N --> P
    P --> Q[在 GUI 中展示价格 持仓 宏观分数 日志]
```

## 流程说明

### 1. 实时交易信号

`ag_realtime_signaler.py` 会拉取沪银合约分钟级数据，并围绕以下逻辑更新状态：

- 使用 `EMA20 / EMA60` 识别短线趋势方向
- 使用慢线斜率过滤震荡环境
- 使用 `ADX(14)` 过滤弱趋势行情
- 使用 `ATR(14)` 过滤低波动行情
- 使用成交量均值和实体比例过滤假突破
- 在允许的交易时间窗口内识别前高突破做多、前低跌破做空
- 每次仅开 `1` 手，不再执行加仓
- 使用固定止损、移动止盈、趋势失效和平仓冷却期控制风险

结果会持续写入 `ag_realtime_state.json`，供 GUI 和其他脚本读取。

## 2026-04 策略更新

当前分支已将实时开仓逻辑升级为“平衡推荐版”双向模型，目标是降低开仓频率并提升信号质量。

### 开仓模型

- 支持做多和做空双向开仓
- 仅允许空仓时开仓
- 每次固定只开 `1` 手
- 平仓后进入冷却期，避免连续追单

### 多头开仓条件

- `EMA20 > EMA60`
- `EMA60` 相比 `5` 根前继续上行
- `ADX(14) >= 20`
- `ATR(14)` 达到最低波动阈值
- 当前成交量大于 `30` 周期均量的 `1.3` 倍
- 当前 K 线实体占比不低于 `0.45`
- 收盘价突破最近 `12` 根 K 线前高
- 必须位于允许的交易时间窗口内

### 空头开仓条件

- `EMA20 < EMA60`
- `EMA60` 相比 `5` 根前继续下行
- `ADX(14) >= 20`
- `ATR(14)` 达到最低波动阈值
- 当前成交量大于 `30` 周期均量的 `1.3` 倍
- 当前 K 线实体占比不低于 `0.45`
- 收盘价跌破最近 `12` 根 K 线前低
- 必须位于允许的交易时间窗口内

### 风控与出场

- 固定止损：`35` 点
- 移动止盈：`40` 点
- 趋势失效即平仓
- 平仓后冷却：`6` 根 bar

### 当前默认参数

```text
EMA_FAST = 20
EMA_SLOW = 60
SLOPE_LOOKBACK = 5
BREAKOUT_LOOKBACK = 12
VOL_MA_PERIOD = 30
VOL_BREAK_RATIO = 1.3
ATR_PERIOD = 14
ADX_PERIOD = 14
ADX_MIN = 20
BODY_RATIO_MIN = 0.45
TRAIL_STEP = 40
HARD_STOP_STEP = 35
MAX_POSITION = 1
REENTRY_COOLDOWN = 6
```

### 对原逻辑的变化

- 从单向做多调整为双向交易
- 从“突破后可逐级加仓”调整为“固定单手”
- 从简单均线加放量突破，升级为趋势、波动、动量、K 线质量共同过滤
- GUI 详情面板同步改为展示持仓极值和冷却 bars

### 2. 宏观新闻信号

`silver_news_signal.py` 主要抓取与以下主题相关的新闻：

- 沪银、白银、贵金属
- 美元、利率、美债收益率、通胀
- 工业需求、光伏需求、ETF 持仓、库存变化

程序会基于关键词权重、主题权重和时效性对新闻逐条打分，再汇总成整体观点：

- `bullish` / 偏多
- `bearish` / 偏空
- `neutral` / 中性

`macro_news_refresh.py` 会周期性运行这个逻辑，并把结果写入 `macro_news_state.json`。

### 3. GUI 展示层

`ag_monitor_gui.py` 会同时读取：

- `ag_realtime_state.json`
- `macro_news_state.json`
- `ag_realtime_signaler.log`

最终在桌面面板中展示：

- 最新价
- 当前持仓
- 宏观偏向
- 宏观分数
- 交易状态详情
- 宏观摘要
- 最新运行日志

## 运行环境

- Windows
- Python 3.10+
- 建议使用 Anaconda/Miniconda

安装依赖：

```bash
pip install -r requirements.txt
```

## 快速开始

### 方式一：直接运行桌面监控

```bash
python ag_monitor_gui.py
```

如果你希望完整启动后台轮询和 GUI：

```bash
run_ag_dashboard.bat
```

### 方式二：只运行实时行情信号

```bash
python ag_realtime_signaler.py
```

### 方式三：只运行新闻信号

```bash
python silver_news_signal.py
```

样例模式：

```bash
python silver_news_signal.py --sample
```

### 方式四：运行宏观新闻刷新

```bash
python macro_news_refresh.py
```

守护循环模式：

```bash
python macro_news_refresh.py --daemon
```

## MySQL 持久化

`silver_news_signal.py` 支持把新闻、打分和宏观快照写入 MySQL。

命令行方式：

```bash
python silver_news_signal.py --save-mysql --mysql-host 127.0.0.1 --mysql-port 3306 --mysql-user root --mysql-password "你的数据库密码" --mysql-db silver_news
```

`macro_news_refresh.py` 出于公开仓库安全考虑，默认不再启用 MySQL。需要时通过环境变量打开：

```powershell
$env:SILVER_NEWS_ENABLE_MYSQL="1"
$env:SILVER_NEWS_MYSQL_HOST="127.0.0.1"
$env:SILVER_NEWS_MYSQL_PORT="3306"
$env:SILVER_NEWS_MYSQL_USER="root"
$env:SILVER_NEWS_MYSQL_PASSWORD="你的数据库密码"
$env:SILVER_NEWS_MYSQL_DB="silver_news"
python macro_news_refresh.py
```

## 公开到 GitHub 前的处理

这个仓库包含不少本地运行痕迹和实验脚本，公开前建议保留核心代码，避免提交以下内容：

- 日志文件和状态文件
- `__pycache__`
- 本地生成的报告文件
- 含访问令牌或仅用于本地测试的脚本
- 本机绝对路径强绑定的运行脚本，需要按自己的环境改掉

本仓库已经补充 `.gitignore` 来屏蔽这些内容，但你在首次提交前仍然应该再检查一次待上传文件。

## 注意事项

- 该项目使用启发式规则，不构成投资建议
- 行情与新闻接口依赖第三方数据源，可能出现限流、字段变更或数据缺失
- `run_*.bat` 中目前包含本机 Anaconda 路径，换环境后需要自行调整
- 研究脚本、回测脚本和 GUI 主链路并非完全解耦，公开后建议逐步整理成 `src/`、`docs/`、`examples/` 结构

## License

如果你准备公开发布，建议补一个 `MIT` 或 `Apache-2.0` 许可证文件，方便他人明确使用边界。
