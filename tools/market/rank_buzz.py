"""댓글 폭발 (랭킹 뉴스 rank.json 의 buzz) — 주식 · 코인 커뮤니티에서 댓글이 빨리 늘어난 글. rank_news.py 가 부름

출처 (2026-11-30 robots.txt 허용 확인, 실행마다 목록 첫 쪽만 한 번씩 요청 · 글 본문은 받지 않음)
  · 디시인사이드 한국주식 · 코스피 · 미국주식 · 해외주식 · 나스닥 마이너 갤러리, 비트코인 갤러리 — 개념글 목록 (100개)
  · 아카라이브 주식 채널 개념글 · 코인판 HOT 도 robots.txt 는 허용하지만 GitHub 서버 접속을 거부(HTTPError)해서 꺼 둠.
    차단을 우회하지 않는다. 내 PC 에서는 받아짐 — 파서는 남겨 둠.
  네이버 · 네이트 뉴스 댓글은 robots.txt 가 수집을 막고, 다음은 댓글 순위 페이지가 없어져서 쓰지 않는다.
  클리앙 주식한당은 글 · 댓글이 너무 적어(첫 쪽 30글이 일주일치, 댓글 0~1개) 뺐다.
보여 주는 것: 제목(욕설은 ○ 로 가림, 혐오 표현 · 성적인 제목은 뺌) · 원문 링크 · 댓글 · 조회 · 추천 수
시간당 댓글: 지난 실행 기록(data 브랜치 news/buzz/seen.json)이 40분 이상 전에 있으면 그 뒤 늘어난 수 ÷ 지난 시간,
            처음 본 글이면 올린 뒤 평균(1시간 미만은 1시간으로).
"""
import datetime as dt
import json
import re
import time

import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (kr-sector-charts rank-news)"}
DC = "https://gall.dcinside.com"
# (키, 표시 이름, 주소, 기본 분류, 읽는 방식)
SRC = [
    ("dc_kr", "디시 한국주식", DC + "/mgallery/board/lists/?id=krstock&exception_mode=recommend&list_num=100", "국내주식", "dc"),
    ("dc_kospi", "디시 코스피", DC + "/mgallery/board/lists/?id=kospi&exception_mode=recommend&list_num=100", "국내주식", "dc"),
    ("dc_us", "디시 미국주식", DC + "/mgallery/board/lists/?id=stockus&exception_mode=recommend&list_num=100", "미국주식", "dc"),
    ("dc_ten", "디시 해외주식", DC + "/mgallery/board/lists/?id=tenbagger&exception_mode=recommend&list_num=100", "미국주식", "dc"),
    ("dc_ndq", "디시 나스닥", DC + "/mgallery/board/lists/?id=nasdaq&exception_mode=recommend&list_num=100", "미국주식", "dc"),
    ("dc_btc", "디시 비트코인", DC + "/board/lists/?id=bitcoins_new1&exception_mode=recommend", "코인", "dc"),
    # GitHub 서버에서 거부됨(2026-11-30) — 다시 받아지면 켬
    # ("arca", "아카라이브 주식", "https://arca.live/b/stock?mode=best", None, "arca"),
    # ("coinpan", "코인판", "https://coinpan.com/hot", "코인", "coinpan"),
]
WINDOW_H, KEEP_H, MIN_CM = 24, 48, 5
SKIP_HEAD = re.compile(r"공지|AD|설문|광고|이벤트|홍보")
# 욕설은 글자 수만큼 ○ 로 가림
MASK = re.compile(r"씨\s?발|시발(?!점)|씨바|씹|ㅅㅂ|ㅆㅂ|ㅄ|ㅂㅅ|병\s?신|븅신|좆|존나|졸라|ㅈㄴ|ㅈ같|ㅈ까|새끼|섀끼|새기|색기|색끼|개새|개색|"
                  r"지랄|ㅈㄹ|염병|니미|느금|애미|애비|엠창|미친놈|미친년|등신|썅|"
                  r"(?<![가-힣ㄱ-ㅎㅏ-ㅣ])ㅗ+(?![가-힣ㄱ-ㅎㅏ-ㅣ])")
