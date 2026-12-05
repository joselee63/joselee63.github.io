"""데일리 매크로 — 숫자·헤드라인 모으기

python collect.py [--date YYYY-MM-DD] [--hours N]
  → Claude_Code/macro-work/<날짜>/input.json · input.md   Claude 가 읽는 자료 (기사 요약문 포함 → 비공개, 저장소 밖)
  → kr-sector-charts/macro/data.json                      사이트 숫자판 · 점검표 · 헤드라인(제목·매체·링크·시각만)

숫자
  미국 국채 금리 곡선   미 재무부 일별 금리 CSV (공식, 그날 18시 ET 쯤 올라옴 = 한국 아침 8시)
  정책금리·실질금리 등  FRED CSV (하루 늦음)
  선물·환율·원자재·지수 야후 차트 (사이트의 다른 화면도 이미 씀)
  연준 경로             30일 연방기금 선물(ZQ) 월물 → 100 − 가격 = 그 달 평균 정책금리 기대
  이익 전망             매매 데스크가 모으는 선행 EPS(야후) — 시총 상위 합계의 30일 변화만 (이 PC 자료)
헤드라인 (robots.txt 가 막은 곳은 건너뜀 · 한국 언론 기사는 모으지 않음)
  중앙은행 RSS · 해외 은행·운용사 리서치(ING·아문디 RSS, MUFG·골드만삭스·JP모건 사이트맵)
  반도체 업계(트렌드포스 보도자료 목록·DRAMeXchange RSS·카운터포인트 사이트맵) · 해외 언론 RSS
이 PC 자료 (input.md 에만 — 사이트에는 안 올림)
  메모리 현물가   DRAMeXchange 첫 화면 표 → macro-work/memory_spot.json 에 날마다 쌓아 1주·1달 변화 계산
  국내 증권사 리포트 요약   리포트 탭(tools/report_digest) 결과 %LOCALAPPDATA%/krsc-reports/out — 2차 자료
"""
import argparse
import csv
import datetime as dt
import email.utils
import html
import io
import json
import math
import os
import re
import sys
import time
import urllib.parse as up
import urllib.robotparser as urp
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]                                   # kr-sector-charts
SITE = REPO / "macro"
WORK = REPO.parent / "macro-work"                        # Claude_Code/macro-work (저장소 밖)
EPS = REPO.parent / "fwd-eps-data" / "yahoo"
KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; krsc-macro/1.0; +https://joselee63.github.io/)"
S = requests.Session()
S.headers["User-Agent"] = UA

# ───────────────────────── 숫자판 종목 ─────────────────────────
# (키, 이름, 묶음, 출처, 기호, 단위)  단위: y = 금리(%) → 변화는 bp, p = 가격 → 변화는 %
INSTR = [
    ("us3m", "미 국채 3개월", "rates", "ust", "3 Mo", "y"),
    ("us2y", "미 국채 2년", "rates", "ust", "2 Yr", "y"),
    ("us10y", "미 국채 10년", "rates", "ust", "10 Yr", "y"),
    ("us30y", "미 국채 30년", "rates", "ust", "30 Yr", "y"),
    ("ff", "연방기금 실효금리", "rates", "fred", "DFF", "y"),
    ("real10", "미 10년 실질금리", "rates", "fred", "DFII10", "y"),
    ("bei10", "미 10년 기대물가", "rates", "fred", "T10YIE", "y"),
    ("hy", "하이일드 가산금리", "rates", "fred", "BAMLH0A0HYM2", "y"),
    ("dxy", "달러 지수", "fx", "yh", "DX-Y.NYB", "p"),
    ("usdkrw", "원/달러", "fx", "yh", "KRW=X", "p"),
    ("usdjpy", "엔/달러", "fx", "yh", "JPY=X", "p"),
    ("eurusd", "달러/유로", "fx", "yh", "EURUSD=X", "p"),
    ("usdcny", "위안/달러", "fx", "yh", "CNY=X", "p"),
    ("wti", "WTI 원유", "cmd", "yh", "CL=F", "p"),
    ("brent", "브렌트 원유", "cmd", "yh", "BZ=F", "p"),
    ("gold", "금", "cmd", "yh", "GC=F", "p"),
    ("silver", "은", "cmd", "yh", "SI=F", "p"),
    ("copper", "구리", "cmd", "yh", "HG=F", "p"),
    ("natgas", "천연가스", "cmd", "yh", "NG=F", "p"),
    ("spx", "S&P 500", "risk", "yh", "^GSPC", "p"),
    ("ndx", "나스닥 100", "risk", "yh", "^NDX", "p"),
    ("sox", "필라델피아 반도체", "risk", "yh", "^SOX", "p"),
    ("vix", "VIX 공포지수", "risk", "yh", "^VIX", "p"),
    ("kospi", "코스피", "risk", "yh", "^KS11", "p"),
    ("kosdaq", "코스닥", "risk", "yh", "^KQ11", "p"),
    ("nikkei", "닛케이 225", "risk", "yh", "^N225", "p"),
    ("btc", "비트코인", "risk", "yh", "BTC-USD", "p"),
    ("nvda", "엔비디아", "ai", "yh", "NVDA", "p"),
    ("mu", "마이크론", "ai", "yh", "MU", "p"),
    ("tsm", "TSMC (미국)", "ai", "yh", "TSM", "p"),
    ("sec", "삼성전자", "ai", "yh", "005930.KS", "p"),
    ("skh", "SK하이닉스", "ai", "yh", "000660.KS", "p"),
]
GROUPS = {"rates": "금리·신용", "fx": "환율", "cmd": "원자재", "risk": "주식·위험", "ai": "AI·반도체"}
FOMC = ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
        "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15", "2027-10-27", "2027-11-17"]

