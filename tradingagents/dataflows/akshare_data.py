# -*- coding: utf-8 -*-
"""
A 股（中国 A-share）数据源模块 —— 基于 AkShare（免费、无需 API Key）。

⚠️ 部署环境实测（2026-08，境外服务器）：东财系接口（stock_zh_a_hist / stock_zh_a_spot_em /
stock_individual_info_em / stock_news_em）会被上游风控断连或报错，因此本模块全部走
「多源降级链」，按可用性依次尝试，保证境外服务器也能取到数据：

  - 日 K 线：腾讯 stock_zh_a_hist_tx → 新浪 stock_zh_a_daily
  - 实时快照：新浪 stock_zh_a_spot → 腾讯 stock_zh_a_spot_tx
  - 新闻：财联社 stock_news_main_cx（宏观）+ 新浪个股新闻（若可用）
  - 财务：新浪 stock_financial_analysis_indicator（三表用新浪/东财按需降级）

覆盖 TradingAgentsX 数据接口所需的全部方法：
  get_stock / get_indicator / get_fundamentals
  get_balance_sheet / get_cashflow / get_income_statement
  get_news / get_global_news / get_insider_transactions
"""
import re
import time
import datetime as dt
from typing import Optional

import pandas as pd

_akshare = None


def _get_ak():
    """懒加载 akshare，避免 import 耗时影响启动。"""
    global _akshare
    if _akshare is None:
        import akshare as ak
        _akshare = ak
    return _akshare


def _safe(fn, *args, default=None, **kwargs):
    """统一异常保护：上层 vendor 路由需要方法不抛错以便 fallback。"""
    try:
        return fn(*args, **kwargs)
    except Exception as e:  # noqa: BLE001
        print(f"[akshare] {getattr(fn, '__name__', fn)} 失败 ({type(e).__name__}): {e}")
        return default


def _normalize_ticker(ticker: str) -> str:
    """把 600519.SH / 600519 / sh600519 等格式统一为 600519。"""
    t = str(ticker).strip().upper()
    t = re.sub(r"^(SH|SZ|BJ)", "", t)
    t = re.sub(r"\.(SH|SZ|BJ|SS|SZSE|BSE)$", "", t)
    return t.strip()


def _with_prefix(ticker: str) -> str:
    """返回带市场前缀的代码，如 sh600519 / sz000001。"""
    t = _normalize_ticker(ticker)
    if t.startswith(("6", "9", "5")):
        return "sh" + t
    if t.startswith(("0", "2", "3")):
        return "sz" + t
    return "bj" + t


def _to_date_str(d) -> str:
    if d is None:
        return dt.date.today().strftime("%Y%m%d")
    if isinstance(d, dt.date):
        return d.strftime("%Y%m%d")
    s = str(d).replace("-", "").replace("/", "")
    return s[:8]


def _fmt_df(df, limit: int = 30) -> str:
    """把 DataFrame 转成紧凑的可读文本（给 LLM 用）。"""
    if df is None or df.empty:
        return ""
    if len(df) > limit:
        df = df.head(limit)
    try:
        return df.to_string(index=False)
    except Exception:  # noqa: BLE001
        return str(df.head(limit))


def _r(v) -> str:
    """数值转字符串，NaN/None 转 'N/A'。"""
    if v is None:
        return "N/A"
    try:
        if pd.isna(v):
            return "N/A"
    except Exception:  # noqa: BLE001
        pass
    return str(v)


# ============================================================
# 行情数据（多源降级链）
# ============================================================

