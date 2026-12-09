"""KRX 주식선물(Single Stock Futures) 전 종목 일별 시세 수집 — '주식선물 종베' 가설 검증용.

출처: KRX 정보데이터시스템 전종목 시세(pykrx get_future_ohlcv_by_ticker, 상품 KRDRVFUEQU). KRX 로그인 필요(KRX_ID/KRX_PW).
사용법: python tools/alpha/ssf_data.py <출력폴더> [시작YYYYMMDD]
출력: <출력폴더>/alpha/ssf/YYYY.csv.gz — date, code, name, close, chg, open, high, low, settle, volume, value (거래량 0 인 줄·스프레드 종목 제외)
"""
import sys
import time
from pathlib import Path

import pandas as pd
from pykrx import stock

PROD = "KRDRVFUEQU"
COLS = ["name", "close", "chg", "open", "high", "low", "settle", "volume", "value"]


def main():
    out = Path(sys.argv[1]) / "alpha" / "ssf"
    out.mkdir(parents=True, exist_ok=True)
    start = sys.argv[2] if len(sys.argv) > 2 else "20180102"
    today = pd.Timestamp.now(tz="Asia/Seoul").strftime("%Y%m%d")
    days = [d.strftime("%Y%m%d") for d in stock.get_index_ohlcv_by_date(start, today, "1001").index]
    print("거래일", len(days), days[0], days[-1], flush=True)
    buf, year, fail = [], days[0][:4], 0

    def flush(y):
        if buf:
            pd.concat(buf, ignore_index=True).to_csv(out / f"{y}.csv.gz", index=False, compression="gzip")
            print("저장", y, sum(len(b) for b in buf), flush=True)
            buf.clear()

    for i, d in enumerate(days):
        if d[:4] != year:
            flush(year)
            year = d[:4]
        try:
            df = stock.get_future_ohlcv_by_ticker(d, PROD)
            if df is None or df.empty:
                fail += 1
            else:
                df = df.reset_index()
                df.columns = ["code"] + COLS[:len(df.columns) - 1]
                if i == 0:
                    print(df.head(5).to_string(), flush=True)
                df = df[(df["volume"] > 0) & ~df["name"].str.contains("SP ", na=False)]
                df.insert(0, "date", d)
                buf.append(df)
        except Exception as e:  # 하루 실패해도 계속
            fail += 1
            print("실패", d, repr(e)[:120], flush=True)
        if i % 100 == 0:
            print(i, d, "실패", fail, flush=True)
        time.sleep(0.5)
    flush(year)
    print("끝. 실패", fail)


if __name__ == "__main__":
    main()