# ───────────────────────── RSS ─────────────────────────
# (키, 매체 이름, 종류, 주소)  종류: cb = 중앙은행, rs = 해외 리서치, nw = 해외 뉴스, kr = 한국
FEEDS = [
    ("fed_mp", "Fed (통화정책)", "cb", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("fed_sp", "Fed (연설)", "cb", "https://www.federalreserve.gov/feeds/speeches.xml"),
    ("nyfed", "뉴욕 연은 블로그", "cb", "https://libertystreeteconomics.newyorkfed.org/feed/"),
    ("stlfed", "세인트루이스 연은", "cb", "https://www.stlouisfed.org/rss/page%20resources/publications/blog-entries"),
    ("ecb", "ECB", "cb", "https://www.ecb.europa.eu/rss/press.html"),
    ("boj", "일본은행", "cb", "https://www.boj.or.jp/en/rss/whatsnew.xml"),
    ("boe", "영란은행", "cb", "https://www.bankofengland.co.uk/rss/news"),
    ("bis", "BIS (중앙은행 연설)", "cb", "https://www.bis.org/doclist/cbspeeches.rss"),
    ("ing", "ING THINK", "rs", "https://think.ing.com/rss/"),
    ("amundi", "Amundi 리서치", "rs", "https://research-center.amundi.com/rss.xml"),
    ("eia", "미 에너지정보청", "rs", "https://www.eia.gov/rss/todayinenergy.xml"),
    ("dramx", "DRAMeXchange (트렌드포스)", "sc", "https://www.dramexchange.com/rss.xml"),
    ("cnbc_e", "CNBC (경제)", "nw", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    ("cnbc_f", "CNBC (금융)", "nw", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    ("ft", "FT (마켓)", "nw", "https://www.ft.com/markets?format=rss"),
    ("mw", "MarketWatch", "nw", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("inv", "Investing.com (경제)", "nw", "https://www.investing.com/rss/news_14.rss"),
    ("fxs", "FXStreet", "nw", "https://www.fxstreet.com/rss/news"),
    ("oil", "OilPrice", "nw", "https://oilprice.com/rss/main"),
    ("nikkei", "Nikkei Asia", "nw", "https://asia.nikkei.com/rss/feed/nar"),
    ("scmp", "SCMP (중국 경제)", "nw", "https://www.scmp.com/rss/318421/feed"),
    ("bbc", "BBC (비즈니스)", "nw", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    # 한국 언론(연합인포맥스·연합뉴스 등)은 2026-12-04 사용자 요청으로 뺌 — 가공·왜곡이 심해 원문 우선
]
# RSS 가 없는 곳: 사이트맵(<loc>·<lastmod>)에서 새 글 주소 → 글 페이지의 og:title·description
#   (키, 이름, 종류, 사이트맵들, 주소 패턴, 최대 건수, 제목·요약에 있어야 할 말(없으면 None))
SITEMAPS = [
    ("mufg", "MUFG Research", "rs", ["https://www.mufgresearch.com/sitemap"],
     r"mufgresearch\.com/(fx|macro|rates|commodities|em|credit|economics)/[^/]+/?$", 10, None),
    ("gs", "Goldman Sachs Insights", "rs", ["https://www.goldmansachs.com/sitemap-1.xml"],
     r"goldmansachs\.com/insights/articles/[\w-]+/?$", 5, None),
    ("jpm", "J.P. Morgan Research", "rs", ["https://www.jpmorgan.com/US/en/sitemap.xml"],
     r"jpmorgan\.com/insights/(global-research|markets-and-economy)/", 5, None),
    ("cpr", "Counterpoint Research", "sc", ["https://counterpointresearch.com/en/insights/sitemap/{this}.xml",
                                            "https://counterpointresearch.com/en/insights/sitemap/{prev}.xml"],
     r"counterpointresearch\.com/en/insights/", 6,
     r"\b(semiconductors?|chips?|chipmakers?|foundr(y|ies)|memory|dram|nand|hbm|wafers?|gpus?|ai|servers?|data ?cent(er|re)s?|"
     r"hyperscalers?|nvidia|tsmc|samsung|sk hynix|micron|capex|export controls?)\b"),
]
TRENDFORCE = "https://www.trendforce.com/presscenter/news"          # 보도자료 목록(주소에 날짜) — 반도체 말이 든 것만
DRAMX = "https://www.dramexchange.com/"                              # 메모리 현물가 표
MEM_ITEMS = [                                                        # (표 속 이름, 우리 이름)
    ("DDR5 16Gb (2Gx8) 4800/5600", "DDR5 16Gb 칩 현물"),
    ("DDR4 16Gb (2Gx8) 3200", "DDR4 16Gb 칩 현물"),
    ("DDR5 RDIMM 32GB 4800/5600", "서버용 DDR5 32GB 모듈"),
    ("512Gb TLC", "낸드 512Gb TLC 웨이퍼"),
    ("MLC 64Gb 8GBx8", "낸드 MLC 64Gb 칩"),
]
DIGEST = Path(os.environ.get("KRSC_REPORTS_HOME") or Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "krsc-reports") / "out"
KIND = {"cb": "중앙은행", "rs": "해외 리서치 (은행·운용사·통계기관)", "sc": "반도체 업계", "nw": "해외 뉴스"}
# 분류 (위에서부터 처음 맞는 것). 한국 매체·해외 뉴스는 어디에도 안 맞으면 버림
#   (키, 이름, 영어 기사용, 한국 기사 제목용 — 한국 쪽은 '수출 1조달러 포상' 같은 기사가 섞이지 않게 좁게)
CATS = [
    ("rates", "금리·중앙은행",
     r"\b(fed|fomc|powell|warsh|rate (cut|hike)s?|rates?\b.*\b(cut|hike|hold)|treasur|yields?|bonds?|gilts?|jgb|bund|ecb|boj|boe|"
     r"central bank|monetary|hawk|dove|tighten|easing)\b",
     r"금리|연준|국채|국고채|(?<![가-힣])한은|한국은행|기준금리|통화정책|매파|비둘기|FOMC|파월|일본은행|BOJ|ECB|BIS|QT"),
    ("macro", "물가·경기",
     r"\b(inflation|cpi|pce|ppi|jobs?|payrolls?|unemployment|labor|gdp|recession|consumer|retail sales|pmi|ism|"
     r"wages?|housing|spending|tariffs?|deficit|growth|economy|economic)\b",
     r"물가|고용지표|비농업|실업률|GDP|성장률|소비 ?(위축|부진|둔화)|경기 ?(침체|둔화|부진|회복)|관세(?!청)|무역수지|경상수지|산타랠리"),
    ("fx", "환율",
     r"\b(dollar|greenback|yen|euro|yuan|renminbi|won|sterling|pound|forex|currenc(y|ies)|fx|usd/\w+|\w+/usd|dxy)\b",
     r"환율|달러[-·]원|원[-·/]달러|달러 ?(강세|약세|인덱스|지수)|엔화|엔[-·]달러|위안화|원화|외환|\[외환\]"),
    ("cmd", "원자재",
     r"\b(oil|crude|opec|brent|wti|gold|silver|copper|commodit(y|ies)|natural gas|lng|metals?|iron ore|aluminium|aluminum)\b",
     r"유가|원유|금값|금 가격|국제 ?금|구리|원자재|OPEC|천연가스|광물"),
    ("ai", "AI·반도체",
     r"\b(ai|a\.i\.|nvidia|chips?|semiconductors?|memory|dram|nand|hbm|tsmc|micron|data ?cent(er|re)s?|hyperscalers?|"
     r"capex|openai|anthropic|gpu)\b",
     r"반도체|메모리|HBM|디램|D램|낸드|엔비디아|오픈AI|AI ?(랠리|투자|버블|거품|수익성|자본지출|칩|반도체|주)|데이터센터|빅테크|나스닥"),
]
CAT_NAME = {k: n for k, n, _, _ in CATS} | {"etc": "기타"}
CAT_RE = [(k, re.compile(p, re.I)) for k, _, p, _ in CATS]
CAT_RE_KO = [(k, re.compile(p, re.I)) for k, _, _, p in CATS]


def now_kst():
    return dt.datetime.now(KST)


def log(*a):
    print(*a, flush=True)


# ───────────────────────── 숫자 ─────────────────────────
def yahoo(sym, rng="2y"):
    u = "https://query1.finance.yahoo.com/v8/finance/chart/" + up.quote(sym, safe="")
    r = S.get(u, params={"range": rng, "interval": "1d"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=20).json()["chart"]["result"][0]
    q = r["indicators"]["quote"][0]["close"]
    tz = dt.timezone(dt.timedelta(seconds=r["meta"].get("gmtoffset", 0)))
    out = {}
    for t, c in zip(r["timestamp"], q):
        if c is not None and math.isfinite(c):
            out[dt.datetime.fromtimestamp(t, tz).date().isoformat()] = c
    m = r["meta"]
    last_t = dt.datetime.fromtimestamp(m.get("regularMarketTime", 0), KST).strftime("%Y-%m-%d %H:%M")
    if m.get("regularMarketPrice") and out:                  # 장중이면 마지막 값을 지금 값으로
        k = max(out)
        out[k] = m["regularMarketPrice"]
    return sorted(out.items()), last_t


def treasury():
    rows = []
    y = now_kst().year
    for yy in (y - 1, y):
        u = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
             f"{yy}/all?type=daily_treasury_yield_curve&field_tdr_date_value={yy}&page&_format=csv")
        t = S.get(u, timeout=30).text
        for r in csv.DictReader(t.splitlines()):
            d = dt.datetime.strptime(r.pop("Date"), "%m/%d/%Y").date().isoformat()
            rows.append((d, {k: float(v) for k, v in r.items() if v not in ("", None)}))
    rows.sort()
    return rows


def fred(ids, start):
    """한 번에 여러 개를 달라면 주기가 다를 때 zip 으로 줌 → 하나씩"""
    out = {}
    for i in ids:
        out[i] = []
        try:
            t = S.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={i}&cosd={start}", timeout=30).text
        except Exception as e:                                  # noqa: BLE001
            log("  FRED 못 받음", i, e)
            continue
        for r in csv.DictReader(t.splitlines()):
            d = r.get("observation_date") or r.get("DATE")
            v = r.get(i)
            if d and v not in (None, "", "."):
                out[i].append((d, float(v)))
        time.sleep(0.3)
    return out


def stats(series, unit):
    """series: [(date, v)] 오래된→최근"""
    if not series:
        return None
    ds = [d for d, _ in series]
    vs = [v for _, v in series]
    last = vs[-1]

    def back(n):
        return vs[-1 - n] if len(vs) > n else None

    def chg(n):
        b = back(n)
        if b is None:
            return None
        return round((last - b) * 100, 1) if unit == "y" else round((last / b - 1) * 100, 2)
    y1 = vs[-252:]
    pct = round(sum(1 for v in y1 if v <= last) / len(y1) * 100) if len(y1) > 20 else None
    ma = lambda n: sum(vs[-n:]) / n if len(vs) >= n else None
    return {"last": round(last, 4), "date": ds[-1], "d1": chg(1), "w1": chg(5), "m1": chg(21), "m3": chg(63),
            "y1": chg(252) if len(vs) > 252 else None, "pct": pct, "hi": round(max(y1), 4), "lo": round(min(y1), 4),
            "ma21": ma(21), "ma50": ma(50), "ma200": ma(200), "ma21_5": (sum(vs[-26:-5]) / 21 if len(vs) >= 26 else None)}


def fed_path(dff):
    """30일 연방기금 선물 → 앞으로 10개월 평균 정책금리 기대 (지금 · 한 달 전)"""
    codes = "FGHJKMNQUVXZ"
    t = now_kst().date()
    out = []
    for i in range(11):
        y, m = t.year + (t.month - 1 + i) // 12, (t.month - 1 + i) % 12 + 1
        sym = f"ZQ{codes[m - 1]}{str(y)[2:]}.CBT"
        try:
            s, _ = yahoo(sym, "3mo")
        except Exception as e:                                  # noqa: BLE001
            log("  선물 없음", sym, e)
            continue
        if not s:
            continue
        now = 100 - s[-1][1]
        ago = 100 - s[-22][1] if len(s) > 22 else None
        out.append({"m": f"{y}-{m:02d}", "sym": sym, "now": round(now, 3), "ago": round(ago, 3) if ago else None})
        time.sleep(0.25)
    eff = dff[-1][1] if dff else None
    meets = []
    for d in FOMC:
        md = dt.date.fromisoformat(d)
        if md < t:
            continue
        nm = f"{md.year + md.month // 12}-{md.month % 12 + 1:02d}"          # 회의 다음 달 평균 = 회의 뒤 금리
        p = next((x for x in out if x["m"] == nm), None)
        if p and eff is not None:
            meets.append({"date": d, "rate": p["now"], "bp": round((p["now"] - eff) * 100), "ago_bp": round((p["ago"] - eff) * 100) if p["ago"] else None})
    return {"eff": eff, "eff_date": dff[-1][0] if dff else None, "months": out, "meets": meets[:8]}


def eps_trend():
    """선행 EPS(야후, 데스크 수집) — 시총 상위 100 보통주 합계의 7·30·90일 변화 + 삼성전자·하이닉스"""
    fs = sorted(EPS.glob("????-??.csv"))
    if not fs:
        return None
    rows = list(csv.DictReader(open(fs[-1], encoding="utf-8")))
    if len(fs) > 1 and len(rows) < 50:
        rows = list(csv.DictReader(open(fs[-2], encoding="utf-8"))) + rows
    last = max(r["date"] for r in rows)
    cur = [r for r in rows if r["date"] == last and r.get("fwd_cur")]

    def f(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    cur = [r for r in cur if f(r["mcap"]) and f(r["fwd_cur"]) and f(r["fwd_30d"]) and f(r["fwd_90d"]) and f(r["fwd_7d"])]
    cur.sort(key=lambda r: -f(r["mcap"]))
    top = cur[:100]

    def agg(k):          # 이익 합계 = 시총 × (EPS/가격) 비율로 묶기 어려워 시총 가중 평균 변화율로
        w = sum(f(r["mcap"]) for r in top)
        return round(sum(f(r["mcap"]) * (f(r["fwd_cur"]) / f(r[k]) - 1) for r in top) / w * 100, 2)
    one = {}
    for r in cur:
        if r["code"] in ("005930", "000660"):
            one[r["name"]] = {k: round((f(r["fwd_cur"]) / f(r[f"fwd_{k}"]) - 1) * 100, 1) for k in ("7d", "30d", "90d")}
    up_n = sum(1 for r in top if f(r["fwd_cur"]) > f(r["fwd_30d"]) * 1.005)
    dn_n = sum(1 for r in top if f(r["fwd_cur"]) < f(r["fwd_30d"]) * 0.995)
    return {"date": last, "n": len(top), "d7": agg("fwd_7d"), "d30": agg("fwd_30d"), "d90": agg("fwd_90d"),
            "up30": up_n, "dn30": dn_n, "stocks": one}


def checklist(B, fp, eps):
    """매크로 점검표 — 주식에 우호(+1) · 중립(0) · 비우호(−1). 규칙은 단순하게, 근거 숫자와 함께."""
    C = []

    def add(key, name, st, val, rule, note=""):
        C.append({"key": key, "name": name, "s": st, "val": val, "rule": rule, "note": note})
    if fp and fp["months"] and fp["eff"] is not None:
        six = fp["months"][min(6, len(fp["months"]) - 1)]
        bp = round((six["now"] - fp["eff"]) * 100)
        ago = round((six["ago"] - fp["eff"]) * 100) if six["ago"] else None
        st = -1 if bp >= 15 else 1 if bp <= -15 else 0
        add("policy", "정책금리 기대", st, f"{six['m'][2:].replace('-', '년 ')}월까지 {bp:+d}bp" + (f" (한 달 전 {ago:+d}bp)" if ago is not None else ""),
            "연방기금 선물이 6개월 뒤 정책금리를 지금보다 0.15%p 이상 높게 보면 비우호(인상 반영), 0.15%p 이상 낮게 보면 우호(인하 반영)")

    def mv(k, name, th, unit_word, rule):
        b = B.get(k)
        if not b or b.get("m1") is None:
            return
        v = b["m1"]
        st = -1 if v >= th else 1 if v <= -th else 0
        add(k, name, st, f"{b['last']:.2f} · 한 달 {v:+.1f}{unit_word}", rule)
    mv("us2y", "미 2년 금리", 20, "bp", "한 달(21거래일) 동안 0.2%p 이상 오르면 비우호, 0.2%p 이상 내리면 우호 — 2년물은 정책금리 기대를 가장 빨리 반영")
    mv("us10y", "미 10년 금리", 20, "bp", "한 달 동안 0.2%p 이상 오르면 비우호(주식 할인율 상승), 0.2%p 이상 내리면 우호")
    mv("dxy", "달러 강세", 2, "%", "달러 지수가 한 달 동안 2% 이상 오르면 비우호(신흥국 자금 이탈), 2% 이상 내리면 우호")
    mv("usdkrw", "원/달러", 2, "%", "원/달러가 한 달 동안 2% 이상 오르면(원화 약세) 외국인 수급에 비우호, 2% 이상 내리면 우호")
    mv("wti", "유가", 10, "%", "WTI 가 한 달 동안 10% 이상 오르면 물가·금리 부담으로 비우호, 10% 이상 내리면 우호")
    v, h = B.get("vix"), B.get("hy")
    if v:
        st = -1 if v["last"] >= 25 else 1 if v["last"] <= 15 else 0
        hy_up = h and h.get("m1") is not None and h["m1"] >= 50
        if hy_up:
            st = -1
        add("risk", "위험 선호", st, f"VIX {v['last']:.1f}" + (f" · 하이일드 가산금리 한 달 {h['m1']:+.0f}bp" if h and h.get('m1') is not None else ""),
            "VIX 25 이상이거나 하이일드 가산금리가 한 달 동안 0.5%p 이상 벌어지면 비우호, VIX 15 이하면 우호")
    s = B.get("sox")
    if s and s.get("ma50") and s.get("ma200"):
        st = 1 if s["last"] > s["ma50"] and s["last"] > s["ma200"] else -1 if s["last"] < s["ma50"] and s["last"] < s["ma200"] else 0
        add("semi", "반도체 추세", st, f"SOX {s['last']:,.0f} · 50일선 {s['last'] / s['ma50'] * 100 - 100:+.1f}% · 200일선 {s['last'] / s['ma200'] * 100 - 100:+.1f}%",
            "필라델피아 반도체 지수가 50일선·200일선 모두 위면 우호, 모두 아래면 비우호")
    k = B.get("kospi")
    if k and k.get("ma21") and k.get("ma21_5"):
        rising = k["ma21"] > k["ma21_5"]
        st = 1 if k["last"] > k["ma21"] and rising else -1 if k["last"] < k["ma21"] and not rising else 0
        add("kospi", "코스피 21일선", st, f"{k['last']:,.0f} · 21일선 {k['last'] / k['ma21'] * 100 - 100:+.1f}% · 21일선 {'오름' if rising else '내림'}",
            "코스피가 21일 이동평균 위이고 그 선이 5일 전보다 높으면 우호, 아래이고 선이 내려가면 비우호")
    if eps:
        d = eps["d30"]
        st = 1 if d >= 1 else -1 if d <= -1 else 0
        add("eps", "이익 전망 (한국 상위 100)", st, f"30일 {d:+.1f}% · 오른 {eps['up30']} / 내린 {eps['dn30']}종목",
            "시총 상위 100종목의 12개월 선행 EPS(증권사 평균)가 30일 동안 시총 가중 1% 이상 오르면 우호, 1% 이상 내리면 비우호")
    return C


# ───────────────────────── 헤드라인 ─────────────────────────
_robots = {}


def allowed(u):
    p = up.urlparse(u)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        r = urp.RobotFileParser()
        try:
            t = S.get(base + "/robots.txt", timeout=10)
            r.parse([] if t.status_code >= 400 or "<html" in t.text[:500].lower() else t.text.splitlines())
        except Exception:                                       # noqa: BLE001
            r.parse([])
        _robots[base] = r
    return _robots[base].can_fetch(UA, u)


def clean(s):
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    s = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s)))
    return re.sub(r"\s+", " ", s).strip()


def pdate(s):
    s = clean(s)
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            m = re.match(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})", s)
            if not m:
                return None
            d = dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}")
    if d.tzinfo is None:
        d = d.replace(tzinfo=KST)
    return d.astimezone(KST)


def tag(blk, *names):
    for n in names:
        m = re.search(rf"<{n}\b[^>]*?(?:/>|>(.*?)</{n}>)", blk, re.S | re.I)
        if m:
            if n == "link" and not (m.group(1) or "").strip():
                h = re.search(r'href="([^"]+)"', m.group(0))
                if h:
                    return h.group(1)
                continue
            return m.group(1) or ""
    return ""


def feed(key, name, kind, url, since):
    since = slow_since(kind, since)
    if not allowed(url):
        log(f"  {name}: robots 금지 → 건너뜀")
        return []
    try:
        t = S.get(url, timeout=25).text
    except Exception as e:                                      # noqa: BLE001
        log(f"  {name}: 못 받음 {e}")
        return []
    out = []
    blks = re.findall(r"<(?:item|entry)\b.*?</(?:item|entry)>", t, re.S | re.I)
    undated = not any(pdate(tag(b, "pubDate", "published", "updated", "dc:date")) for b in blks[:3])
    for i, blk in enumerate(blks):
        title = clean(tag(blk, "title"))
        link = clean(tag(blk, "link", "guid"))
        if link.startswith("/"):                                   # 상대 주소 피드(DRAMeXchange)
            link = up.urljoin(url, link)
        d = pdate(tag(blk, "pubDate", "published", "updated", "dc:date"))
        if d is None and undated and i < 12:
            d = now_kst()                                   # 날짜를 안 주는 피드(닛케이 아시아): 맨 위 12건만 '지금'으로
        if not title or not link.startswith("http") or not d or d < since or title.startswith("[게시판]"):
            continue
        desc = clean(tag(blk, "description", "summary", "content:encoded", "content"))[:600]
        h = item(key, name, kind, title, link, d, desc)
        if h:
            out.append(h)
    log(f"  {name}: {len(out)}건")
    return out


def slow_since(kind, since):
    """중앙은행·리서치·반도체 업계는 글이 드물어 최소 4일"""
    return min(since, now_kst() - dt.timedelta(hours=96)) if kind in ("cb", "rs", "sc") else since


def item(key, name, kind, title, link, d, desc, need=None):
    text = f"{title} {desc[:200]}"
    if need and not re.search(need, title, re.I):                  # 거르는 말은 제목에서만 (리뷰·기기 글 빼기)
        return None
    cat = next((k for k, rx in CAT_RE if rx.search(text)), None)
    if cat is None:
        if kind in ("nw", "sc"):                                # 뉴스·반도체 업계는 분류에 안 맞으면 버림
            return None
        cat = "rates" if kind == "cb" else "etc"
    return {"src": name, "skey": key, "kind": kind, "cat": cat, "title": title, "link": link,
            "t": d.strftime("%Y-%m-%d %H:%M"), "desc": desc}


def page_meta(u):
    """글 페이지의 제목·요약 (og:title·og:description → <title>·description)"""
    if not allowed(u):
        return None, ""
    r = S.get(u, timeout=25)
    if r.status_code >= 400:
        return None, ""
    t = r.text[:400000]

    def meta(*names):
        for n in names:
            m = (re.search(rf'<meta[^>]+(?:property|name)="{n}"[^>]+content="([^"]*)"', t, re.I)
                 or re.search(rf'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="{n}"', t, re.I))
            if m and m.group(1).strip():
                return clean(m.group(1))
        return ""
    title = meta("og:title", "twitter:title") or clean((re.search(r"<title[^>]*>(.*?)</title>", t, re.S | re.I) or [None, ""])[1])
    title = re.sub(r"\s*[|–—-]\s*(Goldman Sachs|J\.P\. Morgan|JPMorgan Chase|MUFG Research|Counterpoint Research|Counterpoint)\s*$", "", title, flags=re.I)
    if not title or re.search(r"\b(404|page not found)\b", title, re.I):
        return None, ""
    return title, meta("og:description", "description", "twitter:description")[:600]


def sitemap_src(key, name, kind, urls, pat, cap, need, since):
    since = slow_since(kind, since)
    today = now_kst().date()
    prev = (today.replace(day=1) - dt.timedelta(days=1))
    es = {}
    for u in urls:
        u = u.format(this=today.strftime("%Y-%m"), prev=prev.strftime("%Y-%m"))
        if not allowed(u):
            log(f"  {name}: robots 금지 → 건너뜀")
            return []
        try:
            t = S.get(u, timeout=30).text
        except Exception as e:                                  # noqa: BLE001
            log(f"  {name}: 사이트맵 못 받음 {e}")
            continue
        for blk in re.findall(r"<url>(.*?)</url>", t, re.S):
            loc = re.search(r"<loc>\s*([^<]+?)\s*</loc>", blk)
            lm = re.search(r"<lastmod>\s*([^<]+?)\s*</lastmod>", blk)
            if not loc or not lm:
                continue
            link = html.unescape(loc.group(1))
            d = pdate(html.unescape(lm.group(1)))
            if d and d >= since and re.search(pat, link):
                es[link] = max(d, es.get(link, d))
        time.sleep(0.2)
    out = []
    for link, d in sorted(es.items(), key=lambda x: x[1], reverse=True)[:cap * 2]:
        try:
            title, desc = page_meta(link)
        except Exception as e:                                  # noqa: BLE001
            log(f"  {name}: 글 못 받음 {link} {e}")
            continue
        time.sleep(0.25)
        if not title:
            continue
        h = item(key, name, kind, title, link, d, desc, need)
        if h:
            out.append(h)
        if len(out) >= cap:
            break
    log(f"  {name}: {len(out)}건 (사이트맵 새 글 {len(es)})")
    return out


def trendforce(since):
    since = slow_since("sc", since)
    if not allowed(TRENDFORCE):
        return []
    try:
        t = S.get(TRENDFORCE, timeout=25).text
    except Exception as e:                                      # noqa: BLE001
        log("  트렌드포스: 못 받음", e)
        return []
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="([^"]*/presscenter/news/(\d{8})-\d+\.html)"[^>]*>(.*?)</a>', t, re.S | re.I):
        link = up.urljoin(TRENDFORCE, html.unescape(m.group(1)))
        title = clean(m.group(3))
        if link in seen or len(title) < 20:
            continue
        seen.add(link)
        d = dt.datetime.strptime(m.group(2), "%Y%m%d").replace(hour=12, tzinfo=dt.timezone(dt.timedelta(hours=8))).astimezone(KST)
        if d < since:
            continue
        h = item("tf", "TrendForce", "sc", title, link, d, "")
        if h:
            out.append(h)
    log(f"  트렌드포스: {len(out)}건")
    return out


