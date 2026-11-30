"""랭킹 뉴스 (사이트 rank.json) — 주식 · 미국주식 · 코인 위주 경제 뉴스 순위. GitHub 워크플로 news.yml 이 실행

입력
  · 언론사 · 코인 매체 RSS (아래 FEEDS, 2026-11-29 robots.txt 허용 확인) → data 브랜치 news/rank/날짜.jsonl 에 쌓음 (10일 보관)
    네이버 뉴스 · 금융은 robots.txt 가 모든 수집을 막아서 쓰지 않는다. 그래서 조회수 · 댓글 수 대신
    '여러 매체가 같은 이야기를 함께 다룬 정도'로 순위를 매긴다.
  · 구글 트렌드 한국 RSS (검색 급상승)
  · universe.csv (릴리스 closebet-data, 상장 종목 이름) + rank_names.txt (미국 종목 · 코인 · 줄임말) + rank_topics.txt (분류 사전)
출력 rank.json
  · issues : 지금 큰 이슈 — 최근 24시간 기사를 제목 단어로 묶고 '다룬 매체 수 · 최근 3시간 기사 · 속보' 로 점수
  · ents   : 많이 나온 종목 · 코인 — 최근 24시간 기사 수, 그 전 3일 하루 평균 대비 배수
  · kws    : 급상승 키워드 — 최근 6시간 vs 그 전 48시간 (대표 기사 · 함께 나온 말 · 종목 · 3시간 흐름 막대)
  · brk    : 속보 · 단독 (최근 6시간)   · feat: 특징주 (최근 24시간)   · trends: 구글 검색 급상승 (경제 관련 표시)
  · buzz   : 댓글 폭발 — 주식 · 코인 커뮤니티 개념글 중 댓글이 빨리 늘어난 글 (rank_buzz.py, 기록 news/buzz/seen.json)
사용: python tools/market/rank_news.py NEWS_DIR universe.csv OUT.json
"""
import csv
import datetime as dt
import email.utils
import html
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import news_board as nb  # noqa: E402  시황판 뉴스와 같은 단어 뽑기 (news_stopwords.txt)

NEWS = Path(sys.argv[1] if len(sys.argv) > 1 else "news")
UNIV = Path(sys.argv[2] if len(sys.argv) > 2 else "universe.csv")
OUT = Path(sys.argv[3] if len(sys.argv) > 3 else "rank.json")
STORE = NEWS / "rank"
KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST).replace(tzinfo=None)
KEEP_DAYS, LOAD_DAYS = 10, 5
JOIN = float(__import__("os").environ.get("RANK_JOIN", "0.38"))     # 기사가 이슈 묶음에 들어가는 최소 닮음 정도
UA = {"User-Agent": "Mozilla/5.0 (kr-sector-charts rank-news)"}
DC = "{http://purl.org/dc/elements/1.1/}"

