"""
A 股技术面选股雷达 - FastAPI 后端

筛选逻辑：多头排列 + 放量突破 + 涨幅适中。
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd
import yfinance as yf
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="A 股技术面选股雷达",
    description="基于均线多头排列 + 放量突破的短线选股接口",
    version="1.1.0",
)


class RadarRequest(BaseModel):
    """选股雷达请求体"""

    codes: List[str] = Field(
        ...,
        min_length=1,
        description="A 股代码列表，如 ['600519.SS', '000001.SZ', '002594.SZ']",
        examples=[["600519.SS", "000001.SZ", "002594.SZ"]],
    )


class StockSignal(BaseModel):
    """单只符合条件的股票信号"""

    code: str = Field(..., description="股票代码，如 600519.SS")
    name: str = Field(..., description="股票简称")
    latest_price: float = Field(..., description="最新收盘价")
    change_pct: float = Field(..., description="今日涨跌幅 (%)")
    volume_ratio: float = Field(..., description="放量倍数 = 今日成交量 / 过去5日均量")
    sma20: float = Field(..., description="20 日均线")
    sma60: float = Field(..., description="60 日均线")
    data_date: str = Field(..., description="该信号对应的行情日期")


class RadarResponse(BaseModel):
    """选股雷达返回体"""

    total_input: int = Field(..., description="输入的股票数量")
    total_scanned: int = Field(..., description="去重和格式化后的扫描数量")
    passed: int = Field(..., description="符合条件的股票数量")
    signals: List[StockSignal] = Field(default_factory=list, description="符合条件的股票信号列表")
    errors: List[dict] = Field(default_factory=list, description="查询失败的股票及原因")


REQUIRED_DAYS = 100
SMA20_WINDOW = 20
SMA60_WINDOW = 60
VOL_WINDOW = 5
VOL_BOOST_MIN = 2.0
CHANGE_MIN = 3.0
CHANGE_MAX = 9.5
MAX_WORKERS = 8


def normalize_code(code: str) -> str:
    """
    兼容 yfinance 的 A 股代码格式。

    已带 .SS/.SZ 的代码会原样规范为大写；纯 6 位代码会按常见交易所前缀补后缀。
    """
    normalized = code.strip().upper()
    if not normalized:
        return normalized
    if normalized.endswith((".SS", ".SZ")):
        return normalized
    if len(normalized) == 6 and normalized.isdigit():
        if normalized.startswith(("6", "9")):
            return f"{normalized}.SS"
        if normalized.startswith(("0", "2", "3")):
            return f"{normalized}.SZ"
    return normalized


def normalize_codes(codes: List[str]) -> List[str]:
    """清洗、补后缀、去重，并保持用户输入顺序。"""
    seen = set()
    normalized_codes = []
    for raw_code in codes:
        code = normalize_code(raw_code)
        if not code or code in seen:
            continue
        seen.add(code)
        normalized_codes.append(code)
    return normalized_codes


def analyze_history(
    code: str,
    df: pd.DataFrame,
    name: Optional[str] = None,
) -> Tuple[Optional[StockSignal], Optional[str]]:
    """
    对单只股票的历史行情执行筛选逻辑。

    返回：
    - (StockSignal, None)：符合条件
    - (None, None)：行情有效但不符合筛选条件
    - (None, reason)：行情数据异常
    """
    required_columns = {"Close", "Volume"}
    missing_columns = required_columns - set(df.columns)
    if missing_columns:
        return None, f"行情字段缺失：{', '.join(sorted(missing_columns))}"

    df = df.dropna(subset=["Close", "Volume"]).tail(REQUIRED_DAYS).copy()
    min_days = max(SMA60_WINDOW, VOL_WINDOW + 2)
    if len(df) < min_days:
        return None, f"数据不足：仅获取到 {len(df)} 个交易日，需要至少 {min_days} 天"

    today_row = df.iloc[-1]
    prev_row = df.iloc[-2]

    close_today = float(today_row["Close"])
    close_prev = float(prev_row["Close"])
    vol_today = float(today_row["Volume"])

    if close_prev <= 0:
        return None, "上一交易日收盘价小于等于 0，无法计算涨跌幅"

    sma20 = float(df["Close"].rolling(window=SMA20_WINDOW).mean().iloc[-1])
    sma60 = float(df["Close"].rolling(window=SMA60_WINDOW).mean().iloc[-1])
    avg_vol_5d = float(df["Volume"].tail(VOL_WINDOW + 1).iloc[:-1].mean())

    if pd.isna(sma20) or pd.isna(sma60):
        return None, "均线数据不足，无法计算 SMA20/SMA60"
    if avg_vol_5d <= 0:
        return None, "5 日均量小于等于 0，无法计算放量倍数"

    change_pct = (close_today - close_prev) / close_prev * 100
    volume_ratio = vol_today / avg_vol_5d

    bull_alignment = close_today > sma20 > sma60
    volume_surge = volume_ratio > VOL_BOOST_MIN
    valid_change = CHANGE_MIN < change_pct < CHANGE_MAX

    if not bull_alignment or not volume_surge or not valid_change:
        return None, None

    data_date = df.index[-1].strftime("%Y-%m-%d")
    signal = StockSignal(
        code=code,
        name=name or code,
        latest_price=round(close_today, 2),
        change_pct=round(change_pct, 2),
        volume_ratio=round(volume_ratio, 2),
        sma20=round(sma20, 2),
        sma60=round(sma60, 2),
        data_date=data_date,
    )
    return signal, None


def fetch_stock_name(ticker: yf.Ticker, code: str) -> str:
    """名称查询较慢且易失败，只在股票入选后调用。"""
    try:
        info = ticker.info or {}
        return info.get("longName") or info.get("shortName") or code
    except Exception:
        return code


def fetch_and_analyze(code: str) -> Tuple[Optional[StockSignal], Optional[str]]:
    """拉取单只股票数据并执行选股逻辑。"""
    try:
        ticker = yf.Ticker(code)
        df = ticker.history(period=f"{REQUIRED_DAYS + 10}d", auto_adjust=False)
        signal, error = analyze_history(code=code, df=df)
        if signal is None:
            return None, error

        signal.name = fetch_stock_name(ticker, code)
        return signal, None
    except Exception as exc:
        return None, str(exc)


def scan_codes(codes: List[str]) -> RadarResponse:
    """并发扫描股票代码。"""
    normalized_codes = normalize_codes(codes)
    if not normalized_codes:
        raise HTTPException(status_code=400, detail="股票代码列表不能为空")

    signals: List[StockSignal] = []
    errors: List[dict] = []

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(normalized_codes))) as executor:
        future_map = {
            executor.submit(fetch_and_analyze, code): code for code in normalized_codes
        }

        for future in as_completed(future_map):
            code = future_map[future]
            try:
                signal, error = future.result()
                if signal is not None:
                    signals.append(signal)
                elif error is not None:
                    errors.append({"code": code, "reason": error})
            except Exception as exc:
                errors.append({"code": code, "reason": str(exc)})

    signals.sort(key=lambda item: item.volume_ratio, reverse=True)

    return RadarResponse(
        total_input=len(codes),
        total_scanned=len(normalized_codes),
        passed=len(signals),
        signals=signals,
        errors=errors,
    )


@app.post("/api/radar", response_model=RadarResponse)
async def radar(body: RadarRequest):
    """
    技术面选股雷达接口。

    筛选条件：
    - 多头排列：今日收盘价 > SMA20 且 SMA20 > SMA60
    - 放量突破：今日成交量 > 过去5日均量 * 2
    - 涨幅区间：3% < 今日涨幅 < 9.5%
    """
    return await run_in_threadpool(scan_codes, body.codes)


@app.get("/", include_in_schema=False)
async def index():
    index_path = BASE_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(index_path)


@app.get("/health")
async def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