def mem_spot(day):
    """DRAMeXchange 첫 화면 현물가 표 → 기록 파일에 쌓고 1주·1달 변화 (사이트에는 안 올림)"""
    if not allowed(DRAMX):
        return []
    t = S.get(DRAMX, timeout=25).text
    stamps = [(m.start(), clean(m.group(1))) for m in re.finditer(r"Last Update:?\s*([^<]{0,40})", t)]
    rows = {}
    for tm in re.finditer(r"<table\b.*?</table>", t, re.S | re.I):
        before = [s for s in stamps if s[0] < tm.start()]           # 갱신 시각은 표 바로 앞에 있음
        near = before[-1][1] if before else ""
        for r in re.findall(r"<tr\b.*?</tr>", tm.group(0), re.S | re.I):
            c = [clean(x) for x in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", r, re.S | re.I)]
            if len(c) >= 7:
                rows.setdefault(c[0], (c, near))
    hist_f = WORK / "memory_spot.json"
    hist = json.loads(hist_f.read_text(encoding="utf-8")) if hist_f.exists() else {}
    out = []
    for raw, ko in MEM_ITEMS:
        if raw not in rows:
            continue
        c, upd = rows[raw]
        try:
            avg = float(c[5].replace(",", ""))
        except ValueError:
            continue
        m = re.match(r"([A-Za-z]{3})\w*\.?\s*(\d{1,2})\s+(\d{4})", upd)
        try:
            ud = dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%b %d %Y").date().isoformat() if m else day
        except ValueError:
            ud = day
        h = hist.setdefault(raw, {})
        h[ud] = avg                                                  # 표 갱신 날짜로 기록 (멈춘 표가 가짜 '변화 없음'을 만들지 않게)
        ds = sorted(h)

        def ago(n):
            ref = (dt.date.fromisoformat(ud) - dt.timedelta(days=n)).isoformat()
            back = [x for x in ds if x <= ref]
            return round((avg / h[back[-1]] - 1) * 100, 1) if back else None
        stale = (dt.date.fromisoformat(day) - dt.date.fromisoformat(ud)).days > 7
        out.append({"name": ko, "raw": raw, "avg": avg, "chg": c[6], "upd": ud, "stale": stale,
                    "w1": ago(7), "m1": ago(30), "n": len(ds)})
    WORK.mkdir(parents=True, exist_ok=True)
    hist_f.write_text(json.dumps(hist, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")
    return out


def digest(hours):
    """국내 증권사 리포트 요약(리포트 탭) — 우리 말 정리본. 2차 자료"""
    af, df = DIGEST / "ai.json", DIGEST / "data.json"
    if not af.exists():
        return None
    a = json.loads(af.read_text(encoding="utf-8"))
    d = json.loads(df.read_text(encoding="utf-8")) if df.exists() else {}
    since = (now_kst() - dt.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    recs = [r for r in d.get("recs", []) if r.get("d", "") >= since and r.get("k") in ("매크로", "산업", "해외종목") and r.get("rw")]
    pri = lambda r: (0 if r["k"] == "매크로" else 1 if (r.get("ind") or "") in ("반도체", "소프트웨어·AI") else 2, r["d"])
    recs.sort(key=lambda r: r["d"], reverse=True)
    recs.sort(key=lambda r: pri(r)[0])
    days = a.get("days") or {}
    last_day = max(days) if days else None
    return {"built": d.get("built"), "macro": a.get("macro"), "industry": {k: v for k, v in (a.get("industry") or {}).items()
                                                                            if k in ("반도체", "소프트웨어·AI", "정유·화학")},
            "day": days.get(last_day) if last_day else None, "recs": recs[:30]}


def headlines(hours):
    since = now_kst() - dt.timedelta(hours=hours)
    allh = []
    for k, n, kind, u in FEEDS:
        allh += feed(k, n, kind, u, since)
        time.sleep(0.2)
    for k, n, kind, urls, pat, cap, need in SITEMAPS:
        try:
            allh += sitemap_src(k, n, kind, urls, pat, cap, need, since)
        except Exception as e:                                  # noqa: BLE001
            log(f"  {n}: 실패 {e}")
    try:
        allh += trendforce(since)
    except Exception as e:                                      # noqa: BLE001
        log("  트렌드포스: 실패", e)
    seen, out = set(), []
    for h in sorted(allh, key=lambda x: x["t"], reverse=True):
        nt = re.sub(r"\W+", "", h["title"].lower())[:70]
        if nt in seen:
            continue
        seen.add(nt)
        out.append(h)
    for i, h in enumerate(out, 1):
        h["id"] = f"h{i}"
    return out


# ───────────────────────── 쓰기 ─────────────────────────
def fmt(b, unit):
    if not b:
        return "–"
    v = b["last"]
    s = f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}"
    u = "bp" if unit == "y" else "%"
    ch = lambda x: "–" if x is None else f"{x:+.1f}{u}" if unit == "y" else f"{x:+.2f}%"
    return f"{s} | 1일 {ch(b['d1'])} | 1주 {ch(b['w1'])} | 1달 {ch(b['m1'])} | 3달 {ch(b['m3'])} | 1년 위치 {b['pct']}% ({b['date']})"


def news_hours(day):
    """헤드라인 기간: 직전에 올린 글 시각부터(+6시간 겹침). 매일(주말 포함) 쓰므로 보통 30시간, 하루 이상 빠졌으면 그만큼 늘림"""
    try:
        L = json.loads((SITE / "list.json").read_text(encoding="utf-8"))
        prev = max((x for x in L if x.get("date", "") < day.isoformat()), key=lambda x: x["date"])
        made = dt.datetime.strptime(prev.get("made") or prev["date"] + " 08:30", "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        h = (now_kst() - made).total_seconds() / 3600 + 6
    except Exception:                                           # noqa: BLE001  (첫 글·목록 없음)
        h = 30
    return int(min(96, max(30, h)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=now_kst().date().isoformat())
    ap.add_argument("--hours", type=int, default=None, help="헤드라인 기간 (기본: 직전 글 이후 + 6시간, 30~96시간)")
    a = ap.parse_args()
    day = dt.date.fromisoformat(a.date)
    hours = a.hours or news_hours(day)

    log("[숫자] 미 재무부 금리 곡선")
    B, SER, ust_rows = {}, {}, []
    try:
        ust_rows = treasury()
        log("  ", ust_rows[-1][0], ust_rows[-1][1].get("10 Yr"))
    except Exception as e:                                      # noqa: BLE001
        log("  재무부 못 받음", e)
    log("[숫자] FRED")
    start = (day - dt.timedelta(days=800)).isoformat()
    try:
        F = fred([s for _, _, _, src, s, _ in INSTR if src == "fred"], start)
    except Exception as e:                                      # noqa: BLE001
        log("  FRED 못 받음", e)
        F = {}
    asof = {}
    for key, name, grp, src, sym, unit in INSTR:
        try:
            if src == "ust":
                ser = [(d, r[sym]) for d, r in ust_rows if sym in r]
                asof[key] = ser[-1][0] if ser else None
            elif src == "fred":
                ser = F.get(sym, [])
                asof[key] = ser[-1][0] if ser else None
            else:
                ser, asof[key] = yahoo(sym)
                time.sleep(0.25)
        except Exception as e:                                  # noqa: BLE001
            log("  못 받음", name, e)
            ser = []
        st = stats(ser, unit)
        if st:
            B[key] = st
            SER[key] = [[d[2:].replace("-", ""), round(v, 4)] for d, v in ser[-260:]]
    # 재무부 곡선이 늦으면(아침 일찍) 10년·30년·3개월은 야후로 보충
    try:
        for key, sym in (("us10y", "^TNX"), ("us30y", "^TYX"), ("us3m", "^IRX")):
            ys, t = yahoo(sym, "1mo")
            if key in B and ys and ys[-1][0] > B[key]["date"]:
                B[key]["live"] = {"last": round(ys[-1][1], 3), "date": ys[-1][0], "bp": round((ys[-1][1] - B[key]["last"]) * 100, 1)}
    except Exception as e:                                      # noqa: BLE001
        log("  야후 금리 보충 실패", e)
    log("[숫자] 연준 경로 (연방기금 선물)")
    fp = fed_path(F.get("DFF", []))
    log("  ", [(m["m"], m["now"]) for m in fp["months"][:7]])
    curve = None
    if ust_rows:
        tenors = ["1 Mo", "3 Mo", "6 Mo", "1 Yr", "2 Yr", "3 Yr", "5 Yr", "7 Yr", "10 Yr", "20 Yr", "30 Yr"]
        pick = lambda r: [r[1].get(t) for t in tenors]
        last_d = ust_rows[-1][0]
        m1 = ust_rows[-22] if len(ust_rows) > 22 else ust_rows[0]
        y_ago = (dt.date.fromisoformat(last_d) - dt.timedelta(days=365)).isoformat()
        y1 = next((r for r in reversed(ust_rows) if r[0] <= y_ago), ust_rows[0])
        curve = {"tenors": [t.replace(" Mo", "개월").replace(" Yr", "년") for t in tenors],
                 "now": {"d": last_d, "v": pick(ust_rows[-1])}, "m1": {"d": m1[0], "v": pick(m1)}, "y1": {"d": y1[0], "v": pick(y1)}}
        if "us2y" in B and "us10y" in B:
            s = [(d, r["10 Yr"] - r["2 Yr"]) for d, r in ust_rows if "10 Yr" in r and "2 Yr" in r]
            B["s2s10"] = stats(s, "y")
            SER["s2s10"] = [[d[2:].replace("-", ""), round(v, 4)] for d, v in s[-260:]]
    log("[이익 전망] 데스크 선행 EPS")
    try:
        eps = eps_trend()
        log("  ", eps and {k: eps[k] for k in ("date", "d7", "d30", "d90")})
    except Exception as e:                                      # noqa: BLE001
        log("  못 읽음", e)
        eps = None
    chk = checklist(B, fp, eps)
    score = sum(c["s"] for c in chk)
    log("[점검표]", score, [(c["name"], c["s"]) for c in chk])

    log(f"[헤드라인] 최근 {hours}시간")
    H = headlines(hours)
    log("  합계", len(H))
    log("[반도체] 메모리 현물가 (DRAMeXchange)")
    try:
        mem = mem_spot(a.date)
        log("  ", [(m["name"], m["avg"], m["chg"]) for m in mem])
    except Exception as e:                                      # noqa: BLE001
        log("  못 받음", e)
        mem = []
    log("[국내 증권사 리포트 요약] 리포트 탭 결과")
    try:
        dg = digest(max(hours, 40))
        log("  ", dg and f"{dg['built']} · 리포트 {len(dg['recs'])}건")
    except Exception as e:                                      # noqa: BLE001
        log("  못 읽음", e)
        dg = None

    built = now_kst().strftime("%Y-%m-%d %H:%M")
    names = {k: (n, g, u) for k, n, g, _, _, u in INSTR}
    names["s2s10"] = ("2년·10년 금리차", "rates", "y")
    board = [{"key": k, "name": names[k][0], "grp": names[k][1], "unit": names[k][2], **{x: y for x, y in v.items() if not x.startswith("ma")}}
             for k, v in B.items()]
    board.sort(key=lambda x: [i for i, r in enumerate(INSTR) if r[0] == x["key"]][0] if x["key"] != "s2s10" else 3.5)
    site = {"built": built, "date": a.date, "groups": GROUPS, "board": board, "series": SER, "fed": fp, "curve": curve,
            "check": chk, "score": score, "eps": ({k: eps[k] for k in ("date", "n", "d7", "d30", "d90", "up30", "dn30")} if eps else None),
            "cats": CAT_NAME, "kinds": KIND,
            "heads": [{k: h[k] for k in ("id", "src", "kind", "cat", "title", "link", "t")} for h in H[:400]]}
    SITE.mkdir(exist_ok=True)
    (SITE / "data.json").write_text(json.dumps(site, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")

    wd = WORK / a.date
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "input.json").write_text(json.dumps({**site, "eps": eps, "heads": H, "mem": mem, "digest": dg}, ensure_ascii=False, indent=1),
                                   encoding="utf-8", newline="\n")

    # Claude 가 읽을 요약본
    L = [f"# 매크로 자료 {a.date} (모은 시각 {built} KST, 헤드라인 최근 {hours}시간)", ""]
    for g, gname in GROUPS.items():
        L.append(f"## {gname}")
        for x in board:
            if x["grp"] == g:
                live = x.get("live")
                L.append(f"- {x['name']}: {fmt(x, x['unit'])}" + (f" · 야후 실시간 {live['last']} ({live['date']}, {live['bp']:+.1f}bp)" if live else ""))
        L.append("")
    if fp["months"]:
        L.append(f"## 연준 경로 — 실효금리 {fp['eff']}% ({fp['eff_date']})")
        L.append("- 월별 평균 기대(지금 / 한 달 전): " + ", ".join(f"{m['m']} {m['now']:.3f}/{m['ago'] if m['ago'] is None else format(m['ago'], '.3f')}" for m in fp["months"]))
        L.append("- FOMC 회의 뒤 기대(실효금리 대비 bp, 한 달 전): " + ", ".join(f"{m['date']} {m['bp']:+d}({m['ago_bp']})" for m in fp["meets"]))
        L.append("")
    if curve:
        L.append(f"## 미 국채 곡선 (지금 {curve['now']['d']} / 한 달 전 {curve['m1']['d']} / 1년 전 {curve['y1']['d']})")
        L.append("- " + ", ".join(f"{t} {a_}/{b_}/{c_}" for t, a_, b_, c_ in zip(curve["tenors"], curve["now"]["v"], curve["m1"]["v"], curve["y1"]["v"])))
        L.append("")
    if eps:
        L.append(f"## 한국 이익 전망 (선행 EPS, 야후 컨센서스, {eps['date']}) — 시총 상위 {eps['n']} 가중 7일 {eps['d7']:+.2f}% · 30일 {eps['d30']:+.2f}% · 90일 {eps['d90']:+.2f}%, 30일 오른 {eps['up30']}·내린 {eps['dn30']}")
        for n, v in eps["stocks"].items():
            L.append(f"- {n}: 7일 {v['7d']:+.1f}% · 30일 {v['30d']:+.1f}% · 90일 {v['90d']:+.1f}%")
        L.append("")
    L.append(f"## 점검표 합계 {score:+d}")
    for c in chk:
        L.append(f"- {c['name']}: {'우호' if c['s'] > 0 else '비우호' if c['s'] < 0 else '중립'} — {c['val']}")
    L.append("")
    if mem:
        L.append("## 메모리 현물가 (DRAMeXchange 첫 화면 · 달러 · 이 PC 기록으로 1주·1달 변화 — 사이트 숫자판에는 안 올림, 글에 쓸 때 'DRAMeXchange 현물가 기준'이라고 밝힘)")
        for m in mem:
            ch = lambda x: "기록 부족" if x is None else f"{x:+.1f}%"
            L.append(f"- {m['name']} ({m['raw']}): 평균 {m['avg']:,.3f} · 직전 대비 {m['chg']} · 1주 {ch(m['w1'])} · 1달 {ch(m['m1'])} · 표 갱신 {m['upd']}"
                     + (" · ⚠ 오래된 표(7일 넘음) — 글에 쓰지 않음" if m["stale"] else "") + f" · 기록 {m['n']}일")
        L.append("")
    L.append("## 헤드라인 (id · 시각 KST · 매체 · 제목 — 요약 · 링크)")
    for kind in KIND:
        hs = [h for h in H if h["kind"] == kind]
        if not hs:
            continue
        L.append(f"### {KIND[kind]} ({len(hs)}건)")
        cap = 80 if kind == "nw" else 60
        for h in hs[:cap]:
            d = h["desc"][:180]
            L.append(f"- [{h['id']}] {h['t'][5:]} · {h['src']} · [{CAT_NAME[h['cat']]}] {h['title']}" + (f" — {d}" if d and d[:60] not in h["title"] else "") + f" · {h['link']}")
        L.append("")
    if dg:
        L.append(f"## 국내 증권사 리포트 요약 (리포트 탭 · 우리 말 정리본 · {dg['built']} 기준) — 2차 자료")
        L.append("- 쓰는 법: 한국 고유 사실(한국은행·국고채·수출·업종 이익 전망)과 '어떤 해외 원문을 찾아볼지' 단서로만 씁니다. "
                 "증권사가 옮긴 해외 IB 견해는 그 회사 원문이나 해외 매체로 확인한 뒤에만 씁니다. "
                 "근거로 쓰면 reads 에 src '국내 증권사 리포트 요약 (증권사명)', url https://joselee63.github.io/reports.html#macro (또는 #today/날짜, #ind).")
        mc = dg.get("macro") or {}
        wk = mc.get("week") or {}
        if wk:
            L.append(f"### 이번 주 매크로: {wk.get('headline', '')}")
            L += [f"- {p}" for p in wk.get("points", [])]
        for tn, tv in (mc.get("topics") or {}).items():
            L.append(f"### 주제 · {tn} ({tv.get('tone', '')}): {tv.get('headline', '')}")
            L += [f"- {p}" for p in tv.get("points", [])[:3]]
        for iname, iv in (dg.get("industry") or {}).items():
            L.append(f"### 업종 · {iname} ({iv.get('tone', '')}): {iv.get('headline', '')}")
            L += [f"- {p}" for p in iv.get("points", [])[:3]]
        day_ = dg.get("day") or {}
        if day_:
            L.append(f"### 그날 요약 {day_.get('date', '')}: {day_.get('headline', '')}")
            L += [f"- {p}" for p in day_.get("summary", [])]
        if dg["recs"]:
            L.append(f"### 최근 리포트 ({len(dg['recs'])}건 · 매크로 → 반도체·AI → 그 밖)")
            for r in dg["recs"]:
                rw = r.get("rw") or {}
                nums = " / ".join((rw.get("numbers") or [])[:3])
                L.append(f"- {r['d'][5:]} · {r.get('b', '')} · {r['k']}·{r.get('ind') or ''} · {r.get('t', '')} — {rw.get('thesis', '')}"
                         + (f" [숫자] {nums}" if nums else "") + (f" [요지] {rw['take']}" if rw.get("take") else ""))
        L.append("")
    (wd / "input.md").write_text("\n".join(L), encoding="utf-8", newline="\n")
    log(f"[완료] {wd / 'input.md'}  ·  {SITE / 'data.json'}")


if __name__ == "__main__":
    main()
