# -*- coding: utf-8 -*-
"""
A 股交易规则与结构化交易计划（TradingAgentsX A 股改造核心）。

解决原版问题：TradingAgents/TradingAgentsX 只输出 Buy/Hold/Sell 文本，
没有结构化的建仓价 / 止损位 / 仓位 / 目标价，无法直接用于实盘执行。

本模块：
1. 定义 A 股结构化交易计划 schema（pydantic + 纯 dict 双模式，避免强依赖）
2. 提供 A 股交易规则（T+1、涨跌停、最小手数、ST 限制）
3. 提供「计划校验器」：LLM 输出的计划必须通过规则校验，非法值自动修正/警告
4. 提供从 LLM 自由文本解析结构化计划的解析器（JSON 优先，正则兜底）
"""
import json
import re
from typing import Any, Dict, List, Optional, Tuple

# ============================================================
# A 股交易规则常量
# ============================================================

class ARule:
    """A 股交易规则。"""

    # 最小交易单位：100 股（1 手）
    MIN_LOT = 100

    # 涨跌幅限制（按代码前缀）
    @staticmethod
    def limit_pct(ticker: str, is_st: bool = False) -> float:
        t = str(ticker).strip().upper()
        if is_st:
            return 0.05
        if t.startswith(("30", "68")):
            return 0.20
        if t.startswith(("8", "4", "92")):
            return 0.30
        return 0.10

    @staticmethod
    def is_st_ticker(ticker: str) -> bool:
        """根据代码前缀判断是否大概率 ST（30/68 开头不是 ST 板，但稳妥起见由外部传入名称判断）。"""
        return False

    @staticmethod
    def market_of(ticker: str) -> str:
        t = str(ticker).strip().upper()
        if t.startswith(("6", "9", "5")):
            return "SH"
        if t.startswith(("0", "2", "3")):
            return "SZ"
        return "BJ"

    # T+1：当日买入次日才能卖出
    T_PLUS_1 = "T+1 制度：当日买入的股票次一交易日才能卖出，计划必须考虑这一点"

    # 价格最小变动单位：0.01 元
    PRICE_TICK = 0.01

    @staticmethod
    def round_price(p: float) -> float:
        return round(p / ARule.PRICE_TICK) * ARule.PRICE_TICK


# ============================================================
# 结构化交易计划 schema
# ============================================================

TRADE_ACTIONS = ["买入", "增持", "持有", "减持", "卖出", "观望"]

# 输出计划模板（提示词里用，确保 LLM 输出统一结构）
TRADE_PLAN_TEMPLATE = """
请输出结构化交易计划，必须包含以下字段（JSON 格式，放在 ```json 代码块内）：

{
  "action": "买入|增持|持有|减持|卖出|观望",
  "confidence": 0-100 的整数（信心指数）,
  "entry_price": 建仓价（数字，元）,
  "entry_zone": "建仓区间描述（如 12.50-13.00）",
  "stop_loss": 止损位（数字，元）,
  "stop_loss_pct": 止损幅度百分比（数字）,
  "position_pct": 建议仓位占总投资比例（数字，百分比 0-100）,
  "position_plan": "分批建仓计划（如 底仓30%+回调加仓20%）",
  "target_price_1": 第一目标价（数字，元）,
  "target_price_2": 第二目标价（数字，元）,
  "target_price_3": 第三目标价（数字，元）,
  "target_pct_1": 第一目标对应涨幅百分比（数字）,
  "risk_reward_ratio": 盈亏比（数字，如 2.5）,
  "holding_period": "预期持有周期（如 1-3 个月）",
  "exit_conditions": "退出条件描述",
  "rationale": "决策理由（简要）",
  "a_share_rules": "A股规则合规说明（T+1/涨跌停/手数）"
}
"""


def empty_trade_plan() -> Dict[str, Any]:
    """空交易计划模板。"""
    return {
        "action": None,
        "confidence": None,
        "entry_price": None,
        "entry_zone": None,
        "stop_loss": None,
        "stop_loss_pct": None,
        "position_pct": None,
        "position_plan": None,
        "target_price_1": None,
        "target_price_2": None,
        "target_price_3": None,
        "target_pct_1": None,
        "risk_reward_ratio": None,
        "holding_period": None,
        "exit_conditions": None,
        "rationale": None,
        "a_share_rules": None,
    }


# ============================================================
# 解析器：从 LLM 输出提取结构化计划
# ============================================================

