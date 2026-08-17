# -*- coding: utf-8 -*-
"""
端到端测试：A 股改造后的结构化交易计划全链路。
使用 Mock LLM（不消耗真实 API），验证：
1. akshare 真实数据能喂给 trader
2. trader 输出结构化计划 → 解析 → A股规则校验
3. risk manager 最终裁决 → 结构化计划
4. SignalProcessor 从结构化计划提取 A 股评级
"""
import sys, json
sys.path.insert(0, ".")

# ---- Mock LLM ----
class MockResponse:
    def __init__(self, content):
        self.content = content

class MockLLM:
    """模拟 LLM：trader/risk_manager 返回预置的结构化计划 JSON。"""
    def __init__(self, plan_json):
        self.plan_json = plan_json

    def invoke(self, messages):
        text = f"""基于以上分析，我的交易计划如下：

```json
{json.dumps(self.plan_json, ensure_ascii=False, indent=2)}
```

以上是我的完整交易计划，请审阅。
"""
        return MockResponse(text)


def run():
    from tradingagents.agents.utils.astock_trade_plan import parse_trade_plan, validate_trade_plan, plan_to_text, TRADE_ACTIONS
    from tradingagents.agents.trader.trader import create_trader
    from tradingagents.agents.managers.risk_manager import create_risk_manager
    from tradingagents.graph.signal_processing import SignalProcessor

    print("=" * 60)
    print("测试 1：真实 akshare 数据获取")
    print("=" * 60)
    from tradingagents.dataflows.akshare_data import get_stock, get_indicator, get_realtime_quote, get_price_limit
    ticker = "600519"  # 贵州茅台
    stock_data = get_stock(ticker, "20260101", "20260817")
    indicators = get_indicator(ticker, "20260101", "20260817", 60)
    quote = get_realtime_quote(ticker)
    limit = get_price_limit(ticker)
    print(f"K线数据: {len(stock_data)} 字符, 指标: {len(indicators)} 字符")
    print(f"实时行情: {quote.splitlines()[0] if quote else 'N/A'}")
    print(f"涨跌停: {limit.splitlines()[1] if limit else 'N/A'}")

    # ---- 构造模拟 LLM 输出（交易员/风险经理） ----
    trader_plan_json = {
        "action": "买入",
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
        "rationale": "白酒龙头估值修复，技术面MACD金叉",
        "a_share_rules": "T+1交易，100股整数倍，主板10%涨跌停"
    }
    mock_trader_llm = MockLLM(trader_plan_json)

    print("\n" + "=" * 60)
    print("测试 2：Trader 结构化计划解析 + A股规则校验")
    print("=" * 60)
    state = {
        "company_of_interest": ticker,
        "investment_plan": "研究经理的初步投资计划...",
        "market_report": f"收盘价 1341.99，MA20 1325.99...\n{stock_data[:500]}",
        "sentiment_report": "市场情绪中性偏多...",
        "news_report": "茅台发布...",
        "fundamentals_report": "PE 19.77，ROE 9.53%...",
    }
    trader = create_trader(mock_trader_llm, memory=None, language="zh-TW", market_type="cn")
    # memory=None 会崩，mock memory
    class MockMemory:
        def get_memories(self, *a, **k):
            return []
    trader = create_trader(mock_trader_llm, MockMemory(), language="zh-TW", market_type="cn")
    out = trader(state)
    plan = out.get("trader_trade_plan", {})
    print(f"解析出 action={plan.get('action')} entry={plan.get('entry_price')} stop={plan.get('stop_loss')}")
    print(f"仓位={plan.get('position_pct')}% 目标1={plan.get('target_price_1')} 目标2={plan.get('target_price_2')} 目标3={plan.get('target_price_3')}")
    print(f"盈亏比={plan.get('risk_reward_ratio')}")
    assert plan.get("action") == "买入"
    assert plan.get("entry_price") == 1290.0
    assert plan.get("stop_loss") == 1240.0
    assert plan.get("position_pct") == 30
    assert plan.get("target_price_1") == 1420.0
    print("✅ Trader 结构化计划解析成功")

    print("\n" + "=" * 60)
    print("测试 3：Risk Manager 最终结构化裁决")
    print("=" * 60)
    risk_mock = MockLLM({
        "action": "增持",
        "confidence": 72,
        "entry_price": 1295.0,
        "entry_zone": "1285-1305",
        "stop_loss": 1250.0,
        "stop_loss_pct": 3.5,
        "position_pct": 25,
        "position_plan": "底仓25%，回调加仓15%",
        "target_price_1": 1400.0,
        "target_price_2": 1480.0,
        "target_price_3": 1550.0,
        "risk_reward_ratio": 2.0,
        "holding_period": "1-2个月",
        "exit_conditions": "跌破止损或财报不及预期",
        "rationale": "综合多方观点，风险可控",
        "a_share_rules": "T+1，100股整数倍"
    })
    rm = create_risk_manager(risk_mock, MockMemory(), language="zh-TW", market_type="cn")
    rm_state = {
        "company_of_interest": ticker,
        "risk_debate_state": {
            "history": "激进派：... 保守派：... 中立派：...",
            "risky_history": "", "safe_history": "", "neutral_history": "",
            "latest_speaker": "", "current_risky_response": "",
            "current_safe_response": "", "current_neutral_response": "",
            "judge_decision": "", "count": 1,
        },
        "market_report": f"收盘 1341.99\n{stock_data[:300]}",
        "news_report": "新闻...",
        "fundamentals_report": "财务...",
        "sentiment_report": "情绪...",
        "investment_plan": trader_plan_json["rationale"],
    }
    out2 = rm(rm_state)
    final_plan = out2.get("final_trade_plan", {})
    print(f"最终裁决: action={final_plan.get('action')} entry={final_plan.get('entry_price')} stop={final_plan.get('stop_loss')}")
    print(f"仓位={final_plan.get('position_pct')}% 目标1={final_plan.get('target_price_1')}")
    print(f"盈亏比={final_plan.get('risk_reward_ratio')}")
    assert final_plan.get("action") == "增持"
    print("✅ Risk Manager 结构化裁决成功")

    print("\n" + "=" * 60)
    print("测试 4：SignalProcessor A股评级提取（零 LLM 成本）")
    print("=" * 60)
    sp = SignalProcessor(quick_thinking_llm=None)
    signal = sp.process_signal("...", trade_plan=final_plan)
    print(f"从结构化计划提取评级: {signal}")
    assert signal == "ACCUMULATE"
    # 文本模式
    signal2 = sp.process_signal("最终交易建议：买入，目标价1420")
    print(f"从文本提取评级: {signal2}")
    assert signal2 == "BUY"
    print("✅ SignalProcessor 评级提取成功")

    print("\n" + "=" * 60)
    print("测试 5：A股规则校验（止损>建仓价的非法计划自动修正）")
    print("=" * 60)
    bad_plan = {
        "action": "买入", "entry_price": 100.0, "stop_loss": 110.0,  # 非法：止损>建仓
        "target_price_1": 90.0,  # 非法：目标<建仓
        "position_pct": 150,  # 非法：仓位>100
    }
    fixed, warnings = validate_trade_plan(bad_plan, "600519", current_price=100.0)
    print(f"修正后: entry={fixed['entry_price']} stop={fixed['stop_loss']} 目标1={fixed['target_price_1']} 仓位={fixed['position_pct']}")
    for w in warnings:
        print(f"  ⚠️ {w}")
    assert fixed["stop_loss"] < fixed["entry_price"]
    assert fixed["target_price_1"] > fixed["entry_price"]
    assert fixed["position_pct"] == 100.0
    print("✅ A股规则校验成功")

    print("\n🎉 全部端到端测试通过！")


if __name__ == "__main__":
    run()
