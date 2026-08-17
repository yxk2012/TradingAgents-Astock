# -*- coding: utf-8 -*-
import time
import json
from tradingagents.agents.utils.output_filter import fix_common_llm_errors, validate_and_warn
from tradingagents.agents.utils.prompts import get_risk_manager_prompt, get_language_closing_instruction
from tradingagents.agents.utils.astock_trade_plan import (
    TRADE_PLAN_TEMPLATE, TRADE_ACTIONS, parse_trade_plan,
    validate_trade_plan, plan_to_text,
)


def create_risk_manager(llm, memory, language: str = "zh-TW", market_type: str = "cn"):
    """
    建立一個風險管理員（裁判）節點（A 股改造版）。

    与上游差异：风险经理的最终决策同样输出结构化交易计划（JSON），
    作为全流程的最终裁决，供 SignalProcessor / 后端 API 直接消费。
    """
    def risk_manager_node(state) -> dict:
        """風險管理員節點的執行函式。"""
        company_name = state["company_of_interest"]
        risk_debate_state = state["risk_debate_state"]
        history = risk_debate_state["history"]
        
        market_research_report = state["market_report"]
        news_report = state["news_report"]
        fundamentals_report = state["fundamentals_report"]
        sentiment_report = state["sentiment_report"]
        trader_plan = state["investment_plan"]

        curr_situation = f"{market_research_report}\n\n{sentiment_report}\n\n{news_report}\n\n{fundamentals_report}"
        
        past_memories = memory.get_memories(curr_situation, n_matches=2)
        past_memory_str = ""
        for i, rec in enumerate(past_memories, 1):
            recommendation = rec["recommendation"]
            past_memory_str += recommendation + "\n\n"

        # Get language-specific prompt
        base_prompt = get_risk_manager_prompt(language)
        lang_closing = get_language_closing_instruction(language)

        if language == "en":
            if market_type == "cn":
                prompt = f"""{base_prompt}

【Available Information】
- Past Reflections: "{past_memory_str}"
- Trader Plan: {trader_plan}
- Debate History: {history}

**CRITICAL**: You MUST output the FINAL structured trading plan in JSON format (inside ```json code block).
{TRADE_PLAN_TEMPLATE}
Your decision is the FINAL verdict of the whole pipeline — be decisive.

{lang_closing}"""
            else:
                prompt = f"""{base_prompt}

【Available Information】
- Past Reflections: "{past_memory_str}"
- Trader Plan: {trader_plan}
- Debate History: {history}

Please provide your risk management decision report.

{lang_closing}"""
        else:
            if market_type == "cn":
                prompt = f"""{base_prompt}

【可用資訊】
- 過去反思："{past_memory_str}"
- 交易員計畫：{trader_plan}
- 辯論歷史：{history}

**重要**：您必須輸出最終的結構化交易計劃（JSON 格式，放在 ```json 程式碼區塊內）。
{TRADE_PLAN_TEMPLATE}
您的決策是整條管線的最終裁決，請果斷明確。

{lang_closing}"""
            else:
                prompt = f"""{base_prompt}

【可用資訊】
- 過去反思："{past_memory_str}"
- 交易員計畫：{trader_plan}
- 辯論歷史：{history}

請提供您的風險管理決策報告。

{lang_closing}"""

        response = llm.invoke(prompt)
        
        response.content = fix_common_llm_errors(response.content)
        validate_and_warn(response.content, "Risk_Manager")

        content = response.content

        # ---- A 股模式：解析 + 校验最终结构化计划 ----
        final_plan = None
        if market_type == "cn":
            try:
                plan = parse_trade_plan(content)
                current_price = None
                import re as _re
                m = _re.search(r"(?:收盘|Close)[^\d]*([\d.]+)", market_research_report or "")
                if m:
                    try:
                        current_price = float(m.group(1))
                    except ValueError:
                        current_price = None
                plan, warnings = validate_trade_plan(plan, company_name, current_price=current_price)
                final_plan = plan
                plan_text = plan_to_text(plan)
                content = content + "\n\n【最终结构化交易计划】\n" + plan_text
                if warnings:
                    content += "\n【规则修正警告】\n" + "\n".join(f"- {w}" for w in warnings)
                response.content = content
            except Exception as e:  # noqa: BLE001
                print(f"[risk_manager] 结构化计划解析失败，回退文本模式: {e}")

        new_risk_debate_state = {
            "judge_decision": response.content,
            "history": risk_debate_state["history"],
            "risky_history": risk_debate_state["risky_history"],
            "safe_history": risk_debate_state["safe_history"],
            "neutral_history": risk_debate_state["neutral_history"],
            "latest_speaker": "Judge",
            "current_risky_response": risk_debate_state["current_risky_response"],
            "current_safe_response": risk_debate_state["current_safe_response"],
            "current_neutral_response": risk_debate_state["current_neutral_response"],
            "count": risk_debate_state["count"],
        }

        ret = {
            "risk_debate_state": new_risk_debate_state,
            "final_trade_decision": response.content,
        }
        if final_plan is not None:
            ret["final_trade_plan"] = final_plan
        return ret

    return risk_manager_node