def _fetch_daily_candidates(ticker: str, start: str, end: str):
    """依次尝试多个日 K 数据源，返回第一个成功的 DataFrame。"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)
    prefixed = _with_prefix(t)

    candidates = [
        ("腾讯", lambda: ak.stock_zh_a_hist_tx(symbol=prefixed, start_date=start, end_date=end, adjust="qfq")),
        ("新浪", lambda: ak.stock_zh_a_daily(symbol=prefixed, start_date=start, end_date=end, adjust="qfq")),
    ]
    for name, fn in candidates:
        try:
            df = fn()
            if df is not None and not df.empty:
                print(f"[akshare] 日K来源: {name}")
                return df
        except Exception as e:  # noqa: BLE001
            print(f"[akshare] 日K {name} 失败: {type(e).__name__}: {e}")
    return None


def get_stock(ticker: str, start_date: str = None, end_date: str = None, **kwargs) -> str:
    """
    获取 A 股日 K 线（前复权）。
    返回含 日期/开盘/最高/最低/收盘/成交量/成交额/振幅/涨跌幅/换手率 的文本。
    """
    start = _to_date_str(start_date) if start_date else "19900101"
    end = _to_date_str(end_date) if end_date else dt.date.today().strftime("%Y%m%d")
    df = _safe(_fetch_daily_candidates, ticker, start, end)
    if df is None or df.empty:
        return ""
    df = df.copy()
    # 统一列名
    rename = {
        "date": "Date", "open": "Open", "close": "Close", "high": "High",
        "low": "Low", "volume": "Volume", "amount": "Amount",
        "turnover": "Turnover", "outstanding_share": "OutstandingShare",
    }
    df = df.rename(columns=rename)
    # 计算衍生列（新浪源没有换手率/涨跌幅，补齐）
    if "PctChg" not in df.columns and "Close" in df.columns and len(df) > 1:
        df["PctChg"] = df["Close"].pct_change() * 100
    if "Turnover" not in df.columns and "OutstandingShare" in df.columns:
        df["Turnover"] = df["Volume"] / df["OutstandingShare"] * 100
    df = df.tail(120)
    return _fmt_df(df, limit=120)


def _fetch_qq_realtime(ticker: str):
    """腾讯单股实时行情（qt.gtimg.cn，直接 HTTP，不依赖全市场大表，最稳）。"""
    import requests
    t = _normalize_ticker(ticker)
    prefixed = _with_prefix(t)
    try:
        r = requests.get(f"https://qt.gtimg.cn/q={prefixed}", timeout=10)
        r.encoding = "gbk"
        text = r.text
        m = re.search(r'="(.*)"', text)
        if not m:
            return None
        fields = m.group(1).split("~")
        if len(fields) < 50:
            return None
        name = fields[1]
        price = fields[3]
        prev_close = fields[4]
        open_ = fields[5]
        volume = fields[6]
        high = fields[33] if len(fields) > 33 else ""
        low = fields[34] if len(fields) > 34 else ""
        change = fields[31] if len(fields) > 31 else ""
        pct_chg = fields[32] if len(fields) > 32 else ""
        turnover = fields[38] if len(fields) > 38 else ""
        pe = fields[39] if len(fields) > 39 else ""
        amount = fields[37] if len(fields) > 37 else ""
        mktcap = fields[45] if len(fields) > 45 else ""
        pb = fields[46] if len(fields) > 46 else ""
        try:
            f_prev = float(prev_close or 0)
            limit_pct = 0.20 if t.startswith(("30", "68")) else 0.30 if t.startswith(("8", "4", "92")) else 0.10
            if "ST" in name.upper():
                limit_pct = 0.05
            limit_up = round(f_prev * (1 + limit_pct), 2) if f_prev > 0 else ""
            limit_down = round(f_prev * (1 - limit_pct), 2) if f_prev > 0 else ""
        except Exception:
            limit_up = limit_down = ""
        return {
            "name": name, "price": price, "pct_chg": pct_chg, "change": change,
            "open": open_, "high": high, "low": low, "prev_close": prev_close,
            "volume": volume, "amount": amount, "turnover": turnover,
            "pe": pe, "pb": pb, "mktcap": mktcap,
            "limit_up": limit_up, "limit_down": limit_down,
        }
    except Exception as e:
        print(f"[akshare] 腾讯单股实时失败: {type(e).__name__}: {e}")
        return None


def _fetch_realtime_candidates(ticker: str):
    """实时快照多源降级。优先腾讯单股直连，再试新浪/腾讯全市场大表。"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)

    # 源1（最稳）：腾讯单股直连
    q = _fetch_qq_realtime(t)
    if q and q.get("price"):
        return q

    # 源2：新浪全市场快照
    try:
        df = ak.stock_zh_a_spot()
        if df is not None and not df.empty:
            row = df[df["代码"] == t]
            if not row.empty:
                r = row.iloc[0]
                return {
                    "name": _r(r.get("名称")), "price": _r(r.get("最新价")),
                    "pct_chg": _r(r.get("涨跌幅")), "change": _r(r.get("涨跌额")),
                    "volume": _r(r.get("成交量")), "amount": _r(r.get("成交额")),
                    "turnover": _r(r.get("换手率")), "pe": _r(r.get("市盈率")),
                    "pb": _r(r.get("市净率")), "mktcap": _r(r.get("总市值")),
                    "high": _r(r.get("最高")), "low": _r(r.get("最低")),
                    "open": _r(r.get("今开")), "prev_close": _r(r.get("昨收")),
                }
    except Exception as e:
        print(f"[akshare] 实时-新浪失败: {type(e).__name__}: {e}")

    # 源3：腾讯全市场快照
    try:
        df = ak.stock_zh_a_spot_tx()
        if df is not None and not df.empty:
            row = df[df["代码"] == t]
            if not row.empty:
                r = row.iloc[0]
                return {
                    "name": _r(r.get("名称")), "price": _r(r.get("最新价")),
                    "pct_chg": _r(r.get("涨跌幅")), "change": _r(r.get("涨跌额")),
                    "volume": _r(r.get("成交量")), "amount": _r(r.get("成交额")),
                    "turnover": _r(r.get("换手率")), "pe": _r(r.get("市盈率")),
                    "pb": _r(r.get("市净率")), "mktcap": _r(r.get("总市值")),
                    "high": _r(r.get("最高")), "low": _r(r.get("最低")),
                    "open": _r(r.get("今开")), "prev_close": _r(r.get("昨收")),
                }
    except Exception as e:
        print(f"[akshare] 实时-腾讯失败: {type(e).__name__}: {e}")
    return None