def parse_trade_plan(text: str) -> Dict[str, Any]:
    """
    从 LLM 输出文本解析结构化交易计划。
    优先级：```json 代码块 > 独立 JSON 对象 > 键值对正则兜底。
    """
    plan = empty_trade_plan()
    if not text:
        return plan

    # 1. 提取 ```json ... ``` 代码块
    json_block = re.search(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL)
    if not json_block:
        json_block = re.search(r"```\s*(\{.*?\})\s*```", text, re.DOTALL)
    if not json_block:
        # 2. 独立 JSON 对象（从第一个 { 到最后一个 }）
        json_block = re.search(r"\{.*\}", text, re.DOTALL)

    if json_block:
        try:
            data = json.loads(json_block.group(1))
            if isinstance(data, dict):
                for k in plan:
                    if k in data and data[k] is not None:
                        plan[k] = data[k]
                return plan
        except json.JSONDecodeError:
            pass

    # 3. 键值对正则兜底（中文键名）
    kv_patterns = {
        "action": r"(?:action|操作建议|评级)\s*[:：]\s*([^\n，,。]+)",
        "entry_price": r"(?:entry_price|建仓价|买入价)\s*[:：]\s*([\d.]+)",
        "stop_loss": r"(?:stop_loss|止损位|止损价)\s*[:：]\s*([\d.]+)",
        "position_pct": r"(?:position_pct|仓位|建议仓位)\s*[:：]\s*(\d+(?:\.\d+)?)",
        "target_price_1": r"(?:target_price_1|第一目标价|目标价1)\s*[:：]\s*([\d.]+)",
        "target_price_2": r"(?:target_price_2|第二目标价|目标价2)\s*[:：]\s*([\d.]+)",
        "target_price_3": r"(?:target_price_3|第三目标价|目标价3)\s*[:：]\s*([\d.]+)",
    }
    for key, pattern in kv_patterns.items():
        m = re.search(pattern, text)
        if m:
            plan[key] = m.group(1).strip()

    # action 归一化
    if plan.get("action"):
        a = str(plan["action"]).strip()
        for act in TRADE_ACTIONS:
            if act in a:
                plan["action"] = act
                break
        else:
            if "买" in a:
                plan["action"] = "买入"
            elif "卖" in a:
                plan["action"] = "卖出"
            elif "持" in a:
                plan["action"] = "持有"
            elif "观" in a:
                plan["action"] = "观望"
            else:
                plan["action"] = a

    # 数值字段转 float
    for key in ("entry_price", "stop_loss", "position_pct",
                "target_price_1", "target_price_2", "target_price_3",
                "target_pct_1", "risk_reward_ratio"):
        v = plan.get(key)
        if v is not None and v != "":
            try:
                plan[key] = float(str(v).replace("元", "").replace("¥", "").replace("%", "").strip())
            except ValueError:
                plan[key] = None
    if plan.get("confidence") is not None:
        try:
            plan["confidence"] = int(str(plan["confidence"]).strip())
        except ValueError:
            plan["confidence"] = None
    return plan


# ============================================================
# 计划校验器：A 股规则约束
# ============================================================