# (키, 매체, 주소, 분류가 안 걸릴 때 기본 분류)
FEEDS = [
    ("yna_eco", "연합뉴스", "https://www.yna.co.kr/rss/economy.xml", None),
    ("yna_mkt", "연합뉴스", "https://www.yna.co.kr/rss/market.xml", None),
    ("yna_int", "연합뉴스", "https://www.yna.co.kr/rss/international.xml", None),
    ("hk_fin", "한국경제", "https://www.hankyung.com/feed/finance", None),
    ("hk_int", "한국경제", "https://www.hankyung.com/feed/international", None),
    ("hk_eco", "한국경제", "https://www.hankyung.com/feed/economy", None),
    ("mk_stk", "매일경제", "https://www.mk.co.kr/rss/50200011/", None),
    ("mk_int", "매일경제", "https://www.mk.co.kr/rss/30300018/", None),
    ("mk_eco", "매일경제", "https://www.mk.co.kr/rss/30100041/", None),
    ("donga", "동아일보", "https://rss.donga.com/economy.xml", None),
    ("khan", "경향신문", "https://www.khan.co.kr/rss/rssdata/economy_news.xml", None),
    ("cbiz", "조선비즈", "https://biz.chosun.com/arc/outboundfeeds/rss/category/stock/?outputType=xml", None),
    ("fn", "파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_stock.xml", None),
    ("nsis_e", "뉴시스", "https://www.newsis.com/RSS/economy.xml", None),
    ("nsis_b", "뉴시스", "https://www.newsis.com/RSS/bank.xml", None),
    ("sed", "서울경제", "https://www.sedaily.com/rss/finance", None),
    ("edaily", "이데일리", "http://rss.edaily.co.kr/stock_news.xml", None),
    ("herald", "헤럴드경제", "https://biz.heraldcorp.com/rss/google/finance", None),
    ("etnews", "전자신문", "https://rss.etnews.com/Section901.xml", None),
    ("block", "블록미디어", "https://www.blockmedia.co.kr/feed", "코인"),
    ("token", "토큰포스트", "https://www.tokenpost.kr/rss", "코인"),
    ("dasset", "디지털애셋", "https://www.digitalasset.works/rss/allArticle.xml", "코인"),
    ("coinr", "코인리더스", "https://www.coinreaders.com/rss/rss_news.php", "코인"),
]
DEFCAT = {k: c for k, _, _, c in FEEDS}
CATS = ["국내주식", "미국주식", "코인", "경제 일반"]
GCAT = {"kr": "국내주식", "us": "미국주식", "coin": "코인"}
JUNK = re.compile(r"^\s*[\[【(]\s*(게시판|인사|부고|포토|사진|화보|날씨|운세|알림|오늘의|모닝|부음|표|그래픽|인포그래픽|영상|시세|[^\]】)]{0,8}예측)")   # 시세 · 예측 = 코인 매체 자동 기사
FLAG = re.compile(r"[\[【(]\s*(속보|단독|1보|2보|긴급)\s*[\]】)]")
FEAT = re.compile(r"특징주")
VERB = re.compile(r"[가-힣](해도|하고|하며|해서|하면|했던|하던|되면|되고|하자|하려|해야|했나|할까|이라도|키로|토록)$")   # 미달해도 · 하락하며 같은 동사 꼴
MOVE = set("급등 급락 상승 하락 반등 폭락 폭등 약세 강세 돌파 회복 경고 전망 우려 기대 확대 축소 증가 감소 최대 최고 최저 사상 "
           "주가 시장 투자 투자자 매수 매도 가격 거래 기업 정부 미국 한국 중국 글로벌 국내 해외 올해 내년 이번 오늘 반토막 트럼프 "
           "AI 인공지능 반도체 개미 큰손 외국인 기관 개인".split())   # 묶음 합칠 때 안 쓰는 흔한 말
PART1 = set("이가은는을를의와과도로에만서엔측")
PART2 = ("에서", "으로", "까지", "부터", "보다", "처럼", "에도", "에는", "와의", "과의", "마저", "조차", "이나", "이라", "이며", "이자", "에게", "만큼", "대비", "로서", "로의", "에선")


def f2(x, n=1):
    return round(x, n) if x is not None and math.isfinite(x) else None


def norm(h):
    return re.sub(r"[\W_]+", "", re.sub(r"^\s*[\[【(][^\]】)]{1,12}[\]】)]", "", h))[:40]


def parse_t(s):
    if not s:
        return None
    try:
        t = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            t = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=KST)
    return t.astimezone(KST).replace(tzinfo=None)