# 혐오 · 성적인 표현 · 극단적인 말이 든 제목은 아예 뺌
DROP = re.compile(r"홍어|짱깨|짱개|쪽바리|틀딱|한남충|김치녀|된장녀|메갈|일베충|급식충|맘충|똥남아|ㅗㅜㅑ|섹스|섹드립|창녀|오나홀|야동|딸딸|떡치|"
                  r"(?<![가-힣])[보자]지(?=[^\s가-힣]|$)|자살|뒤져라|죽어라|한강\s?(물|가|간다|각|행)|"
                  r"차단\s?예정|차단당|파딱|매니저|갤\s?규칙|이용\s?규칙|^주챈")          # 끝 줄 = 게시판 운영 이야기
# 아카라이브는 잡담(💬)이 많아서, 이 머리말이거나 제목에 돈 · 시장 이야기가 있는 글만 (디시 · 코인판은 주식 · 코인 게시판 개념글이라 그대로)
OK_HEAD = {"포폴·계좌인증", "분석", "정보", "지식보관소"}
REL = re.compile(r"잃|손절|익절|수익|손실|물렸|물림|계좌|매수|매도|풀매|존버|상한가|하한가|정산|국장|미장|코스피|코스닥|나스닥|떡상|떡락|폭락|폭등|"
                 r"반등|시드|레버|숏|청산|배당|공매|개미|세력|주가|종목|주식|장투|단타|스윙|차트|금리|환율|달러|코인|비트|상폐|퇴학|어닝|실적|ETF|"
                 r"매매|투자|부자|월급|연봉|세금|과세|종부세|부동산|집값|증권|은행|반도체|원금|평단|익절|물타|불타|증시|시총|상장")


def clean(h):
    h = re.sub(r"\s+", " ", h).strip()
    h = re.sub(r"(.)\1{4,}", r"\1\1\1\1", h)                          # ㅋㅋㅋㅋㅋㅋㅋ… → ㅋㅋㅋㅋ
    h = MASK.sub(lambda m: "○" * len(re.sub(r"\s", "", m[0])), h)
    return h[:90] + ("…" if len(h) > 90 else "")


def num(s):
    s = re.sub(r"[^\d]", "", s or "")
    return int(s) if s else 0


def parse_dc(soup, base, now):
    out = []
    for r in soup.select("tr.ub-content"):
        no = r.select_one("td.gall_num")
        a = r.select_one("td.gall_tit a[href*='/view']")
        d = r.select_one("td.gall_date")
        if not (no and a and d and d.get("title")) or not no.get_text(strip=True).isdigit():
            continue
        hs = list((r.select_one("td.gall_subject") or no).stripped_strings)
        head = re.sub(r"[^\w가-힣·&]+", "", hs[-1]) if hs else ""         # 말머리는 짧은 이름 · 긴 이름 두 번 들어 있음 → 마지막(긴 것)만
        if SKIP_HEAD.search(head):
            continue
        m = re.search(r"[?&]id=([\w-]+).*?[&?]no=(\d+)", a["href"])
        if not m:
            continue
        path = "/mgallery/board/view/" if "/mgallery/" in a["href"] else "/board/view/"
        rp = r.select_one(".reply_num")
        out.append({"h": a.get_text(" ", strip=True), "u": f"{base}{path}?id={m[1]}&no={m[2]}", "head": head,
                    "t": dt.datetime.strptime(d["title"], "%Y-%m-%d %H:%M:%S"), "cm": num(rp.get_text() if rp else ""),
                    "v": num((r.select_one("td.gall_count") or no).get_text()), "r": num((r.select_one("td.gall_recommend") or no).get_text())})
    return out


def parse_arca(soup, base, now):
    out = []
    for a in soup.select("a.vrow"):
        if "notice" in (a.get("class") or []):
            continue
        t = a.select_one(".col-title .title")
        tm = a.select_one("time[datetime]")
        head = " ".join(b.get_text(strip=True) for b in a.select(".badge"))
        if not (t and tm) or SKIP_HEAD.search(head):
            continue
        utc = dt.datetime.fromisoformat(tm["datetime"].replace("Z", "+00:00"))
        cm = a.select_one(".comment-count")
        href = re.sub(r"\?.*$", "", a.get("href", ""))
        out.append({"h": t.get_text(" ", strip=True), "u": "https://arca.live" + href, "head": re.sub(r"^[^\w가-힣]+", "", head),
                    "t": utc.astimezone(dt.timezone(dt.timedelta(hours=9))).replace(tzinfo=None), "cm": num(cm.get_text() if cm else ""),
                    "v": num((a.select_one(".col-view") or t).get_text()), "r": num((a.select_one(".col-rate") or t).get_text())})
    return out


