"""Extended A-share market tools backed by AkShare/Eastmoney public endpoints.

These tools are best-effort public-data adapters. They report source and fetch
time, use a short in-process cache, and never label cached data as live.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from threading import Lock
from typing import Any
import math
import time

try:
    import akshare as ak
except Exception:  # Keep the original quote tools usable if optional dependency fails.
    ak = None

_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_LOCK = Lock()
_CACHE_TTL = 20
_BEIJING = timezone(timedelta(hours=8))


def _now() -> str:
    return datetime.now(_BEIJING).strftime("%Y-%m-%d %H:%M:%S")


def _cached(key: str, loader):
    now = time.time()
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and now - item[0] < _CACHE_TTL:
            return item[1], True
    if ak is None:
        raise RuntimeError("扩展行情依赖 AkShare 未安装或无法导入")
    value = loader()
    with _CACHE_LOCK:
        _CACHE[key] = (time.time(), value)
    return value, False


def _records(df, limit: int | None = None):
    if df is None:
        return []
    if limit is not None:
        df = df.head(limit)
    rows = []
    for row in df.to_dict(orient="records"):
        clean = {}
        for key, value in row.items():
            if value is None:
                clean[str(key)] = None
                continue
            try:
                if hasattr(value, "item"):
                    value = value.item()
                if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
                    value = None
            except Exception:
                pass
            if hasattr(value, "strftime"):
                value = value.strftime("%Y-%m-%d")
            clean[str(key)] = value
        rows.append(clean)
    return rows


def _spot():
    if ak is None:
        raise RuntimeError("扩展行情依赖 AkShare 未安装或无法导入")
    df, cached = _cached("a_share_spot", lambda: ak.stock_zh_a_spot_em())
    if df is None or df.empty:
        raise RuntimeError("东方财富未返回有效的 A 股行情快照")
    return df, cached


def _require_columns(df, columns: set[str]) -> None:
    missing = columns.difference(df.columns)
    if missing:
        raise RuntimeError(f"行情数据字段不完整，缺少：{', '.join(sorted(missing))}")


def query_market_overview() -> dict:
    """全市场概况：上涨/下跌/平盘家数、涨跌停近似统计、成交额及数据时间。"""
    df, cached = _spot()
    _require_columns(df, {"涨跌幅"})
    pct = df["涨跌幅"]
    amount = df["成交额"] if "成交额" in df.columns else None
    result = {
        "success": True,
        "market": "沪深京 A 股",
        "total_count": int(len(df)),
        "上涨家数": int((pct > 0).sum()),
        "下跌家数": int((pct < 0).sum()),
        "平盘家数": int((pct == 0).sum()),
        "涨幅超过9.8%家数": int((pct >= 9.8).sum()),
        "跌幅低于-9.8%家数": int((pct <= -9.8).sum()),
        "成交额": float(amount.sum()) if amount is not None else None,
        "成交额单位": "元",
        "data_source": "东方财富（经 AkShare 获取）",
        "retrieved_at": _now(),
        "cache_hit": cached,
        "cache_ttl_seconds": _CACHE_TTL,
        "note": "涨跌停统计按涨跌幅阈值近似计算，ST、不同板块涨跌幅限制及新股情形可能造成偏差；非交易时段返回最近可得快照。"
    }
    return result


def query_market_all(page: int = 1, page_size: int = 100, sort_by: str = "成交额") -> dict:
    """全 A 股行情快照分页返回；page_size 最大 200，避免单次响应过大。"""
    if page < 1:
        raise ValueError("page 必须大于等于 1")
    if page_size < 1 or page_size > 200:
        raise ValueError("page_size 范围为 1-200")
    df, cached = _spot()
    allowed = {"成交额", "涨跌幅", "换手率", "振幅", "量比"}
    if sort_by not in allowed:
        raise ValueError(f"sort_by 仅支持：{', '.join(sorted(allowed))}")
    _require_columns(df, {sort_by})
    df = df.sort_values(sort_by, ascending=False, na_position="last")
    start = (page - 1) * page_size
    rows = _records(df.iloc[start:start + page_size])
    return {
        "success": True, "total_count": int(len(df)), "page": page,
        "page_size": page_size, "returned": len(rows), "sort_by": sort_by,
        "items": rows, "data_source": "东方财富（经 AkShare 获取）",
        "retrieved_at": _now(), "cache_hit": cached
    }


def query_top_gainers(limit: int = 30, direction: str = "up") -> dict:
    """按涨跌幅排序的股票榜单，direction 为 up 或 down。"""
    if limit < 1 or limit > 100:
        raise ValueError("limit 范围为 1-100")
    if direction not in {"up", "down"}:
        raise ValueError("direction 仅支持 up 或 down")
    df, cached = _spot()
    _require_columns(df, {"涨跌幅"})
    df = df.sort_values("涨跌幅", ascending=(direction == "down"), na_position="last")
    rows = _records(df.head(limit))
    return {"success": True, "direction": direction, "items": rows,
            "data_source": "东方财富（经 AkShare 获取）", "retrieved_at": _now(),
            "cache_hit": cached}


def query_top_amount(limit: int = 30) -> dict:
    """按成交额从高到低返回股票榜单。"""
    if limit < 1 or limit > 100:
        raise ValueError("limit 范围为 1-100")
    df, cached = _spot()
    _require_columns(df, {"成交额"})
    df = df.sort_values("成交额", ascending=False, na_position="last")
    return {"success": True, "items": _records(df.head(limit)),
            "data_source": "东方财富（经 AkShare 获取）", "retrieved_at": _now(),
            "cache_hit": cached}


def query_sector_rank(sector_type: str = "industry", limit: int = 50) -> dict:
    """行业或概念板块涨跌幅排行。sector_type: industry 或 concept。"""
    if limit < 1 or limit > 100:
        raise ValueError("limit 范围为 1-100")
    if sector_type not in {"industry", "concept"}:
        raise ValueError("sector_type 仅支持 industry 或 concept")
    if ak is None:
        raise RuntimeError("扩展行情依赖 AkShare 未安装或无法导入")
    loader = (lambda: ak.stock_board_industry_name_em()) if sector_type == "industry" else (lambda: ak.stock_board_concept_name_em())
    df, cached = _cached("sector_" + sector_type, loader)
    if "涨跌幅" in df.columns:
        df = df.sort_values("涨跌幅", ascending=False, na_position="last")
    return {"success": True, "sector_type": sector_type, "items": _records(df.head(limit)),
            "data_source": "东方财富（经 AkShare 获取）", "retrieved_at": _now(),
            "cache_hit": cached}


def query_stock_history(symbol: str, start_date: str, end_date: str,
                        period: str = "daily", adjust: str = "qfq") -> dict:
    """查询单只 A 股历史 K 线。日期格式 YYYYMMDD；period 支持 daily/weekly/monthly。"""
    if not symbol.isdigit() or len(symbol) != 6:
        raise ValueError("symbol 请使用 6 位 A 股代码")
    if (len(start_date) != 8 or not start_date.isdigit()
            or len(end_date) != 8 or not end_date.isdigit()):
        raise ValueError("start_date 和 end_date 必须使用 YYYYMMDD 格式")
    if start_date > end_date:
        raise ValueError("start_date 不能晚于 end_date")
    if period not in {"daily", "weekly", "monthly"}:
        raise ValueError("period 仅支持 daily、weekly、monthly")
    if adjust not in {"", "qfq", "hfq"}:
        raise ValueError("adjust 仅支持空字符串、qfq、hfq")
    key = f"hist:{symbol}:{start_date}:{end_date}:{period}:{adjust}"
    loader = lambda: ak.stock_zh_a_hist(symbol=symbol, period=period,
        start_date=start_date, end_date=end_date, adjust=adjust)
    df, cached = _cached(key, loader)
    return {"success": True, "symbol": symbol, "period": period, "adjust": adjust,
            "items": _records(df), "data_source": "东方财富（经 AkShare 获取）",
            "retrieved_at": _now(), "cache_hit": cached}


def register_market_tools(mcp):
    """Attach optional extended tools to the existing FastMCP instance."""
    @mcp.tool(description="查询沪深京A股全市场概况：上涨、下跌、平盘家数、涨跌停近似统计和成交额，返回来源与更新时间。")
    def market_overview() -> dict:
        return query_market_overview()

    @mcp.tool(description="分页查询沪深京A股全市场行情快照。page从1开始，page_size最大200；sort_by支持成交额、涨跌幅、换手率、振幅、量比。")
    def market_all(page: int = 1, page_size: int = 100, sort_by: str = "成交额") -> dict:
        return query_market_all(page, page_size, sort_by)

    @mcp.tool(description="查询A股涨幅或跌幅排名。direction=up为涨幅榜，down为跌幅榜；limit最大100。")
    def top_gainers(limit: int = 30, direction: str = "up") -> dict:
        return query_top_gainers(limit, direction)

    @mcp.tool(description="查询A股成交额排名，limit最大100。")
    def top_amount(limit: int = 30) -> dict:
        return query_top_amount(limit)

    @mcp.tool(description="查询行业或概念板块排行。sector_type=industry或concept，limit最大100。")
    def sector_rank(sector_type: str = "industry", limit: int = 50) -> dict:
        return query_sector_rank(sector_type, limit)

    @mcp.tool(description="查询单只A股历史K线。symbol为6位代码；start_date和end_date格式YYYYMMDD；period=daily/weekly/monthly；adjust=qfq/hfq/空。")
    def stock_history(symbol: str, start_date: str, end_date: str,
                      period: str = "daily", adjust: str = "qfq") -> dict:
        return query_stock_history(symbol, start_date, end_date, period, adjust)
