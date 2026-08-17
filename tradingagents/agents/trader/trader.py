# -*- coding: utf-8 -*-
import functools
import time
import json
from tradingagents.agents.utils.prompts import get_trader_prompt, get_language_closing_instruction
from tradingagents.agents.utils.astock_trade_plan import (
    TRADE_PLAN_TEMPLATE, TRADE_ACTIONS, parse_trade_plan,
    validate_trade_plan, plan_to_text,
)


def create_trader(llm, memory, language: str = "zh-TW", market_type: str = "cn"):
    """
    建立一個交易員節點（A 股改造版）。

    与上游差异：交易員必须输出结构化交易计划（JSON），
    包含 建仓价 / 止损位 / 仓位 / 目标价 / 盈亏比 等字段，
    并在返回前用 A 股规则（涨跌停/T+1/手数/ST）校验修正。

    Args:
        llm: 用於生成決策的語言模型。
        memory: 儲存過去情況和反思的記憶體物件。
        language: 報告語言 ('en' 或 'zh-TW')
        market_type: 市場類型 ('cn' = A 股结构化输出, 其他 = 原版文本输出)

    Returns:
        function: 一個代表交易員節點的函式。
    """

    def trader_node(state, name):
        """交易員節點的執行函式。"""
        company_name = state["company_of_interest"]
        investment_plan = state["investment_plan"]
        market_research_report = state["market_report"]
        sentiment_report = state["sentiment_report"]
        news_report = state["news_report"]
        fundamentals_report = state["fundamentals_report"]

        curr_situation = f"{market_research_report}\n\n{sentiment_report}\n\n{news_report}\n\n{fundamentals_report}"
        
        past_memories = memory.get_memories(curr_situation, n_matches=2)
        past_memory_str = ""
        if past_memories:
            for i, rec in enumerate(past_memories, 1):
                recommendation = rec["recommendation"]
                past_memory_str += recommendation + "\n\n"
        else:
            past_memory_str = "No past memories found." if language == "en" else "找不到過去的記憶。"

        # Get language-specific prompt
        base_prompt = get_trader_prompt(language)
        lang_closing = get_language_closing_instruction(language)

        if language == "en":
            if market_type == "cn":
                # A 股结构化输出（英文版）
                prompt = f"""{base_prompt}

【Available Information】
- Investment Plan: {investment_plan}
- Past Reflections: {past_memory_str}

**CRITICAL**: You MUST output a structured trading plan in JSON format (inside ```json code block).
{TRADE_PLAN_TEMPLATE}

{lang_closing}"""

                system_msg = f"""You are a trading agent analyzing A-share (Chinese stock market) data to make investment decisions.
You MUST provide a structured trading plan with entry price, stop loss, position size, and target prices.
Output your plan as a JSON object inside a ```json code block.
A-share rules you MUST respect:
- T+1: shares bought today can only be sold the next trading day
- Price limit: main board ±10%, ChiNext/STAR ±20%, BSE ±30%, ST stocks ±5%
- Minimum lot: 100 shares (1 lot)
- Stop loss must be BELOW entry price; target prices must be ABOVE entry price
- Position size 1-100%

{lang_closing}"""
            else:
                prompt = f"""{base_prompt}

【Available Information】
- Investment Plan: {investment_plan}
- Past Reflections: {past_memory_str}

**IMPORTANT**: End your response with "Final Trading Proposal: **Buy/Hold/Sell**"!

{lang_closing}"""

                system_msg = f"""You are a trading agent analyzing market data to make investment decisions. Based on your analysis, provide specific Buy, Sell, or Hold recommendations. End with a firm decision by always ending your response with "Final Trading Proposal: **Buy/Hold/Sell**" to confirm your recommendation. Don't forget to leverage lessons from past decisions to learn from mistakes. Here are some reflections from similar situations: {past_memory_str}

{lang_closing}"""
        else:
            if market_type == "cn":
                # A 股结构化输出（繁体中文版）
                prompt = f"""{base_prompt}

【可用資訊】
- 投資計畫：{investment_plan}
- 過去反思：{past_memory_str}

**重要**：您必須輸出結構化交易計劃（JSON 格式，放在 ```json 程式碼區塊內）。
{TRADE_PLAN_TEMPLATE}

{lang_closing}"""

                system_msg = f"""您是一位分析 A 股市場數據以做出投資決策的交易代理。
您必須輸出結構化交易計劃，包含 建倉價 / 止損位 / 倉位 / 目標價 / 盈虧比 等欄位。
請以 JSON 物件格式輸出，放在 ```json 程式碼區塊內。

您必須遵守的 A 股規則：
- T+1 制度：當日買入的股票次一交易日才能賣出
- 漲跌幅限制：主板 ±10%、創業板/科創板 ±20%、北交所 ±30%、ST ±5%
- 最小交易單位：100 股（1 手）
- 止損位必須低於建倉價；目標價必須高於建倉價
- 建議倉位 1-100%

{lang_closing}"""
            else:
                prompt = f"""{base_prompt}

【可用資訊】
- 投資計畫：{investment_plan}
- 過去反思：{past_memory_str}

**重要**：請以「最終交易提案：**買入/持有/賣出**」結束回應！

{lang_closing}"""

                system_msg = f"""您是一位分析市場數據以做出投資決策的交易代理。根據您的分析，提供具體的買入、賣出或持有建議。以堅定的決策結束，並始終以「最終交易提案：**買入/持有/賣出**」來結束您的回應，以確認您的建議。不要忘記利用過去決策的教訓來從錯誤中學習。以下是您在類似情況下交易的一些反思：{past_memory_str}

{lang_closing}"""

        messages = [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": prompt},
        ]

        result = llm.invoke(messages)
        content = result.content

        # ---- A 股模式：解析 + 校验结构化交易计划 ----
        if market_type == "cn":
            try:
                plan = parse_trade_plan(content)
                current_price = None
                # 尝试从市场分析报告中提取最新收盘价（粗略）
                import re as _re
                m = _re.search(r"(?:收盘|Close)[^\d]*([\d.]+)", market_research_report or "")
                if m:
                    try:
                        current_price = float(m.group(1))
                    except ValueError:
                        current_price = None
                plan, warnings = validate_trade_plan(plan, company_name, current_price=current_price)
                structured = plan
                plan_text = plan_to_text(plan)
                # 把结构化 JSON 追加到正文，方便下游/用户阅读
                content = content + "\n\n【结构化交易计划】\n" + plan_text
                if warnings:
                    content += "\n【规则修正警告】\n" + "\n".join(f"- {w}" for w in warnings)
                result.content = content
                trader_plan = plan
            except Exception as e:  # noqa: BLE001
                print(f"[trader] 结构化计划解析失败，回退文本模式: {e}")
                trader_plan = None
        else:
            trader_plan = None

        ret = {
            "messages": [result],
            "trader_investment_plan": result.content,
            "sender": name,
        }
        if trader_plan is not None:
            ret["trader_trade_plan"] = trader_plan
        return ret

    return functools.partial(trader_node, name="Trader")