# ---------------------------------------------------------------- 사전
def cfg_lines(name):
    p = HERE / name
    return [l.split("#")[0].rstrip() for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def load_topics():
    out, cur = defaultdict(list), None
    for line in cfg_lines("rank_topics.txt"):
        m = re.match(r"^\[(.+?)\]\s*$", line.strip())
        if m:
            cur = m[1]
        elif cur and line.strip():
            out[cur] += [w.replace("_", " ") for w in line.split()]
    return out


def load_names():
    """→ [(이름, 엔티티 키)] 긴 이름 먼저, {엔티티 키: (그룹, 표시 이름, 종목코드)}"""
    sec, cur = defaultdict(list), None
    for line in cfg_lines("rank_names.txt"):
        m = re.match(r"^\[(.+?)\]\s*$", line.strip())
        if m:
            cur = m[1]
        elif cur and line.strip():
            sec[cur].append(line.strip())
    excl = set(" ".join(sec["국내 제외"]).split())
    ent, pairs = {}, []
    names_kr = {}
    if UNIV.exists():
        with UNIV.open(encoding="utf-8-sig") as fp:
            rows = [((r.get("name") or "").strip(), (r.get("ticker") or "").strip()) for r in csv.DictReader(fp)
                    if str(r.get("is_listed_now")).strip() == "True"]
        allnames = {n for n, _ in rows}
        for n, c in rows:
            base = re.sub(r"\d?우[B-C]?$", "", n)
            if (len(n) < 2 or n in excl or "스팩" in n or re.search(r"제\d+호", n) or (base != n and base in allnames)
                    or re.fullmatch(r"[A-Za-z0-9]{1,2}", n)):
                continue
            names_kr[n] = c
    alias_kr = {}
    for line in sec["국내 별칭"]:
        left, _, right = line.partition("=")
        allnm = [left.strip()] + [a.strip().replace("_", " ") for a in right.split(",") if a.strip()]
        code = next((names_kr[a] for a in allnm if a in names_kr), None)
        if code:
            alias_kr[code] = (allnm[0], allnm)
    for n, c in names_kr.items():
        key = "kr:" + c
        disp, als = alias_kr.get(c, (n, [n]))
        ent[key] = ("kr", disp, c)
        for a in set(als + [n]):
            pairs.append((a, key))
    for grp, label in (("us", "미국 종목"), ("coin", "코인")):
        for line in sec[label]:
            left, _, right = line.partition("=")
            disp = left.strip().replace("_", " ")
            key = f"{grp}:{disp}"
            ent[key] = (grp, disp, None)
            for a in {disp} | {a.strip().replace("_", " ") for a in right.split(",") if a.strip()}:
                pairs.append((a, key))
    pairs.sort(key=lambda x: -len(x[0]))
    return pairs, ent


TOPICS = load_topics()
WEAK = TOPICS.pop("국내주식 약한 단어", [])
NAMES, ENT = load_names()
ALIAS = {n: ENT[k][1] for n, k in NAMES if n != ENT[k][1]}       # 다른 이름 → 표시 이름 (BTC → 비트코인)
SYM = sorted(((n, ENT[k][1]) for n, k in NAMES if re.search(r"[&.\-]", n)), key=lambda x: -len(x[0]))   # KT&G · S-Oil: 단어로 쪼개기 전에 통째로
FIRST = defaultdict(list)                          # 첫 글자 → 이름들 (빨리 찾기)
for _n, _k in NAMES:
    FIRST[_n[0]].append((_n, _k))


def ok_after(h, j):
    """이름 바로 뒤가 끝 · 기호 · 조사(+끝/기호)인가"""
    if j >= len(h):
        return True
    ch = h[j]
    if not re.match(r"[가-힣A-Za-z0-9]", ch):
        return True
    for p in PART2:
        if h.startswith(p, j) and (j + len(p) >= len(h) or not re.match(r"[가-힣A-Za-z0-9]", h[j + len(p)])):
            return True
    if ch in PART1 and (j + 1 >= len(h) or not re.match(r"[가-힣A-Za-z0-9]", h[j + 1])):
        return True
    return False


def ents_of(h):
    """제목 → 엔티티 키 집합. 긴 이름부터 찾고 찾은 자리는 지워서 '에코프로비엠' 속 '에코프로'를 또 세지 않음."""
    found = set()
    cand = [x for c0 in set(h) for x in FIRST.get(c0, ())]
    cand.sort(key=lambda x: -len(x[0]))
    cur = h
    for n, k in cand:
        if n not in cur:
            continue
        i = cur.find(n)
        while i >= 0:
            j = i + len(n)
            ascii_ = re.match(r"[A-Za-z0-9]", n[0]) is not None
            pre_ok = i == 0 or not re.match(r"[A-Za-z0-9]" if ascii_ else r"[가-힣A-Za-z0-9]", cur[i - 1])
            if re.match(r"[A-Za-z0-9]", n[-1]):
                post_ok = j >= len(cur) or not re.match(r"[A-Za-z0-9]", cur[j])
            else:                                                    # 한글로 끝나는 이름: 뒤가 끝 · 기호 · 조사일 때만
                post_ok = ok_after(cur, j)
            if len(n) >= 4 and not ascii_:
                pre_ok = True
            if pre_ok and post_ok:
                found.add(k)
                cur = cur[:i] + " " * len(n) + cur[j:]
            i = cur.find(n, i + 1)
    return found


def cats_of(h, feed, ents):
    c = {cat for cat, words in TOPICS.items() if any(w in h for w in words)}
    c |= {GCAT[ENT[e][0]] for e in ents}
    if not (c & {"미국주식", "코인"}) and any(w in h for w in WEAK):
        c.add("국내주식")
    if not c and DEFCAT.get(feed):
        c.add(DEFCAT[feed])
    return c


# ---------------------------------------------------------------- RSS 받아 쌓기
def fetch(log):
    got, by_day, ok = 0, defaultdict(list), 0
    S = requests.Session()
    S.headers.update(UA)
    for key, media, url, _ in FEEDS:
        try:
            r = S.get(url, timeout=20)
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception as e:  # noqa: BLE001
            log.append(f"{media}({key}) 받기 실패 {type(e).__name__}")
            continue
        n = 0
        for it in root.iter("item"):
            title = html.unescape(re.sub(r"\s+", " ", it.findtext("title") or "")).strip()
            link = (it.findtext("link") or "").strip()
            t = parse_t(it.findtext("pubDate") or it.findtext(DC + "date"))
            if not title or not link or not t or t > NOW + dt.timedelta(minutes=20) or t < NOW - dt.timedelta(days=LOAD_DAYS):
                continue
            by_day[t.date()].append({"t": f"{t:%H:%M}", "m": media, "h": title[:160], "u": link, "f": key})
            n += 1
        ok += n > 0
        if n == 0:
            log.append(f"{media}({key}) 0건")
    for day, items in by_day.items():
        p = STORE / f"{day:%Y-%m-%d}.jsonl"
        old = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []
        have = {x["u"] for x in old}
        new, seen = [], set()
        for x in items:
            if x["u"] in have or x["u"] in seen:
                continue
            seen.add(x["u"])
            new.append(x)
        if new:
            p.parent.mkdir(parents=True, exist_ok=True)
            allx = sorted(old + new, key=lambda x: x["t"])
            p.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in allx), encoding="utf-8", newline="\n")
            got += len(new)
    for p in STORE.glob("*.jsonl") if STORE.exists() else []:
        try:
            if (NOW.date() - dt.date.fromisoformat(p.stem)).days > KEEP_DAYS:
                p.unlink()
        except ValueError:
            pass
    print(f"RSS 새 기사 {got} · 받은 피드 {ok}/{len(FEEDS)}")
    return ok