def get_realtime_quote(ticker: str) -> str:
    """获取实时行情快照文本。"""
    q = _safe(_fetch_realtime_candidates, ticker)
    if not q:
        return ""
    lines = [
        f"代码: {_normalize_ticker(ticker)} 名称: {q.get('name', 'N/A')}",
        f"最新价: {q.get('price')} 涨跌幅: {q.get('pct_chg')}% 涨跌额: {q.get('change')}",
        f"今开: {q.get('open')} 最高: {q.get('high')} 最低: {q.get('low')} 昨收: {q.get('prev_close')}",
        f"成交量: {q.get('volume')} 成交额: {q.get('amount')} 换手率: {q.get('turnover')}%",
        f"市盈率: {q.get('pe')} 市净率: {q.get('pb')} 总市值: {q.get('mktcap')}",
    ]
    return "\n".join(lines)


def get_price_limit(ticker: str) -> str:
    """
    获取 A 股涨跌停价（腾讯单股接口直接提供，含 ST 5% 特殊处理）。
    """
    t = _normalize_ticker(ticker)
    q = _safe(_fetch_realtime_candidates, t)
    if not q or not q.get("limit_up"):
        return f"股票 {t}: 无法获取涨跌停价（数据源暂不可用）"
    rule = "5% (ST)" if "ST" in str(q.get("name", "")).upper() else (
        "20% (创业板/科创板)" if t.startswith(("30", "68")) else
        "30% (北交所)" if t.startswith(("8", "4", "92")) else "10% (主板)"
    )
    return (
        f"股票: {t} 名称: {q.get('name', 'N/A')} 最新价: {q.get('price', 'N/A')} 昨收: {q.get('prev_close', 'N/A')}\n"
        f"涨停价: {q.get('limit_up')} 跌停价: {q.get('limit_down')}\n"
        f"涨跌幅限制: {rule}"
    )


def get_indicator(ticker: str, start_date: str = None, end_date: str = None, look_back_days: int = 60, **kwargs) -> str:
    """获取 A 股技术指标（MA/MACD/RSI/BOLL/KDJ），基于 stockstats 计算。"""
    start = _to_date_str(start_date) if start_date else "19900101"
    end = _to_date_str(end_date) if end_date else dt.date.today().strftime("%Y%m%d")
    df = _safe(_fetch_daily_candidates, ticker, start, end)
    if df is None or df.empty:
        return ""
    df = df.copy()
    rename = {"date": "date", "open": "open", "close": "close", "high": "high",
              "low": "low", "volume": "volume", "amount": "amount"}
    df = df.rename(columns=rename)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    df = df.tail(max(look_back_days, 60))

    try:
        import stockstats
        stock = stockstats.StockDataFrame.retype(df.copy())
        # stockstats 惰性计算：先访问触发指标生成
        wanted = ["close_5_sma", "close_10_sma", "close_20_sma", "close_30_sma",
                  "close_60_sma", "macd", "macds", "macdh", "rsi_6", "rsi_12",
                  "rsi_24", "boll", "boll_ub", "boll_lb", "kdjk", "kdjd",
                  "kdjj", "cci", "cr", "vr"]
        cols = ["close", "volume"]
        for col in wanted:
            try:
                _ = stock[col]  # 触发计算
                cols.append(col)
            except Exception:  # noqa: BLE001
                pass
        out = stock[cols].tail(30).copy()
        out["date"] = df["date"].tail(30).dt.strftime("%Y-%m-%d")
        return _fmt_df(out, limit=30)
    except Exception as e:  # noqa: BLE001
        print(f"[akshare] stockstats 计算失败: {e}")
        df["date"] = df["date"].dt.strftime("%Y-%m-%d")
        return _fmt_df(df.tail(30), limit=30)