def validate_trade_plan(plan: Dict[str, Any], ticker: str = "",
                        current_price: Optional[float] = None,
                        is_st: bool = False) -> Tuple[Dict[str, Any], List[str]]:
    """
    校验/修正结构化交易计划，返回 (修正后的计划, 警告列表)。

    校验规则：
    - 止损 < 建仓价 < 目标价（买入方向）
    - 涨跌停约束：止损/目标价不得超出当日涨跌停范围（超出则修正为边界）
    - 仓位 1-100
    - 盈亏比 >= 1（低于则警告）
    """
    warnings: List[str] = []
    p = dict(plan)

    limit_pct = ARule.limit_pct(ticker, is_st) if ticker else 0.10
    limit_up = limit_down = None
    if current_price and current_price > 0:
        limit_up = round(current_price * (1 + limit_pct), 2)
        limit_down = round(current_price * (1 - limit_pct), 2)

    # 仓位约束
    pos = p.get("position_pct")
    if pos is not None:
        try:
            pos = float(pos)
            if pos <= 0:
                p["position_pct"] = None
                warnings.append("仓位必须 > 0，已清空")
            elif pos > 100:
                p["position_pct"] = 100.0
                warnings.append("仓位超过 100%，已修正为 100%")
        except (TypeError, ValueError):
            p["position_pct"] = None
            warnings.append("仓位格式非法，已清空")

    # 价格关系（买入方向）
    entry, stop, t1, t2, t3 = (
        p.get("entry_price"), p.get("stop_loss"),
        p.get("target_price_1"), p.get("target_price_2"), p.get("target_price_3"),
    )

    def _num(v):
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    entry, stop = _num(entry), _num(stop)
    t1, t2, t3 = _num(t1), _num(t2), _num(t3)

    if entry and stop and stop >= entry:
        warnings.append(f"止损位 {stop} 应低于建仓价 {entry}（买入方向），已修正为建仓价的 95%")
        p["stop_loss"] = ARule.round_price(entry * 0.95)
        stop = p["stop_loss"]

    if entry and t1 and t1 <= entry:
        warnings.append(f"第一目标价 {t1} 应高于建仓价 {entry}（买入方向），已修正为建仓价的 110%")
        p["target_price_1"] = ARule.round_price(entry * 1.10)
        t1 = p["target_price_1"]

    # 涨跌停约束（只约束「近端」价位：建仓价与止损位；远端目标价允许超出当日涨停）
    if limit_up and limit_down:
        for key, val in (("stop_loss", stop), ("entry_price", entry)):
            if val is None:
                continue
            if val < limit_down:
                p[key] = ARule.round_price(limit_down)
                warnings.append(f"{key} {val} 低于跌停价 {limit_down}，已修正为跌停价")
            if val > limit_up:
                p[key] = ARule.round_price(limit_up)
                warnings.append(f"{key} {val} 高于涨停价 {limit_up}，已修正为涨停价")
        # 目标价应高于涨停价（避免出现「目标价低于涨停价」的明显矛盾），但不强制等于涨停价
        for key, val in (("target_price_1", t1), ("target_price_2", t2), ("target_price_3", t3)):
            if val is not None and entry is not None and val < entry:
                warnings.append(f"{key} {val} 低于建仓价 {entry}，已修正为建仓价的 105%")
                p[key] = ARule.round_price(entry * 1.05)

    # 盈亏比
    if entry and stop and t1:
        rr = (t1 - entry) / (entry - stop) if (entry - stop) > 0 else None
        if rr is not None:
            p["risk_reward_ratio"] = round(rr, 2)
            if rr < 1.0:
                warnings.append(f"盈亏比 {rr:.2f} < 1，风险收益不匹配，建议调整止损或目标价")

    return p, warnings


def plan_to_text(plan: Dict[str, Any]) -> str:
    """把结构化计划转成紧凑文本（用于报告/日志）。"""
    lines = []
    if plan.get("action"):
        lines.append(f"操作建议: {plan['action']}")
    if plan.get("confidence") is not None:
        lines.append(f"信心指数: {plan['confidence']}/100")
    if plan.get("entry_price") is not None:
        lines.append(f"建仓价: {plan['entry_price']}")
    if plan.get("entry_zone"):
        lines.append(f"建仓区间: {plan['entry_zone']}")
    if plan.get("stop_loss") is not None:
        lines.append(f"止损位: {plan['stop_loss']}")
    if plan.get("stop_loss_pct") is not None:
        lines.append(f"止损幅度: {plan['stop_loss_pct']}%")
    if plan.get("position_pct") is not None:
        lines.append(f"建议仓位: {plan['position_pct']}%")
    if plan.get("position_plan"):
        lines.append(f"分批建仓: {plan['position_plan']}")
    for i in (1, 2, 3):
        key = f"target_price_{i}"
        if plan.get(key) is not None:
            lines.append(f"目标价{i}: {plan[key]}")
    if plan.get("risk_reward_ratio") is not None:
        lines.append(f"盈亏比: {plan['risk_reward_ratio']}")
    if plan.get("holding_period"):
        lines.append(f"持有周期: {plan['holding_period']}")
    if plan.get("exit_conditions"):
        lines.append(f"退出条件: {plan['exit_conditions']}")
    if plan.get("rationale"):
        lines.append(f"决策理由: {plan['rationale']}")
    if plan.get("a_share_rules"):
        lines.append(f"A股规则: {plan['a_share_rules']}")
    return "\n".join(lines)


if __name__ == "__main__":
    # 自检
    sample = '''```json
{
  "action": "买入",
  "confidence": 75,
  "entry_price": 12.8,
  "entry_zone": "12.50-13.00",
  "stop_loss": 11.5,
  "position_pct": 30,
  "position_plan": "底仓30%，回调至MA20加仓20%",
  "target_price_1": 15.0,
  "target_price_2": 17.5,
  "target_price_3": 20.0,
  "risk_reward_ratio": 2.8,
  "holding_period": "1-3个月",
  "exit_conditions": "跌破止损或达到目标价2",
  "rationale": "基本面改善+技术面突破",
  "a_share_rules": "T+1交易，100股整数倍"
}
```'''
    parsed = parse_trade_plan(sample)
    print("解析结果:", json.dumps(parsed, ensure_ascii=False, indent=2))
    validated, warnings = validate_trade_plan(parsed, "600519", current_price=12.8)
    print("\n警告:", warnings)
    print("\n计划文本:\n", plan_to_text(validated))
