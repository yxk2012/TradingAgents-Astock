# -*- coding: utf-8 -*-
"""
TradingAgents-Astock 命令行入口（A 股结构化交易计划）

用法:
    python run_astock.py                          # 默认分析 600519 贵州茅台
    python run_astock.py 000001                   # 指定股票代码（平安银行）
    python run_astock.py 300750 2026-08-17        # 指定代码 + 交易日
    python run_astock.py 600519 --llm deepseek-chat

依赖:
    - .env 文件中配置 LLM API Key（见 .env.example）
    - 首次运行会自动拉取 AkShare 数据（免费，无需 Key）
"""
import sys
import json
import argparse
from dotenv import load_dotenv

load_dotenv(override=True)

from tradingagents.graph.trading_graph import TradingAgentsXGraph
from tradingagents.default_config import DEFAULT_CONFIG


def parse_args():
    parser = argparse.ArgumentParser(description="TradingAgents-Astock A股分析")
    parser.add_argument("ticker", nargs="?", default="600519", help="A股代码，默认 600519 (贵州茅台)")
    parser.add_argument("trade_date", nargs="?", default=None, help="交易日 YYYY-MM-DD，默认最近交易日")
    parser.add_argument("--llm", default="deepseek-chat", help="LLM 模型名，默认 deepseek-chat")
    parser.add_argument("--provider", default="deepseek", help="LLM 提供商: deepseek/zhipu/dashscope/openai/anthropic")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式交易计划")
    return parser.parse_args()


def main():
    args = parse_args()
    ticker = args.ticker.strip()
    trade_date = args.trade_date or "2026-08-17"

    # 构造配置：A 股模式 + 指定 LLM
    config = DEFAULT_CONFIG.copy()
    config["llm_provider"] = args.provider
    config["deep_think_llm"] = args.llm
    config["quick_think_llm"] = args.llm
    config["market_type"] = "cn"      # ⬅️ A 股模式：输出结构化交易计划
    config["language"] = "zh-TW"

    # 为常见国产 LLM 设置正确的 API base_url（必须覆盖：默认值指向 Anthropic）
    _BASE_URLS = {
        "deepseek": "https://api.deepseek.com/v1",
        "zhipu": "https://open.bigmodel.cn/api/paas/v4",
        "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "openai": "https://api.openai.com/v1",
    }
    if args.provider in _BASE_URLS:
        config["backend_url"] = _BASE_URLS[args.provider]

    print(f"🚀 TradingAgents-Astock 开始分析: {ticker} (交易日 {trade_date})")
    print(f"   LLM: {args.provider}/{args.llm} | 市场: A股(cn)")
    print("-" * 60)

    ta = TradingAgentsXGraph(debug=False, config=config)
    final_state, signal = ta.propagate(ticker, trade_date)

    # 结构化交易计划（本次改造核心产出）
    plan = final_state.get("final_trade_plan") or {}

    print("\n" + "=" * 60)
    print(f"📊 分析结果: {ticker} ({final_state.get('company_name', ticker)})")
    print(f"评级信号: {signal}  (BUY/ACCUMULATE/HOLD/REDUCE/SELL/WATCH)")
    print("=" * 60)

    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return

    if plan:
        print(f"\n📈 结构化交易计划:")
        print(f"   操作: {plan.get('action', '-')}  (置信度 {plan.get('confidence', '-')}%)")
        print(f"   建仓价: {plan.get('entry_price', '-')}  (区间 {plan.get('entry_zone', '-')})")
        print(f"   止损位: {plan.get('stop_loss', '-')}  (-{plan.get('stop_loss_pct', '-')}%)")
        print(f"   仓位: {plan.get('position_pct', '-')}%")
        print(f"   建仓计划: {plan.get('position_plan', '-')}")
        print(f"   目标价: {plan.get('target_price_1', '-')} / {plan.get('target_price_2', '-')} / {plan.get('target_price_3', '-')}")
        print(f"   盈亏比: {plan.get('risk_reward_ratio', '-')}")
        print(f"   持有期: {plan.get('holding_period', '-')}")
        print(f"   退出条件: {plan.get('exit_conditions', '-')}")
        print(f"   决策理由: {plan.get('rationale', '-')}")
        print(f"   A股规则: {plan.get('a_share_rules', '-')}")
    else:
        print(f"\n⚠️ 未获得结构化交易计划（可能是 LLM 输出异常），最终决策文本:")
        print(final_state.get("final_trade_decision", "(空)"))

    print("\n" + "=" * 60)
    print("⚠️ 免责声明：以上仅为 AI 分析，不构成投资建议。股市有风险，入市需谨慎。")


if __name__ == "__main__":
    main()