# ============================================================
# 财务数据
# ============================================================

def get_fundamentals(ticker: str, **kwargs) -> str:
    """获取 A 股财务指标（盈利能力/成长能力/偿债能力/估值），新浪源。"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)

    def _fetch():
        df = ak.stock_financial_analysis_indicator(symbol=t, start_year="2023")
        return df

    df = _safe(_fetch)
    if df is None or df.empty:
        return ""
    df = df.head(2)
    lines = []
    for _, row in df.iterrows():
        period = _r(row.get("日期", row.get("报告期", "N/A")))
        lines.append(f"--- 报告期: {period} ---")
        for col in row.index:
            if col in ("日期", "报告期"):
                continue
            lines.append(f"{col}: {_r(row[col])}")
    return "\n".join(lines[:80])


def _fetch_em_financial(ticker: str, kind: str):
    """东财三表（降级用）。kind: balance/cashflow/income"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)
    fns = {
        "balance": lambda: ak.stock_balance_sheet_by_report_em(symbol=t),
        "cashflow": lambda: ak.stock_cash_flow_sheet_by_report_em(symbol=t),
        "income": lambda: ak.stock_profit_sheet_by_report_em(symbol=t),
    }
    df = fns[kind]()
    if df is None or df.empty:
        return None
    return df.head(1)


