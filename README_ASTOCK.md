# TradingAgentsX A 股改造版（TradingAgentsX-Astock）

> 基于 [MarkLo127/TradingAgentsX](https://github.com/MarkLo127/TradingAgentsX)（LangGraph 多代理交易分析平台）的 **A 股（中国 A-share）深度特化 fork**。

## 🎯 本改造解决的核心问题

原版 TradingAgents / TradingAgentsX **只输出 Buy/Hold/Sell 文本评级**，不提供：

- ❌ 建仓价（entry price）
- ❌ 止损位（stop loss）
- ❌ 仓位建议（position size）
- ❌ 目标价（target price）

这些参数只能靠 LLM 在报告正文里"自由发挥"，无法机器读取、无法直接用于实盘执行。

**本 fork 的答案：让交易员（Trader）与风险经理（Risk Manager）输出结构化交易计划（JSON），
并经 A 股交易规则校验器强制校验。**

## ✨ 核心特性

| 维度 | 原版 TradingAgentsX | 本 fork |
|---|---|---|
| A 股数据源 | ❌（仅美股/台股） | ✅ AkShare（免费免 Key，多源降级链） |
| 输出格式 | 文本 Buy/Hold/Sell | ✅ **结构化 JSON 交易计划** |
| 建仓价 / 止损位 / 仓位 / 目标价 | ❌ | ✅ 全部结构化输出 |
| A 股交易规则 | ❌ | ✅ T+1 / 涨跌停 / 最小手数 / ST 限制 |
| 评级体系 | Buy/Hold/Sell | ✅ 买入/增持/持有/减持/卖出/观望（六档） |
| 实时行情 / 涨跌停价 | ❌ | ✅ 腾讯单股直连（qt.gtimg.cn） |
| 龙虎榜 / 北向资金 | ❌ | ✅ A 股特色数据 |

## 🏗️ 架构变化

```
原始流程（文本输出）:
  Analysts → Bull/Bear 辩论 → Research Manager → Trader → 风险辩论 → Risk Manager
                                                      │                    │
                                                      ▼                    ▼
                                              文本 Buy/Hold/Sell    文本最终裁决

A 股改造后（结构化输出）:
  Analysts → Bull/Bear 辩论 → Research Manager → Trader → 风险辩论 → Risk Manager
                                                      │                    │
                                                      ▼                    ▼
                                          【结构化交易计划 JSON】   【最终结构化裁决 JSON】
                                          建仓价/止损/仓位/目标价    建仓价/止损/仓位/目标价
                                                      │                    │
                                                      ▼                    ▼
                                          A股规则校验器（涨跌停/    A股规则校验器（最终）
                                          T+1/手数/ST 自动修正）
                                                      │
                                                      ▼
                                          SignalProcessor → 买入/增持/持有/减持/卖出/观望
```

## 📦 结构化交易计划字段

Trader 与 Risk Manager 输出统一的 JSON 计划：

```json
{
  "action": "买入|增持|持有|减持|卖出|观望",
  "confidence": 78,
  "entry_price": 1290.0,
  "entry_zone": "1280-1300",
  "stop_loss": 1240.0,
  "stop_loss_pct": 3.9,
  "position_pct": 30,
  "position_plan": "底仓30%，回调至MA20加仓20%",
  "target_price_1": 1420.0,
  "target_price_2": 1500.0,
  "target_price_3": 1600.0,
  "target_pct_1": 10.1,
  "risk_reward_ratio": 2.5,
  "holding_period": "1-3个月",
  "exit_conditions": "跌破止损位或达到目标价2减仓",
  "rationale": "决策理由",
  "a_share_rules": "T+1交易，100股整数倍，主板10%涨跌停"
}
```

## 🛡️ A 股规则校验器（`tradingagents/agents/utils/astock_trade_plan.py`）

LLM 输出后自动校验并修正，保证计划可执行：

| 规则 | 处理 |
|---|---|
| 止损 < 建仓价 < 目标价（买入方向） | 非法自动修正（止损=建仓价95%，目标=建仓价110%） |
| 涨跌停约束（近端价格） | 建仓价/止损超涨跌停范围 → 自动钳制到边界 |
| 仓位 1-100% | 超 100% → 钳制 100%；≤0 → 清空 |
| 盈亏比 | 自动计算；<1 时警告 |
| ST 股票（±5%） / 创业板科创板（±20%） / 北交所（±30%） | 按代码前缀自动识别 |

## 🔌 A 股数据源（AkShare，多源降级链）

> ⚠️ 部署环境实测（2026-08）：东财系接口在境外服务器会被上游风控断连，
> 因此全部走"多源降级链"，保证任何环境下都能取到数据。

| 数据 | 主源 | 降级 |
|---|---|---|
| 日 K 线 | 腾讯 stock_zh_a_hist_tx | 新浪 stock_zh_a_daily |
| 技术指标 | stockstats 计算（MA/MACD/RSI/BOLL/KDJ） | — |
| 实时行情 | 腾讯单股直连 qt.gtimg.cn | 新浪/腾讯全市场快照 |
| 涨跌停价 | 腾讯单股直连（含 ST 5% 处理） | — |
| 财务指标 | 新浪 stock_financial_analysis_indicator | — |
| 三表 | 东财 by_report_em | 新浪 by_report_sina |
| 新闻 | 东财个股新闻 | 财联社快讯 |
| 宏观新闻 | 财联社 stock_news_main_cx | — |
| 龙虎榜 | 新浪 stock_lhb_detail_daily_sina | — |
| 北向资金 | 新浪 hsgt | — |
| 增减持 | 巨潮 cninfo | — |

## 🚀 快速开始

### 环境准备

```bash
git clone https://github.com/your-name/TradingAgentsX.git
cd TradingAgentsX
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
pip install -r backend/requirements.txt
# A 股数据源依赖
pip install akshare stockstats
```

### 配置 LLM（.env）

支持 DeepSeek / MiniMax / 智谱 / 通义 / OpenAI / Anthropic 等（与上游一致），例如：

```
DEEPSEEK_API_KEY=sk-xxx
```

### 直接使用（代码方式）

```python
from tradingagents.graph.trading_graph import TradingAgentsXGraph

config = {
    "llm_provider": "deepseek",
    "deep_think_llm": "deepseek-chat",
    "quick_think_llm": "deepseek-chat",
    "market_type": "cn",          # ⬅️ A 股模式（结构化交易计划输出）
    "language": "zh-TW",
}

ta = TradingAgentsXGraph(debug=False, config=config)
final_state, signal = ta.propagate("600519", "2026-08-17")
print("评级:", signal)  # BUY / ACCUMULATE / HOLD / REDUCE / SELL / WATCH

# ⭐ 结构化交易计划（本次改造核心产出）
plan = final_state["final_trade_plan"]
print("建仓价:", plan["entry_price"])
print("止损位:", plan["stop_loss"])
print("仓位:", plan["position_pct"], "%")
print("目标价:", plan["target_price_1"], plan["target_price_2"], plan["target_price_3"])
```

### Web UI / API（Windows 一键部署）

双击 `deploy_windows.bat` 即可自动完成：建 venv → 装依赖 → 启动前后端 → 打开浏览器。

```bash
python -m backend
# POST /api/analyze
{
  "ticker": "600519",
  "market_type": "cn",
  "analysis_date": "2026-08-17",
  "language": "zh-TW",
  "deep_think_llm": "deepseek-chat",
  "quick_think_llm": "deepseek-chat"
}
```

响应中新增 `final_trade_plan` 与 `trader_trade_plan` 两个结构化字段。

## 📁 本次改造文件清单

```
tradingagents/dataflows/akshare_data.py              # ⭐ A 股数据源（多源降级链）
tradingagents/dataflows/interface.py                 # 注册 akshare vendor
tradingagents/agents/utils/astock_trade_plan.py      # ⭐ 结构化计划 schema + A股规则校验器
tradingagents/agents/utils/astock_tools.py           # A 股特色工具（实时/涨跌停/龙虎榜/北向）
tradingagents/agents/trader/trader.py                # ⭐ Trader 输出结构化交易计划
tradingagents/agents/managers/risk_manager.py        # ⭐ Risk Manager 最终结构化裁决
tradingagents/graph/signal_processing.py             # A 股六档评级提取
tradingagents/graph/setup.py                         # 传递 market_type
tradingagents/graph/trading_graph.py                 # propagate 接入结构化计划
tradingagents/graph/propagation.py                   # A 股公司名获取 + 初始状态
tradingagents/agents/utils/agent_states.py           # 状态新增结构化字段
tradingagents/default_config.py                      # market_type 配置
backend/app/models/schemas.py                        # API 支持 market_type=cn
backend/app/services/trading_service.py              # A 股 vendor 路由 + 结构化返回
backend/app/services/price_service.py                # A 股价格数据走 AkShare
tests/test_astock_e2e.py                             # 端到端测试
```

## ✅ 测试

```bash
python tests/test_astock_e2e.py
```

覆盖：真实 AkShare 数据获取 → Trader 结构化计划解析 → Risk Manager 裁决 →
SignalProcessor 评级提取 → A 股规则校验（非法计划自动修正）。

## ⚠️ 免责声明

本项目仅用于计算机科学与金融技术的研究和教育目的。系统生成的任何报告、分析或建议
均不构成实际的投资建议。金融市场存在风险，投资需谨慎。

## 🙏 致谢

- [MarkLo127/TradingAgentsX](https://github.com/MarkLo127/TradingAgentsX) - 本 fork 的上游
- [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents) - 原始项目
- [AkShare](https://akshare.akfamily.xyz/) - A 股数据源