def load():
    recs, seen = [], set()
    for p in sorted(STORE.glob("*.jsonl")) if STORE.exists() else []:
        try:
            day = dt.date.fromisoformat(p.stem)
        except ValueError:
            continue
        if (NOW.date() - day).days > LOAD_DAYS:
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                x = json.loads(line)
                hh, mm = map(int, x["t"].split(":"))
            except (ValueError, KeyError):
                continue
            t = dt.datetime(day.year, day.month, day.day, hh, mm)
            if t > NOW + dt.timedelta(minutes=20):
                continue
            k = x["m"] + norm(x["h"])
            if k in seen or x["u"] in seen or JUNK.match(x["h"]):
                continue
            seen.add(k)
            seen.add(x["u"])
            recs.append({**x, "dt": t, "age": (NOW - t).total_seconds() / 3600})
    recs.sort(key=lambda d: d["dt"])
    return recs


# ---------------------------------------------------------------- 구글 트렌드
def google_trends(log):
    ns = {"ht": "https://trends.google.com/trending/rss"}
    try:
        root = ET.fromstring(requests.get("https://trends.google.com/trending/rss?geo=KR", headers=UA, timeout=20).content)
    except Exception as e:  # noqa: BLE001
        log.append(f"구글 트렌드 실패 {type(e).__name__}")
        return []
    out = []
    for it in root.iter("item"):
        news = [(html.unescape(n.findtext("ht:news_item_title", namespaces=ns) or ""), n.findtext("ht:news_item_url", namespaces=ns) or "",
                 n.findtext("ht:news_item_source", namespaces=ns) or "") for n in it.findall("ht:news_item", ns)]
        q = it.findtext("title") or ""
        txt = q + " " + " ".join(n[0] for n in news)
        es = ents_of(q)                                              # 종목 · 코인 이름은 검색어 자체에서만 (기사 속 '한화생명' e스포츠 팀 같은 것 제외)
        cs = cats_of(txt, "", es)
        out.append({"q": q, "tr": it.findtext("ht:approx_traffic", namespaces=ns) or "", "econ": bool(cs),
                    "cats": [c for c in CATS if c in cs], "news": [{"h": a, "u": b, "m": c} for a, b, c in news[:2]]})
    return out