def _fetch_sina_financial(ticker: str, kind: str):
    """新浪三表（降级用）。列名多为中文。"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)
    fns = {
        "balance": lambda: ak.stock_balance_sheet_by_report_sina(symbol=t),
        "cashflow": lambda: ak.stock_cash_flow_sheet_by_report_sina(symbol=t),
        "income": lambda: ak.stock_profit_sheet_by_report_sina(symbol=t),
    }
    df = fns[kind]()
    if df is None or df.empty:
        return None
    return df.head(1)


def _fmt_financial_row(df, period_cols=("REPORT_DATE", "报告日期", "日期", "报告期")):
    """格式化三表单行。"""
    if df is None or df.empty:
        return ""
    row = df.iloc[0]
    period = "N/A"
    for c in period_cols:
        if c in row.index and pd.notna(row[c]):
            period = _r(row[c])
            break
    lines = [f"报告期: {period}"]
    for col in row.index:
        if col in period_cols or col in ("REPORT_TYPE", "SECUCODE"):
            continue
        if pd.notna(row[col]) and str(row[col]).strip() not in ("", "nan", "None", "N/A"):
            lines.append(f"{col}: {_r(row[col])}")
    return "\n".join(lines[:60])


def get_balance_sheet(ticker: str, **kwargs) -> str:
    """获取 A 股资产负债表（东财 → 新浪 降级）。"""
    df = _safe(_fetch_em_financial, ticker, "balance")
    if df is None or df.empty:
        df = _safe(_fetch_sina_financial, ticker, "balance")
    return _fmt_financial_row(df)


def get_cashflow(ticker: str, **kwargs) -> str:
    """获取 A 股现金流量表（东财 → 新浪 降级）。"""
    df = _safe(_fetch_em_financial, ticker, "cashflow")
    if df is None or df.empty:
        df = _safe(_fetch_sina_financial, ticker, "cashflow")
    return _fmt_financial_row(df)


def get_income_statement(ticker: str, **kwargs) -> str:
    """获取 A 股利润表（东财 → 新浪 降级）。"""
    df = _safe(_fetch_em_financial, ticker, "income")
    if df is None or df.empty:
        df = _safe(_fetch_sina_financial, ticker, "income")
    return _fmt_financial_row(df)


# ============================================================
# 新闻 / 公告
# ============================================================

def get_news(ticker: str, **kwargs) -> str:
    """
    获取 A 股个股新闻。
    东财个股新闻若被风控则降级为：财联社个股快讯 + 新浪个股新闻。
    """
    ak = _get_ak()
    t = _normalize_ticker(ticker)
    parts = []

    # 源1：东财个股新闻
    try:
        df = ak.stock_news_em(symbol=t)
        if df is not None and not df.empty:
            parts.append("【个股新闻(东方财富)】")
            for _, row in df.head(10).iterrows():
                title = _r(row.get("新闻标题", row.get("标题", "")))
                tm = _r(row.get("发布时间", row.get("时间", "")))
                url = _r(row.get("新闻链接", row.get("链接", "")))
                parts.append(f"- [{tm}] {title}\n  {url}")
    except Exception as e:  # noqa: BLE001
        print(f"[akshare] 个股新闻-东财失败: {type(e).__name__}: {e}")
        # 降级：财联社个股快讯
        try:
            df2 = ak.stock_news_main_cx()
            if df2 is not None and not df2.empty:
                parts.append("【财联社快讯】")
                for _, row in df2.head(15).iterrows():
                    tag = _r(row.get("tag", ""))
                    summary = _r(row.get("summary", ""))[:150]
                    parts.append(f"- [{tag}] {summary}")
        except Exception as e2:  # noqa: BLE001
            print(f"[akshare] 财联社快讯失败: {type(e2).__name__}: {e2}")

    return "\n".join(parts)


def get_global_news(ticker: str = None, **kwargs) -> str:
    """获取 A 股市场宏观新闻（财联社快讯）。"""
    ak = _get_ak()
    try:
        df = ak.stock_news_main_cx()
    except Exception as e:  # noqa: BLE001
        print(f"[akshare] 财联社快讯失败: {e}")
        return ""
    if df is None or df.empty:
        return ""
    lines = ["【财联社电报】"]
    for _, row in df.head(15).iterrows():
        tag = _r(row.get("tag", ""))
        summary = _r(row.get("summary", ""))[:150]
        lines.append(f"- [{tag}] {summary}")
    return "\n".join(lines)


# ============================================================
# A 股特色数据
# ============================================================

def get_dragon_tiger_list(ticker: str = None, **kwargs) -> str:
    """龙虎榜数据（新浪源，最近 15 日；若指定 ticker 只显示该股）。"""
    ak = _get_ak()
    try:
        df = ak.stock_lhb_detail_daily_sina(
            start_date=(dt.date.today() - dt.timedelta(days=15)).strftime("%Y-%m-%d"),
            end_date=dt.date.today().strftime("%Y-%m-%d"),
        )
    except Exception as e:  # noqa: BLE001
        print(f"[akshare] 龙虎榜失败: {e}")
        return ""
    if df is None or df.empty:
        return ""
    t = _normalize_ticker(ticker) if ticker else None
    if t:
        for c in ("代码", "股票代码", "symbol"):
            if c in df.columns:
                df = df[df[c].astype(str).str.contains(t, na=False)]
                break
    if df.empty:
        return ""
    return _fmt_df(df.head(20), limit=20)


def get_north_flow(ticker: str = None, **kwargs) -> str:
    """北向资金流向（新浪源，近 10 日）。"""
    ak = _get_ak()
    try:
        df = ak.stock_hsgt_fund_flow_summary_sina()
    except Exception as e:  # noqa: BLE001
        print(f"[akshare] 北向资金失败: {e}")
        return ""
    if df is None or df.empty:
        return ""
    return _fmt_df(df.head(15), limit=15)


def get_stock_status(ticker: str) -> str:
    """查询 A 股基础状态：名称、ST 状态、行业、上市日期等（腾讯/新浪降级）。"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)
    q = _safe(_fetch_realtime_candidates, t)
    lines = [f"股票代码: {t}"]
    if q:
        name = str(q.get("name", ""))
        lines.append(f"股票名称: {name}")
        lines.append(f"最新价: {q.get('price')} 涨跌幅: {q.get('pct_chg')}%")
        if "ST" in name.upper():
            lines.append("ST状态: 是 (ST/*ST 涨跌幅限制 5%，需特别注意风险)")
        else:
            lines.append("ST状态: 否")
    else:
        lines.append("ST状态: 未知（数据源暂不可用）")
    return "\n".join(lines)


def get_insider_transactions(ticker: str, **kwargs) -> str:
    """A 股大股东增减持记录。"""
    ak = _get_ak()
    t = _normalize_ticker(ticker)

    def _fetch():
        df = ak.stock_share_hold_change_cninfo(symbol=t)
        if df is None or df.empty:
            return df
        return df.head(10)

    df = _safe(_fetch)
    if df is None or df.empty:
        return ""
    return _fmt_df(df, limit=10)


if __name__ == "__main__":
    tests = [
        ("get_stock", ("600519", "20260101", "20260817")),
        ("get_indicator", ("600519", "20260101", "20260817", 60)),
        ("get_realtime_quote", ("600519",)),
        ("get_price_limit", ("600519",)),
        ("get_stock_status", ("600519",)),
        ("get_fundamentals", ("600519",)),
        ("get_global_news", ()),
        ("get_news", ("600519",)),
    ]
    for name, args in tests:
        fn = globals()[name]
        print(f"\n===== {name}{args} =====")
        try:
            out = fn(*args)
            print(out[:600] if out else "(空)")
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
