# -*- coding: utf-8 -*-
"""A 股特色工具：实时行情 / 涨跌停价 / 龙虎榜 / 北向资金 / ST状态。"""
from langchain_core.tools import tool
from typing import Annotated
from tradingagents.dataflows.akshare_data import (
    get_realtime_quote as _realtime,
    get_price_limit as _limit,
    get_dragon_tiger_list as _lhb,
    get_north_flow as _north,
    get_stock_status as _status,
)


@tool
def get_realtime_quote(
    symbol: Annotated[str, "A股股票代码，如 600519 / 000001"],
) -> str:
    """获取 A 股实时行情快照（最新价、涨跌幅、PE、PB、市值、换手率）。"""
    return _realtime(symbol)


@tool
def get_price_limit(
    symbol: Annotated[str, "A股股票代码，如 600519 / 000001"],
) -> str:
    """获取 A 股涨跌停价（主板±10%、创业板/科创板±20%、北交所±30%、ST±5%）。"""
    return _limit(symbol)


@tool
def get_dragon_tiger_list(
    symbol: Annotated[str, "A股股票代码，如 600519 / 000001（可空）"],
) -> str:
    """获取 A 股龙虎榜数据（最近15日）。"""
    return _lhb(symbol or None)


@tool
def get_north_flow(
    symbol: Annotated[str, "A股股票代码（可空）"],
) -> str:
    """获取 A 股北向资金流向。"""
    return _north(symbol or None)


@tool
def get_stock_status(
    symbol: Annotated[str, "A股股票代码，如 600519 / 000001"],
) -> str:
    """获取 A 股基础状态：名称、ST状态、最新价。"""
    return _status(symbol)