# ---------------------------------------------------------------- 분석
def title_toks(h):
    """제목 → 키워드 후보 단어. 기호가 든 종목 이름(KT&G)은 'KT'로 쪼개지지 않게 먼저 떼어 냄."""
    extra = set()
    for n, disp in SYM:
        if n in h:
            h = h.replace(n, " ")
            extra.add(disp)
    return extra | {ALIAS.get(t, t) for t in nb.toks(h) if not VERB.search(t)}


def item(d):
    return {"h": d["h"], "u": d["u"], "m": d["m"], "t": d["dt"].strftime("%H:%M"), "d": d["dt"].strftime("%m/%d")}


def main():
    log = []
    fetch(log)
    docs = load()
    nb.RAW.clear()
    for d in docs:
        nb.RAW.update(re.findall(nb.WORD, re.sub(r"^\[[^\]]+\]", "", d["h"])))
    for d in docs:
        d["es"] = ents_of(d["h"])
        d["cs"] = cats_of(d["h"], d.get("f", ""), d["es"])
        d["tk"] = title_toks(d["h"])
    econ = [d for d in docs if d["cs"]]
    d24 = [d for d in econ if d["age"] < 24]
    print(f"기사 {len(docs)}건 · 분류된 기사 {len(econ)} · 최근 24시간 {len(d24)}")

    # --- 1. 지금 큰 이슈: 최근 24시간 기사를 제목 단어로 묶기 (단어 무게 = 드물수록 큼)
    df = Counter()
    for d in d24:
        df.update(d["tk"])
    N = max(1, len(d24))
    idf = {t: math.log((N + 1) / (c + 0.5)) for t, c in df.items()}
    W = lambda ts: sum(idf.get(t, 0) for t in ts)  # noqa: E731
    clusters, inv = [], defaultdict(set)
    for d in d24:
        tk = {t for t in d["tk"] if df[t] >= 2}                     # 한 번만 나온 단어는 묶는 데 안 씀
        d["tk2"] = tk
        best, bs = None, 0.0
        cand = set().union(*(inv[t] for t in tk)) if tk else set()
        for ci in cand:
            C = clusters[ci]
            if (d["dt"] - C["last"]).total_seconds() > 12 * 3600:
                continue
            core = C["core"]
            sh = tk & core
            if len(sh) < 2:
                continue
            s = W(sh) / max(1e-9, min(W(tk), W(core)))
            if s > bs:
                best, bs = ci, s
        if best is not None and bs >= JOIN:
            C = clusters[best]
            C["docs"].append(d)
            C["cnt"].update(tk)
            C["last"] = max(C["last"], d["dt"])
            need = max(1, math.ceil(0.34 * len(C["docs"])))
            C["core"] = {t for t, c in C["cnt"].items() if c >= need}
            for t in tk:
                inv[t].add(best)
        else:
            clusters.append({"docs": [d], "cnt": Counter(tk), "core": set(tk), "last": d["dt"]})
            for t in tk:
                inv[t].add(len(clusters) - 1)
    # 2차: 같은 핵심어(예: 증안펀드 · 월드리버티)를 가장 무게 있는 단어로 가진 묶음끼리 합침 — 제목 단어가 하나만 겹치는 같은 이야기
    cap = max(8, 0.04 * N)
    generic = {w for ws in TOPICS.values() for w in ws} | set(WEAK) | MOVE
    def key1(C):  # noqa: E306
        sc = [(C["cnt"][t] * idf.get(t, 0) * math.log(df[t]), t) for t in C["cnt"] if 3 <= df[t] <= cap and t not in generic and len(t) >= 2]
        return max(sc)[1] if sc else None
    merged = defaultdict(list)                       # 가장 무게 있는 단어가 같은 묶음끼리만 (단어끼리 사슬처럼 이어지지 않게)
    for i, C in enumerate(clusters):
        k = key1(C)
        merged[("k", k) if k else ("i", i)].extend(C["docs"])
    clusters = []
    for ds in merged.values():
        cnt = Counter(t for d in ds for t in d["tk2"])
        need = max(1, math.ceil(0.34 * len(ds)))
        clusters.append({"docs": ds, "cnt": cnt, "core": {t for t, c in cnt.items() if c >= need}})
    issues = []
    for C in clusters:
        ds = C["docs"]
        media = {d["m"] for d in ds}
        if len(media) < 2:
            continue
        r3 = len({d["m"] for d in ds if d["age"] < 3})                # 최근 3시간에 다룬 매체 수 (한 매체가 연달아 쓴 기사는 한 번)
        age_last = min(d["age"] for d in ds)
        flag = any(FLAG.search(d["h"]) for d in ds)
        base = 1.7 * math.log1p(len(media)) + 0.3 * math.log1p(len(ds) - len(media)) + 0.6 * math.log1p(r3)
        score = base * 0.5 ** (max(0.0, age_last - 1) / 8) * (1.1 if flag else 1)
        cc = Counter(c for d in ds for c in d["cs"])
        cats = [c for c in CATS if cc[c] >= max(1, 0.3 * len(ds))] or [cc.most_common(1)[0][0]]
        ec = Counter(e for d in ds for e in d["es"])
        rep = max(ds, key=lambda d: (W(d["tk2"] & C["core"]) / max(1e-9, W(d["tk2"]) ** 0.5), -d["age"]))
        by_m = {}
        for d in sorted(ds, key=lambda d: d["dt"]):
            by_m.setdefault(d["m"], d)
        more = [item(d) for d in sorted(by_m.values(), key=lambda d: -d["age"]) if d is not rep][:10]
        issues.append({**item(rep), "nm": len(media), "nd": len(ds), "r3": r3, "flag": flag,
                       "first": min(ds, key=lambda d: d["dt"])["dt"].strftime("%m/%d %H:%M"),
                       "last": max(ds, key=lambda d: d["dt"])["dt"].strftime("%H:%M"),
                       "cats": cats, "ents": [ENT[e][1] for e, c in ec.most_common(4) if c >= max(1, 0.3 * len(ds))],
                       "sc": round(score, 3), "more": more})
    issues.sort(key=lambda x: -x["sc"])
    keep = set()
    for c in [None] + CATS:
        L = [i for i, x in enumerate(issues) if c is None or c in x["cats"]][:20]
        keep.update(L)
    issues = [x for i, x in enumerate(issues) if i in keep]

    # --- 2. 많이 나온 종목 · 코인: 최근 24시간 기사 수 vs 그 전 3일 하루 평균
    e24, eb, em = defaultdict(list), Counter(), defaultdict(set)
    seen_t = set()
    for d in econ:
        k = norm(d["h"])[:24]                                        # 같은 제목을 여러 매체가 그대로 받아 쓴 것은 한 번
        if d["age"] < 24:
            if (k, frozenset(d["es"])) in seen_t:
                continue
            seen_t.add((k, frozenset(d["es"])))
            for e in d["es"]:
                e24[e].append(d)
                em[e].add(d["m"])
        elif d["age"] < 96:
            for e in d["es"]:
                eb[e] += 1
    span_b = min(72.0, max(12.0, max((d["age"] for d in econ), default=24) - 24))
    ents = {"kr": [], "us": [], "coin": []}
    for e, ds in e24.items():
        g, disp, code = ENT[e]
        n = len(ds)
        b = eb[e] * 24 / span_b
        rise = (n + 1) / (b + 1)
        reps = sorted(ds, key=lambda d: d["age"])[:4]
        ents[g].append({"n": disp, "c": code, "k": n, "md": len(em[e]), "b": f2(b), "x": f2(rise),
                        "new": eb[e] == 0 and n >= 3, "reps": [item(d) for d in reps]})
    for g in ents:
        ents[g] = sorted(ents[g], key=lambda x: (-x["k"], -x["x"]))[:30]

    # --- 3. 급상승 키워드: 최근 6시간 vs 그 전 48시간
    WN, BN, BIN = 6, 48, 3
    NB = (WN + BN) // BIN                                            # 흐름 막대: 3시간씩 18칸 (마지막 2칸 = 최근 6시간)
    recent = [d for d in econ if d["age"] < WN]
    basel = [d for d in econ if WN <= d["age"] < WN + BN]
    span = min(BN, max(6.0, max((d["age"] for d in econ), default=WN) - WN))
    cr, cb = Counter(), Counter()
    for d in recent:
        cr.update(d["tk"])
    for d in basel:
        cb.update(d["tk"])
    entn = {ENT[e][1] for e in ENT}
    plain = generic | entn                                           # '함께 나온 말'에서 뺄 흔한 말 · 종목 이름(종목은 따로 보여 줌)
    kws = []
    for w, n in cr.items():
        mine = [d for d in recent if w in d["tk"]]
        md = {d["m"] for d in mine}
        if n < 4 or len(md) < 2:
            continue
        rise = (n / WN) / ((cb[w] + 1) / span)
        if rise < 1.5:
            continue
        cc = Counter(c for d in mine for c in d["cs"])
        co = Counter(t for d in mine for t in d["tk"] if t != w and t not in plain and len(t) >= 2)
        co = [t for t, c in co.most_common(8) if c >= max(2, 0.25 * n)]
        if not co and w not in entn and n < 8:                       # 함께 나온 말이 없으면 서로 다른 이야기에 흩어진 흔한 말(토큰 · 주소 · 선물)
            continue
        ec = Counter(e for d in mine for e in d["es"])
        # 대표 기사: 함께 나온 말을 가장 많이 담은 제목(같으면 최신) → 그다음 다른 매체 최신 순, 같은 제목 받아쓰기는 한 번
        head = max(mine, key=lambda d: (sum(1 for t in co[:5] if t in d["tk"]), -d["age"]))
        reps, sm, sk = [head], {head["m"]}, {norm(head["h"])[:18]}
        for d in sorted(mine, key=lambda d: d["age"]):
            k = norm(d["h"])[:18]
            if d is head or k in sk or (d["m"] in sm and len(reps) < len(md)):
                continue
            reps.append(d)
            sm.add(d["m"])
            sk.add(k)
            if len(reps) >= 7:
                break
        spark = [0] * NB
        for d in econ:
            if d["age"] < WN + BN and w in d["tk"]:
                spark[NB - 1 - int(max(0.0, d["age"]) // BIN)] += 1         # 발행 시각이 몇 분 앞선 기사(나이 < 0)는 마지막 칸
        kws.append({"w": w, "n": n, "b": cb[w], "x": f2(rise), "md": len(md), "cat": cc.most_common(1)[0][0] if cc else None,
                    "cats": [c for c in CATS if cc[c] >= max(1, 0.3 * n)],
                    "sc": round(n * min(rise, 8) ** 0.5, 2), "new": cb[w] == 0,
                    "first": min(d["dt"] for d in mine).strftime("%H:%M"), "co": co[:5],
                    "ents": [ENT[e][1] for e, c in ec.most_common(4) if c >= max(1, 0.25 * n)][:3],
                    "spark": spark, "reps": [item(d) for d in reps], "_u": {d["u"] for d in mine}})
    kws.sort(key=lambda x: -x["sc"])
    picked = []
    for k in kws:
        mine = k["_u"]
        # 같은 기사들에서 함께 나온 단어(예: 상장공시시스템 · 악성코드)는 위 줄에 합침 — 단 '비트코인'처럼 훨씬 큰 말엔 안 합침
        twin = next((p for p in picked if (len(mine & p["_u"]) >= max(2, 0.6 * len(mine)) and p["n"] <= 3.5 * k["n"] and k["w"] not in entn)
                     or ((k["w"].startswith(p["w"]) or p["w"].startswith(k["w"])) and mine & p["_u"])), None)
        if twin:
            twin.setdefault("also", []).append(k["w"])
            continue
        picked.append(k)
        if len(picked) >= 40:
            break
    for k in picked:
        del k["_u"]
        k["co"] = [t for t in k["co"] if t not in k.get("also", []) and t != k["w"]][:4]

    # --- 4. 속보 · 단독 (최근 6시간) · 특징주 (최근 24시간)
    brk, feat, s1, s2 = [], [], set(), set()
    for d in sorted(econ, key=lambda d: d["age"]):
        if d["age"] < 6 and FLAG.search(d["h"]) and len(brk) < 40:
            k = norm(d["h"])[:18]
            if k not in s1:
                s1.add(k)
                brk.append({**item(d), "cats": [c for c in CATS if c in d["cs"]],
                            "flag": FLAG.search(d["h"])[1]})
        if d["age"] < 24 and FEAT.search(d["h"]) and len(feat) < 50:
            k = norm(d["h"])[:18]
            if k not in s2:
                s2.add(k)
                feat.append({**item(d), "ents": [ENT[e][1] for e in d["es"] if ENT[e][0] == "kr"][:3]})

    trends = google_trends(log)

    # --- 5. 댓글 폭발: 주식 · 코인 커뮤니티 (rank_buzz.py) — 실패해도 나머지는 그대로
    buzz, bsrc = [], {}
    try:
        import rank_buzz
        raw, bsrc = rank_buzz.collect(NEWS / "buzz", NOW, log)
        for x in raw:
            es = ents_of(x["h"])
            cs = cats_of(x["h"], "", es)
            if x["k"] == "arca" and not (cs or x["head"] in rank_buzz.OK_HEAD or rank_buzz.REL.search(x["h"])):
                continue                                             # 아카라이브 잡담 중 돈 · 시장 이야기가 아닌 글
            dcat = x.pop("dc", None)                                 # 출처 기본 분류 (디시 한국주식 → 국내주식 …)
            if dcat:
                cs.add(dcat)
            x["cats"] = [c for c in CATS if c in cs]
            x["ents"] = [ENT[e][1] for e in es][:3]
            buzz.append(x)
    except Exception as e:  # noqa: BLE001
        log.append(f"댓글 폭발 실패 {type(e).__name__}: {e}"[:120])
    hist_h = max((d["age"] for d in docs), default=0)
    m24 = Counter(d["m"] for d in d24)
    out = {"built": f"{NOW:%Y-%m-%d %H:%M}", "issues": issues, "ents": ents, "kws": picked, "brk": brk, "feat": feat, "trends": trends,
           "buzz": buzz[:60], "bsrc": bsrc,
           "stats": {"n24": len(d24), "all24": sum(1 for d in docs if d["age"] < 24), "media": len(m24), "mtop": m24.most_common(30),
                     "feeds": len(FEEDS), "hist_h": round(hist_h), "cat24": {c: sum(1 for d in d24 if c in d["cs"]) for c in CATS}},
           "log": log}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    print(f"rank.json {OUT.stat().st_size:,} bytes · 이슈 {len(issues)} · 키워드 {len(picked)} · 종목 {[len(v) for v in ents.values()]} · "
          f"속보 {len(brk)} · 특징주 {len(feat)}" + (f" · 경고: {' / '.join(log)}" if log else ""))
    for x in issues[:12]:
        print(f"  [{x['sc']:.2f}] 매체{x['nm']} 기사{x['nd']} {'/'.join(x['cats'])} | {x['h'][:60]}")


if __name__ == "__main__":
    main()