def parse_coinpan(soup, base, now):
    out = []
    for r in soup.select("table tbody tr"):
        a = r.select_one("td.title a[href]")
        tt = r.select_one("td.time")
        nos = r.select("td.no")
        if not (a and tt and nos) or not nos[0].get_text(strip=True).isdigit():
            continue
        s = tt.get_text(strip=True)
        if re.fullmatch(r"\d{1,2}:\d{2}", s):                           # 오늘 올린 글은 시각만
            hh, mm = map(int, s.split(":"))
            t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if t > now + dt.timedelta(minutes=5):
                t -= dt.timedelta(days=1)
        else:                                                           # 그 전 글은 날짜만 → 그날 정오로 셈
            try:
                t = dt.datetime.strptime(s, "%Y.%m.%d").replace(hour=12)
            except ValueError:
                continue
        cm = r.select_one("td.title a[href*='#comment'] .number")
        vt = r.select_one("td.voted")
        out.append({"h": a.get_text(" ", strip=True), "u": base + a["href"], "head": nos[1].get_text(strip=True) if len(nos) > 1 else "",
                    "t": t, "cm": num(cm.get_text() if cm else ""), "v": num((r.select_one("td.readed") or tt).get_text()),
                    "r": num((vt.get_text() if vt else "0").split("-")[0])})
    return out


PARSE = {"dc": (parse_dc, DC), "arca": (parse_arca, "https://arca.live"), "coinpan": (parse_coinpan, "https://coinpan.com")}


def collect(store, now, log):
    """store: data 브랜치 news/buzz 폴더 · now: 한국 시각(naive) → 글 목록 (시간당 댓글 빠른 순)"""
    seen_p = store / "seen.json"
    try:
        seen = json.loads(seen_p.read_text(encoding="utf-8")) if seen_p.exists() else {}
    except ValueError:
        seen = {}
    ts = time.time()
    S = requests.Session()
    S.headers.update(UA)
    posts, got = [], {}
    for key, label, url, dcat, kind in SRC:
        fn, base = PARSE[kind]
        try:
            r = S.get(url, timeout=20)
            r.raise_for_status()
            rows = fn(BeautifulSoup(r.text, "html.parser"), base, now)
        except Exception as e:  # noqa: BLE001
            log.append(f"{label} 받기 실패 {type(e).__name__}")
            rows = []
        got[label] = len(rows)
        if not rows:
            log.append(f"{label} 0건")
        for x in rows:
            x.update(k=key, src=label, dc=dcat)
        posts += rows
        time.sleep(1.0)
    out = []
    for x in posts:
        age = (now - x["t"]).total_seconds() / 3600
        h = seen.setdefault(x["u"], [])
        old = [p for p in h if ts - p[0] >= 40 * 60]
        h.append([round(ts), x["cm"]])
        if age > WINDOW_H or x["cm"] < MIN_CM or DROP.search(x["h"]):
            continue
        if old:
            p = max(old, key=lambda p: p[0])
            sp, how = max(0.0, (x["cm"] - p[1]) / ((ts - p[0]) / 3600)), "since"
        else:
            sp, how = x["cm"] / max(1.0, age), "avg"
        out.append({"h": clean(x["h"]), "u": x["u"], "src": x["src"], "k": x["k"], "dc": x["dc"], "head": x["head"][:12],
                    "cm": x["cm"], "v": x["v"], "r": x["r"], "t": x["t"].strftime("%m/%d %H:%M"), "age": round(max(0.0, age), 1),
                    "sp": round(sp, 1), "how": how})
    cut = ts - KEEP_H * 3600
    seen = {u: [p for p in h if p[0] >= cut][-6:] for u, h in seen.items()}
    seen = {u: h for u, h in seen.items() if h}
    store.mkdir(parents=True, exist_ok=True)
    seen_p.write_text(json.dumps(seen, separators=(",", ":")), encoding="utf-8", newline="\n")
    out.sort(key=lambda x: (-x["sp"], -x["cm"]))
    print("댓글 폭발: " + " · ".join(f"{k} {v}" for k, v in got.items()) + f" → 최근 {WINDOW_H}시간 댓글 {MIN_CM}개 이상 {len(out)}건")
    return out, got
