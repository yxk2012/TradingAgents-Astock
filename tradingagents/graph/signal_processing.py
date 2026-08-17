# -*- coding: utf-8 -*-
# TradingAgentsX/graph/signal_processing.py

from langchain_openai import ChatOpenAI

# A 股评级体系（比原版 Buy/Sell/Hold 更细，适合 A 股持仓决策）
A_SHARE_RATINGS = ["买入", "增持", "持有", "减持", "卖出", "观望"]
RATING_MAP = {
    "买入": "BUY", "增持": "ACCUMULATE", "持有": "HOLD",
    "减持": "REDUCE", "卖出": "SELL", "观望": "WATCH",
}


class SignalProcessor:
    """
    處理交易信號以提取可執行的決策。

    A 股改造：
    - 若输入包含结构化交易计划（final_trade_plan），直接提取 action，不消耗 LLM
    - 否则用 LLM 从文本提取评级（支持 A 股六档：买入/增持/持有/减持/卖出/观望）
    """

    def __init__(self, quick_thinking_llm: ChatOpenAI):
        """
        使用一個 LLM 進行初始化以進行處理。

        Args:
            quick_thinking_llm (ChatOpenAI): 用於提取決策的語言模型。
        """
        self.quick_thinking_llm = quick_thinking_llm

    def process_signal(self, full_signal: str, trade_plan: dict = None) -> str:
        """
        處理完整的交易信號以提取核心決策。

        Args:
            full_signal (str): 完整的交易信號文本。
            trade_plan (dict): 可選，結構化交易計畫（A股模式）。

        Returns:
            str: 提取出的決策（BUY / ACCUMULATE / HOLD / REDUCE / SELL / WATCH）。
        """
        # 优先从结构化计划提取（零 LLM 成本、最可靠）
        if trade_plan and trade_plan.get("action"):
            action = str(trade_plan["action"]).strip()
            for rating in A_SHARE_RATINGS:
                if rating in action:
                    return RATING_MAP[rating]
            if action in RATING_MAP:
                return RATING_MAP[action]
            if "买" in action:
                return "BUY"
            if "卖" in action:
                return "SELL"
            if "持" in action:
                return "HOLD"
            if "观" in action:
                return "WATCH"
            return action.upper()

        if not full_signal:
            return "HOLD"

        # 从文本提取：尝试找中文评级
        for rating in A_SHARE_RATINGS:
            if rating in full_signal:
                return RATING_MAP[rating]

        # 从文本提取：尝试找英文
        for en_rating in ("BUY", "SELL", "HOLD"):
            if en_rating in full_signal.upper():
                return en_rating

        # 最后用 LLM 提取
        messages = [
            (
                "system",
                "您是一位高效的助理，旨在分析一份交易決策報告。您的任務是提取投資決策。"
                "請僅輸出以下六個詞之一：买入（BUY）、增持（ACCUMULATE）、持有（HOLD）、"
                "减持（REDUCE）、卖出（SELL）、观望（WATCH）。"
                "不要添加任何額外的文本或資訊。",
            ),
            ("human", full_signal[:8000]),
        ]
        try:
            result = self.quick_thinking_llm.invoke(messages).content
            for rating in A_SHARE_RATINGS:
                if rating in str(result):
                    return RATING_MAP[rating]
            for en_rating in ("ACCUMULATE", "BUY", "REDUCE", "SELL", "HOLD", "WATCH"):
                if en_rating in str(result).upper():
                    return en_rating
            return "HOLD"
        except Exception as e:  # noqa: BLE001
            print(f"[SignalProcessor] LLM 提取失败，默认 HOLD: {e}")
            return "HOLD"
