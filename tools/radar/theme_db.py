"""텔레그램 글 → 종목별 테마 분류표 + 그날 뉴스 제목 (사이트 '테마' 페이지 재료) — 종베 레이더가 매일 돌려 릴리스 theme-data 에 올림

출처
  A. 머니서퍼 '테마·대장주' 글 — 테마 이름과 대장 종목이 표로 나옴 (가중치 1.0, 가장 확실)
  B. [특징주] 제목 — 특징주 레이더 채널 + 다른 채널 글 속 [특징주] 줄 (0.8)
  C. 그 밖의 뉴스 제목 — 머니서퍼 뉴스·[관련 종목], 구독 채널 뉴스 제목 (0.3)
  * 해외 특징주([미국 특징주] 등)·공시 요약 글은 뺌
제목 속 테마 찾기
  1) 'OO주 강세', 'OO株 급등', 'OO 관련주', 'OO 테마' 처럼 제목이 직접 묶은 말 → 그 줄의 종목 모두에게 붙임
  2) 테마 낱말 사전(themes.py WORDS + A 테마 이름) → 제목 맨 앞 주어 종목은 그대로, 나머지 종목은 ×0.4
등급  강(표에 2일↑, 또는 누적 점수 ≥ 2 이면서 주어로 2일↑) · 중(누적 ≥ 0.8, 주어로 1일↑) · 약(그 밖)

만드는 것 (radar-out/theme_db/, 로컬)
  themes.sqlite · CSV 3개      전체 분류표 (근거 문장 포함, 내 PC 전용)
  tme_full/<채널>.jsonl        공개 두 채널 글 보관 (레이더 tme/ 는 60일만 남기므로 여기에 계속 덧붙임)
  theme_map.json               공개용 — 테마별 구성 종목 (강·중, 종목마다 점수 상위 5개 테마까지, 사람 이름 테마 등 제외)
  theme_news.json              공개용 — 최근 3주 기사 제목·링크·시각과 그 제목이 말하는 종목·테마 (링크 있는 기사 제목만)
  theme_px.json                공개용 — 최근 12거래일 테마 종목 [정규장 등락률, 거래대금] (레이더 snap/날짜/krx_close.json · theme_px.json)
  ../snap/<오늘>/theme_px.json --live 때 키움에서 받은 오늘 전 종목 시세 (장중이면 그 시각, 15:37 뒤면 장 마감 확정)
python tools/radar/theme_db.py [--live] [--upload]   # 만들기 (+ 오늘 시세 받기) (+ 릴리스 theme-data 에 올리기)
"""
import csv
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path(os.environ.get("RADAR_DIR", ROOT / "radar-out"))
sys.path.insert(0, str(HERE))
import themes as TH   # noqa: E402

DATA = OUT / "theme_db"
RELEASE, REPO = "theme-data", "joselee63/joselee63.github.io"
HALF = 20.0
W_A, W_B, W_C, W_SIDE = 1.0, 0.8, 0.3, 0.4
MAXRANK = 5                    # 공개: 종목마다 점수 상위 5개 테마까지 (대형주가 수십 테마에 들어가지 않게)
NEWS_DAYS = 21                 # 공개 뉴스 제목: 최근 3주
PUBLIC_SKIP = {"신규상장"}      # 테마가 아닌 묶음
POLITICS_OK = {"대북/남북경협", "개성공단", "반일/애국", "저출산"}   # 정책·정치 묶음 중 공개해도 되는 것 (사람 이름 테마는 사이트에 안 씀)

TZ = re.compile(r"^\s*(?:✅\s*)?\[(?:ET|오늘의 |투데이's |단독 )?\s*특징주\s*\]")
FOREIGN = re.compile(r"\[(?:미국|중국|일본|홍콩|유럽|글로벌|인도|대만|베트남|뉴욕)[^\]]{0,6}\]")
OPEN = re.compile(r"([가-힣A-Za-z0-9·/]{1,14}?)(관련주|테마주|株|주)(?=\s*(?:가|도|는|들|만|들이)?\s*(?:강세|급등|상승|들썩|주목|급락|약세|하락|동반|↑|일제히|랠리|날개|훨훨|껑충|불기둥|상한가|폭등|반등|줄줄이|뜀박질|오름세|투심|반짝|후끈|질주|급반등|화들짝|휘청|털썩|된서리|ㆍ|,|…|\.\.\.|$))")
TEMA = re.compile(r"((?:[가-힣A-Za-z0-9·/]{1,10} )?[가-힣A-Za-z0-9·/]{1,12})\s?테마")
BUY = re.compile(r"([가-힣A-Za-z0-9·/]{2,12})\s?(?:관련주\s?)?매수세")
STOP = set("""대장 테마 수 관련 기술 대형 특징 그룹 A 사고 공개 기대감 기대 권고 저시총 발 주도 자사 뉴멕시코 중소형 우 상위 목표 밸류체인 수혜
 탐지 타결 확대 미달 장비 인프라 냉각 소형 개별 저가 동전 성장 가치 코스닥 코스피 국내 해외 업종 종목 일부 신규 공모 이들 해당 급등 강세 주요 상장
 최대주 소액주 우선 부품 국내외 대표 관련 테마 동반 일제히 주력 핵심 주력 수출 내수 경기민감 경기방어 우량 부실 소외 실적 배당 고배당 저평가 고평가 이 그 각 모든 다른 두 세""".split())
MAP = {   # 제목 말 → 테마 이름 (A·WORDS 이름에 맞춤)
    "이차전지": "2차전지", "2차전지": "2차전지", "배터리": "2차전지", "보안": "정보 보안", "사이버보안": "정보 보안", "보안주": "정보 보안",
    "엔터": "엔터테인먼트", "엔터테인먼트": "엔터테인먼트", "K콘텐츠": "미디어/콘텐츠", "콘텐츠": "미디어/콘텐츠", "미디어": "미디어/콘텐츠",
    "석유": "정유", "재건": "전쟁 재건", "남북경협": "대북/남북경협", "경협": "대북/남북경협", "대북": "대북/남북경협",
    "양자": "양자컴퓨팅", "양자컴퓨터": "양자컴퓨팅", "양자컴퓨팅": "양자컴퓨팅", "진단": "진단키트", "진단키트": "진단키트",
    "강관업체": "강관", "강관": "강관", "면세점": "카지노/여행", "여행": "카지노/여행", "카지노": "카지노/여행",
    "기판": "PCB/FPCB(회로기판)", "데이터센터": "AI 데이터센터", "전력": "전력기기", "전력기기": "전력기기", "연료전지": "SOFC(고체산화물연료전지)",
    "은행": "은행/금융지주", "금융": "은행/금융지주", "금융지주": "은행/금융지주", "증권": "증권", "지주사": "지주사",
    "통신장비": "통신장비", "통신": "통신", "반도체장비": "반도체 장비", "소부장": "소부장", "AI": "AI(인공지능)",
    "제약": "제약/바이오", "바이오": "제약/바이오", "신규상장": "신규상장", "새내기": "신규상장", "의료AI": "의료AI", "HBM": "HBM",
}
GROUPS = [   # 테마 묶음(사이트의 '섹터') — 위에서부터 처음 맞는 것
    ("반도체", lambda t: "반도체" in t or t in {"3D 낸드", "DDR5", "D램", "HBM", "CXL", "퓨리오사AI", "MLCC(적층세라믹콘덴서)"}),
    ("2차전지", lambda t: t.startswith("2차전지") or t in {"전기차 배터리", "리튬"}),
    ("수소", lambda t: t.startswith("수소") or t.startswith("SOFC")),
    ("전력 인프라", lambda t: t in {"전력기기", "전력설비", "전선", "ESS(전력저장장치)", "액침냉각", "가스터빈", "에너지"}),
    ("원전", lambda t: t in {"원전", "핵융합/중입자"}),
    ("신재생", lambda t: t in {"태양광", "풍력"}),
    ("AI", lambda t: t.startswith("AI") or t in {"온디바이스 AI"}),
    ("디스플레이", lambda t: t.startswith(("LCD", "LED", "OLED"))),
    ("IT 기기·부품", lambda t: t in {"스마트폰", "갤럭시", "아이폰", "폴더블폰", "태블릿", "카메라", "무선충전", "PCB/FPCB(회로기판)", "스마트 글래스"} or t.startswith("XR")),
    ("통신", lambda t: t in {"광통신", "통신장비", "통신"}),
    ("SW·클라우드", lambda t: t in {"SI(시스템통합)", "클라우드 컴퓨팅", "디지털 플랫폼"}),
    ("보안", lambda t: t in {"정보 보안", "랜섬웨어", "물리 보안", "생체인식"}),
    ("제약/바이오", lambda t: t in {"제약/바이오", "항암제", "면역항암제", "ADC", "유전자치료", "비만치료제", "치매", "진단키트", "의료기기", "의료AI",
                                  "탈모", "피부미용", "건강기능식품", "마리화나(대마)", "HLB 그룹", "마스크"}),
    ("자동차", lambda t: t in {"자동차", "자동차 부품", "자율주행", "전기차", "전기차 부품"}),
    ("로봇", lambda t: t in {"로봇", "스마트팩토리(스마트공장)"}),
    ("방산·우주", lambda t: t in {"방산", "우주항공", "드론"}),
    ("조선·해운", lambda t: t in {"조선", "조선기자재", "해운"}),
    ("운송·항공", lambda t: t in {"항공", "저가항공(LCC)", "물류"}),
    ("금융·코인", lambda t: t in {"은행/금융지주", "증권", "보험", "창투사", "핀테크", "전자결제", "가상자산", "스테이블코인", "디지털화폐", "STO(증권형 토큰 발행)"}),
    ("지배구조·밸류업", lambda t: t in {"지주사", "밸류업"}),
    ("미디어·콘텐츠", lambda t: t in {"엔터테인먼트", "게임", "미디어/콘텐츠", "OTT(온라인동영상서비스)", "음원서비스", "광고", "웹툰"}),
    ("소비·여행", lambda t: t in {"화장품", "음식료", "신발", "중국소비", "카지노/여행", "여행", "백화점"}),
    ("건설·재건", lambda t: t in {"건설", "재건축", "리모델링/인테리어", "부동산 자산", "전쟁 재건", "조림사업"}),
    ("정책·정치", lambda t: t in {"오세훈", "대북/남북경협", "개성공단", "반일/애국", "저출산"}),
    ("소재·원자재", lambda t: t in {"철강", "강관", "희토류", "정유", "석유화학", "제지", "친환경 플라스틱/PLA", "식량/곡물", "초전도체", "비료", "사료"}),
]
POS = re.compile(r"강세|급등|상승|상한가|들썩|훨훨|랠리|신고가|껑충|↑|반등|불기둥|날개|질주|폭등|뜀박질|오름세|후끈|돌파|최고가|주목|수혜|기대감")
NEG = re.compile(r"약세|급락|하락|↓|털썩|휘청|된서리|하한가|폭락|추락|곤두박질|신저가|우려|급감|부진|악재|발목")


def group_of(t):
    for g, f in GROUPS:
        if f(t):
            return g
    return re.sub(r"\(.*?\)", "", t).strip()


def public_ok(th):
    return th not in PUBLIC_SKIP and (group_of(th) != "정책·정치" or th in POLITICS_OK)


JOSA2 = set(TH.JOSA) | set("으보까부처마께랑측등과와")
HDR_DIS = re.compile(r"^\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}\n기업명:|^[^\n]{2,30}\(\d{6}\)\n")   # 공시 요약 글
URL1 = re.compile(r"^(https?://\S+)$")


def kst_now():
    return dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)


def load_jsonl(p):
    out = []
    if Path(p).exists():
        for ln in Path(p).read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except Exception:  # noqa: BLE001
                pass
    return out


def archive():
    """레이더 tme/(60일 보관)의 새 글을 tme_full/ 에 덧붙임 → 공개 두 채널은 받은 날부터 계속 쌓임"""
    d = DATA / "tme_full"
    d.mkdir(parents=True, exist_ok=True)
    added = 0
    for ch in TH.CHANNELS:
        f = d / f"{ch}.jsonl"
        have = {x["id"]: x for x in load_jsonl(f)}
        new = [x for x in load_jsonl(OUT / "tme" / f"{ch}.jsonl") if x["id"] not in have]
        if new:
            have.update({x["id"]: x for x in new})
            tmp = f.with_suffix(".tmp")
            tmp.write_text("\n".join(json.dumps(have[i], ensure_ascii=False) for i in sorted(have)) + "\n", encoding="utf-8")
            tmp.replace(f)
            added += len(new)
    return added


def messages():
    """(채널, id, 시각, 글) — 공개 두 채널은 보관본(tme_full) + 레이더 최근본, 구독 채널은 레이더 수집본(머니서퍼는 중복이라 뺌)"""
    for ch in TH.CHANNELS:
        rows = {x["id"]: x for x in load_jsonl(OUT / "tme" / f"{ch}.jsonl")}
        rows.update({x["id"]: x for x in load_jsonl(DATA / "tme_full" / f"{ch}.jsonl")})
        for i in sorted(rows):
            yield ch, i, rows[i]["dt"], rows[i].get("text") or ""
    for f in sorted(glob.glob(str(OUT / "telegram" / "*.jsonl"))):
        for x in load_jsonl(f):
            chat = str(x.get("chat"))
            if "머니서퍼" in chat:
                continue
            yield chat, x.get("id"), x["dt"], x.get("text") or ""


def build(log=print, write_csv=True):
    added = archive()
    base = None
    try:
        base = json.loads((OUT / "radar_base.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    n2c = TH._names(OUT, base)
    if not n2c:
        raise RuntimeError("종목 이름(stock_names.json)이 없습니다")
    c2n = {}
    for n, c in n2c.items():
        if c not in c2n or (" " in c2n[c] and " " not in n):
            c2n.setdefault(c, n)
    mk = {}
    if base:
        for c, m in zip(base["stocks"]["c"], base["stocks"].get("m", [])):
            mk[c] = "코스닥" if m in ("Q", "KQ", "kosdaq") else ("코스피" if m in ("K", "KS", "kospi") else str(m))
    pat = re.compile("|".join(re.escape(n) for n in sorted(n2c, key=len, reverse=True)))
    names_plus = set(n2c)

    def find(text):
        res = []
        for m in pat.finditer(text):
            nm, a, b = m.group(0), m.start(), m.end()
            if a > 0 and re.match(r"[가-힣A-Za-z0-9]", text[a - 1]):
                continue
            if b < len(text) and re.match(r"[가-힣]", text[b]) and text[b] not in JOSA2:   # '아이윈플러스'를 '아이윈'으로 읽지 않게 (조사·'등'은 허용)
                continue
            if re.match(r"[A-Za-z0-9]", nm[-1]) and b < len(text) and re.match(r"[A-Za-z0-9]", text[b]):
                continue
            res.append((n2c[nm], a))
        seen, out = set(), []
        for c, a in res:
            if c not in seen:
                seen.add(c); out.append((c, a))
        return out

    # ---- 1차: 글 모으기 + A 표 읽기 + 제목 줄 고르기 (+ 공개용 '링크 있는 기사 제목' 후보)
    news_cut = f"{kst_now() - dt.timedelta(days=NEWS_DAYS):%Y-%m-%d}"
    msgs, ev, heads, cand = [], [], [], []
    a_names = Counter()
    for ch, mid, t, tx in messages():
        msgs.append((ch, mid, t, tx))
        if "테마·대장주" in tx or re.search(r"^\d+\.\s*.+?\|\s*[+-]?[\d.]+%\s*$", tx, re.M) and re.search(r"^-\s*.+?\|\s*[+-]?[\d.,]+%", tx, re.M):
            th = None
            for line in tx.splitlines():
                m = re.match(r"^\d+\.\s*(.+?)\s*\|\s*([+-]?[\d.]+)%", line)
                if m:
                    raw = m.group(1).strip(); th = TH.ALIAS.get(raw, raw); a_names[th] += 1; continue
                m = re.match(r"^-\s*(.+?)\s*\|\s*([+-]?[\d.,]+)%", line)
                if m and th:
                    c = n2c.get(m.group(1).strip()) or n2c.get(m.group(1).replace(" ", ""))
                    if c:
                        ev.append((ch, mid, t, c, th, th, "표", W_A, f"{line.strip()[:60]}", 1))
            continue
        if HDR_DIS.match(tx.strip()):
            continue
        if t >= news_cut:                                    # 공개용 제목 후보: 바로 다음 줄(빈 줄 건너뜀)이 링크인 줄만
            ls = [x.strip() for x in tx.splitlines()]
            for i, line in enumerate(ls):
                if not (8 <= len(line) <= 180) or line.startswith(("http", "www.", "[관련 종목]")) or FOREIGN.search(line):
                    continue
                nxt = [x for x in ls[i + 1:i + 3] if x]
                m = URL1.match(nxt[0]) if nxt else None
                if m:
                    cand.append((ch, t, line, m.group(1), tx))
        if ch == "moneythemestock":
            rel = re.search(r"\[관련 종목\](.+)", tx)
            if rel:
                nms = [re.sub(r"\(.*?\)", "", x).strip() for x in rel.group(1).split("|")]     # '한국카본 | 태광산업' (코드 없음, 해외는 괄호에 가격)
                cs = [n2c.get(x) or n2c.get(x.replace(" ", "")) for x in nms]
                cs = list(dict.fromkeys(c for c in cs if c))
                head = TH.URL.sub(" ", tx.split("[관련 종목]")[0]).strip().splitlines()
                if cs and head and len(cs) <= 3:
                    heads.append((ch, mid, t, head[0][:160], [(c, 0) for c in cs], W_C, "뉴스", True))
                continue
        for line in TH.URL.sub(" ", tx).splitlines():
            line = line.strip()
            if not (8 <= len(line) <= 180) or FOREIGN.search(line):
                continue
            tz = bool(TZ.match(line))
            if ch == "characteristicstock" and not tz:
                continue
            body = TZ.sub(" ", line)
            body = re.sub(r"^\s*(?:✅|📌|>>)\s*", "", body)
            cs = find(body)
            if cs and len(cs) <= 3:
                heads.append((ch, mid, t, body.strip(), cs, W_B if tz else W_C, "특징주" if tz else "뉴스", False))

    # ---- 테마 낱말 사전: WORDS + A 이름(괄호 앞)
    canon_of_base = {}
    for th in a_names:
        b = re.sub(r"\(.*?\)", "", th).strip()
        canon_of_base.setdefault(b, th)
    words = {th: list(ws) for th, ws in TH.WORDS.items()}
    for th in a_names:
        w = re.sub(r"\(.*?\)", "", th).strip()
        if len(w) >= 2 and w not in TH.GENERIC and not re.fullmatch(r"[A-Za-z0-9 ]{1,3}", w):
            words.setdefault(th, []).append(w)
    word2th = {}
    for th, ws in words.items():
        for w in ws:
            word2th.setdefault(w, th)
    rx = [(th, re.compile("|".join(re.escape(w) for w in sorted(set(ws), key=len, reverse=True)))) for th, ws in words.items()]

    def canon(term):
        if term in MAP:
            return MAP[term]
        if term in TH.WORDS:
            return term
        if term in word2th:
            return word2th[term]
        if term in canon_of_base:
            return canon_of_base[term]
        return term

    def open_terms(body):
        out = []
        for m in OPEN.finditer(body):
            stem, suf = m.group(1), m.group(2)
            if suf == "주":       # '한국항공우+주', '신한지+주' 처럼 종목 이름 일부면 건너뜀
                tail = body[m.start(1):m.end(2) + 4]
                if any(n.startswith(stem) and n in tail for n in names_plus if len(n) > len(stem)):
                    continue
            for t in stem.split("·"):
                t = t.strip("/ ")
                if len(t) >= 2 and t not in STOP and not t.isdigit() and not re.search(r"\d+[만억원%]", t):
                    out.append(t)
        return out

    known = set(words) | set(MAP.values())

    def named_terms(body):
        """'반도체 장비 테마', '면역항암제 매수세' → 아는 테마만"""
        out = []
        for rx_, two in ((TEMA, True), (BUY, False)):
            for m in rx_.finditer(body):
                g = m.group(1).strip()
                for cand_ in ([g, g.split()[-1]] if two and " " in g else [g]):
                    hit = [canon(x.strip("/ ")) for x in cand_.split("·") if x.strip("/ ") and x.strip("/ ") not in STOP]
                    hit = [h for h in hit if h in known]
                    if hit:
                        out += hit; break
        return list(dict.fromkeys(out))

    def masked(body):
        s = pat.sub(" ", body)                   # 종목 이름 속 낱말(대원전선 → 전선)로 테마가 붙지 않게
        return re.sub(r"게임\s?체인저|양자\s?택일", " ", s)   # 관용구는 테마 낱말이 아님

    open_cnt = Counter()
    staged = []
    for ch, mid, t, body, cs, w, tag, rel in heads:
        ot = open_terms(body)
        for x in ot:
            open_cnt[canon(x)] += 1
        staged.append((ch, mid, t, body, cs, w, tag, rel, ot))

    def direct_themes(body, ot=None):
        out = []
        for x in (open_terms(body) if ot is None else ot):
            c = canon(x)
            if c in known or open_cnt[c] >= 3:
                out.append(c)
        out += named_terms(body)
        return list(dict.fromkeys(out))

    for ch, mid, t, body, cs, w, tag, rel, ot in staged:
        uniq = direct_themes(body, ot)
        if uniq:
            for th in uniq[:2]:
                for c, _ in cs:
                    ev.append((ch, mid, t, c, th, th, tag, w, body[:90], 1))
            continue
        ths = [th for th, r in rx if r.search(masked(body))][:2]
        if not ths:
            continue
        lead = re.split(r"[,…]|\.\.\.|\"|“", body, maxsplit=1)[0]
        for th in ths:
            for i, (c, pos) in enumerate(cs):
                main = rel or (pos < len(lead) and i == 0)
                ev.append((ch, mid, t, c, th, "낱말", tag, w if main else w * W_SIDE, body[:90], int(main)))

    # ---- 모으기
    today = kst_now().date()
    agg = defaultdict(lambda: {"d": {}, "k": defaultdict(set), "m": set(), "first": "9999", "last": "", "ev": ""})
    for ch, mid, t, c, th, raw, tag, w, snip, main in ev:
        day = t[:10]
        a = agg[(c, th)]
        a["d"][day] = max(a["d"].get(day, 0), w)
        a["k"][tag].add(day)
        if main:
            a["m"].add(day)
        a["first"] = min(a["first"], day)
        if t >= a["last"]:
            a["last"], a["ev"] = t, snip
    pairs = []
    for (c, th), a in agg.items():
        s_all = sum(a["d"].values())
        s_rec = sum(w * 0.5 ** ((today - dt.date.fromisoformat(d)).days / HALF) for d, w in a["d"].items())
        nl, nb, nn = len(a["k"]["표"]), len(a["k"]["특징주"]), len(a["k"]["뉴스"])
        nm_ = len(a["m"])                        # 주어·표·직접 묶음으로 나온 날 (곁다리 언급만이면 '약')
        lv = "강" if (nl >= 2 or (s_all >= 2.0 and nm_ >= 2)) else ("중" if (s_all >= 0.8 and nm_ >= 1) else "약")
        pairs.append([c, c2n.get(c, c), th, group_of(th), round(s_all, 2), round(s_rec, 3), len(a["d"]), nl, nb, nn, a["first"], a["last"][:10], lv, a["ev"]])
    by = defaultdict(list)
    for p in pairs:
        by[p[0]].append(p)
    for c, ps in by.items():
        ps.sort(key=lambda p: (-p[4], -p[5]))
        tot = sum(p[4] for p in ps if p[12] != "약") or 1
        for r, p in enumerate(ps, 1):
            p.append(r); p.append(round(p[4] / tot, 3) if p[12] != "약" else None)

    DATA.mkdir(parents=True, exist_ok=True)
    # ---- 공개용 1: 테마 구성 종목 (강·중, 종목마다 강·중 상위 5개 테마까지) — '~코드' = 중 등급
    themes_pub = {}
    for c, ps in by.items():
        good = [p for p in ps if p[12] != "약" and public_ok(p[2])][:MAXRANK]
        for p in good:
            t_ = themes_pub.setdefault(p[2], {"g": p[3], "c": []})
            t_["c"].append(c if p[12] == "강" else "~" + c)
    themes_pub = {k: v for k, v in sorted(themes_pub.items()) if len(v["c"]) >= 2}
    dts = [m[2] for m in msgs]
    meta = {"asof": f"{kst_now():%Y-%m-%d %H:%M}", "msg_from": min(dts), "msg_to": max(dts), "n_messages": len(msgs),
            "n_evidence": len(ev), "n_pairs": len(pairs), "n_stocks": len(by), "n_themes": len(set(p[2] for p in pairs)),
            "half_life_days": HALF, "weights": f"표 {W_A} · 특징주 {W_B} · 뉴스 {W_C} · 주어 아닌 종목 ×{W_SIDE}"}
    tmap = {"asof": meta["asof"], "msg_to": meta["msg_to"], "n_messages": len(msgs), "maxrank": MAXRANK, "themes": themes_pub}
    _write_json(DATA / "theme_map.json", tmap)

    # ---- 공개용 2: 최근 3주 기사 제목 (링크 있는 것만) — 그 제목이 직접 말한 테마(th)·사전 낱말 테마(tw)·종목(s)·방향(p)
    pub = set(themes_pub)
    news, seen = defaultdict(list), set()
    for ch, t, line, url, tx in cand:
        tz = bool(TZ.match(line))
        body = re.sub(r"^\s*(?:✅|📌|>>)\s*", "", TZ.sub(" ", line)).strip()
        key = (t[:10], re.sub(r"\W", "", body)[:40])
        if key in seen:
            continue
        cs = [c for c, _ in find(body)][:4]
        if ch == "moneythemestock":
            rel = re.search(r"\[관련 종목\](.+)", tx)
            if rel:
                for x in rel.group(1).split("|"):
                    x = re.sub(r"\(.*?\)", "", x).strip()
                    c = n2c.get(x) or n2c.get(x.replace(" ", ""))
                    if c and c not in cs:
                        cs.append(c)
        th = [x for x in direct_themes(body) if x in pub]
        tw = [x for x, r in rx if x in pub and x not in th and r.search(masked(body))][:3]
        if not (cs or th or tw):
            continue
        seen.add(key)
        p = (1 if POS.search(body) else 0) - (1 if NEG.search(body) else 0)
        news[t[:10]].append({"t": t[11:16], "h": body[:150], "u": url[:300], "k": int(tz), "s": cs[:6], "th": th, "tw": tw, "p": p})
    tnews = {"asof": meta["asof"], "days": {d: sorted(v, key=lambda x: x["t"]) for d, v in sorted(news.items())}}
    _write_json(DATA / "theme_news.json", tnews)

    if write_csv:
        _write_local(pairs, by, ev, msgs, n2c, c2n, mk, agg, meta)
    lvc = Counter(p[12] for p in pairs)
    log(f"테마 분류표: 글 {len(msgs):,}개(새로 보관 {added}) · 강 {lvc['강']} 중 {lvc['중']} 약 {lvc['약']} · 공개 테마 {len(themes_pub)}개 · "
        f"공개 뉴스 제목 {sum(len(v) for v in news.values()):,}개({len(news)}일)")
    return tmap, tnews


def _write_json(p, obj):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def _write_local(pairs, by, ev, msgs, n2c, c2n, mk, agg, meta):
    """내 PC 전용 전체 분류표 — SQLite + 엑셀용 CSV (근거 문장 포함, 사이트에 안 올림)"""
    db = DATA / "themes.sqlite"
    tmp = db.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript("""
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE messages(ch TEXT, id INTEGER, dt TEXT, text TEXT, PRIMARY KEY(ch, id));
    CREATE TABLE stocks(code TEXT PRIMARY KEY, name TEXT, market TEXT);
    CREATE TABLE evidence(ch TEXT, msg_id INTEGER, dt TEXT, code TEXT, theme TEXT, theme_raw TEXT, kind TEXT, weight REAL, snippet TEXT, main INTEGER);
    CREATE TABLE stock_theme(code TEXT, name TEXT, theme TEXT, theme_group TEXT, score_all REAL, score_recent REAL, n_days INTEGER,
        n_list_days INTEGER, n_tz_days INTEGER, n_news_days INTEGER, first_day TEXT, last_day TEXT, level TEXT, last_evidence TEXT,
        rank INTEGER, share REAL, PRIMARY KEY(code, theme));
    CREATE TABLE themes(theme TEXT PRIMARY KEY, theme_group TEXT, n_stocks INTEGER, n_strong INTEGER, n_days INTEGER, first_day TEXT, last_day TEXT, top_stocks TEXT);
    CREATE INDEX ev_code ON evidence(code); CREATE INDEX ev_theme ON evidence(theme); CREATE INDEX st_theme ON stock_theme(theme);
    """)
    con.executemany("INSERT OR IGNORE INTO messages VALUES(?,?,?,?)", msgs)
    con.executemany("INSERT INTO stocks VALUES(?,?,?)", [(c, c2n.get(c, c), mk.get(c)) for c in sorted(set(n2c.values()))])
    con.executemany("INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?,?)", ev)
    con.executemany("INSERT INTO stock_theme VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", pairs)
    tm = defaultdict(list)
    for p in pairs:
        tm[p[2]].append(p)
    trow = []
    for th, ps in tm.items():
        ps.sort(key=lambda p: -p[4])
        days = set()
        for p in ps:
            days |= set(agg[(p[0], th)]["d"])
        trow.append((th, group_of(th), len(ps), sum(p[12] == "강" for p in ps), len(days), min(p[10] for p in ps), max(p[11] for p in ps),
                     ", ".join(f"{p[1]}({p[4]:g})" for p in [q for q in ps if q[12] != "약"][:15])))
    con.executemany("INSERT INTO themes VALUES(?,?,?,?,?,?,?,?)", trow)
    meta = dict(meta, channels=json.dumps(Counter(m[0] for m in msgs), ensure_ascii=False))
    con.executemany("INSERT INTO meta VALUES(?,?)", [(k, str(v)) for k, v in meta.items()])
    con.execute("""CREATE VIEW v_stock AS SELECT code, name, group_concat(theme || '(' || level || ')', ', ') AS themes, max(last_day) AS last_day,
                   sum(score_all) AS score FROM (SELECT * FROM stock_theme WHERE level != '약' ORDER BY code, rank) GROUP BY code""")
    con.commit(); con.close()
    tmp.replace(db)

    def wcsv(name, header, rows):
        with open(DATA / name, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f); w.writerow(header); w.writerows(rows)
    rows = []
    for c, ps in by.items():
        good = [p for p in ps if p[12] != "약"]
        if not good:
            continue
        rec = sorted(good, key=lambda p: -p[5])
        grp = list(dict.fromkeys(p[3] for p in good))
        rows.append([c, c2n.get(c, c), mk.get(c, ""), len(good), " · ".join(grp[:4]),
                     " · ".join(f"{p[2]}" for p in good[:5]), " · ".join(f"{p[4]:g}" for p in good[:5]),
                     " · ".join(p[2] for p in rec[:3] if p[5] >= 0.1), max(p[11] for p in good)])
    rows.sort(key=lambda r: (-r[3], r[1]))
    wcsv("종목별_테마.csv", ["코드", "종목", "시장", "테마 수(강·중)", "묶음", "테마(점수 순, 최대 5)", "점수", "요즘 테마(반감기 20일)", "마지막 근거일"], rows)
    trs = sorted(trow, key=lambda r: (r[1], -r[3], -r[2]))
    wcsv("테마별_종목.csv", ["테마", "묶음", "종목 수(전체)", "강 종목 수", "나온 날 수", "처음", "마지막", "주요 종목(점수, 강·중 최대 15)"], trs)
    wcsv("종목_테마_전체.csv", ["코드", "종목", "테마", "묶음", "점수(누적)", "점수(최근)", "나온 날", "표 날", "특징주 날", "뉴스 날", "처음", "마지막", "등급", "마지막 근거", "종목 안 순위", "비중"],
         sorted(pairs, key=lambda p: (p[1], p[14])))


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def live_snapshot(log=print):
    """오늘 KRX 전 종목 [등락률 %, 거래대금 억] → snap/오늘/theme_px.json (레이더가 거래일 10·12·16시 · 20:25 에 --live 로 부름)
    키움 거래대금 상위(ka10032)를 끝까지 넘기면 전 종목이 나옴 (KRX 만, 넥스트레이드 제외)
    등락률은 레이더의 정규장 종가 파일(krx_close.json, 15:37 저장)이 있으면 그 값 → 장 마감 확정(final). 없으면 장중 현재가 기준
    확정 스냅숏이 이미 있으면 다시 받지 않음 (16시 뒤 키움 KRX 값에는 애프터마켓 체결이 섞임)"""
    t = kst_now()
    if t.time() < dt.time(9, 0):
        return None
    d = OUT / "snap" / t.strftime("%Y%m%d")
    f = d / "theme_px.json"
    old = _load(f)
    if old and old.get("final"):
        return old
    import kiwoom as KW
    kw = KW.Kiwoom()
    body = {"mrkt_tp": "000", "mang_stk_incls": "1", "stex_tp": "1"}
    px, cont = {}, None
    for _ in range(80):                                 # 한 쪽 100종목 안팎 · 전 종목(ETF 포함 약 4,300) 44쪽 · 약 16초
        r, cont = kw.call("ka10032", "/api/dostk/rkinfo", body, cont)
        rows = r.get("trde_prica_upper") or []
        for x in rows:
            c = str(x.get("stk_cd", "")).split("_")[0].strip()
            rt, amt = KW.num(x.get("flu_rt")), KW.num(x.get("trde_prica"), True)     # 거래대금 단위 백만 원
            if c and rt is not None and amt is not None and c not in px:
                px[c] = [round(rt, 2), round(amt / 100, 1)]
        if not rows or not cont:
            break
    if len(px) < 1000:
        raise RuntimeError(f"키움 거래대금 상위가 {len(px)}종목뿐")
    kc = _load(d / "krx_close.json") or {}
    if kc:                                              # 정규장 종가 기준 등락률로 바꾸고 주식만 남김(ETF·ETN 빼기)
        px = {c: [round(kc[c]["rt"], 2) if kc[c].get("rt") is not None else v[0], v[1]] for c, v in px.items() if c in kc}
    snap = {"day": t.strftime("%Y-%m-%d"), "at": t.strftime("%Y-%m-%d %H:%M"), "final": bool(kc), "px": px}
    d.mkdir(parents=True, exist_ok=True)
    _write_json(f, snap)
    log(f"테마 시세: {snap['at']} {'장 마감' if kc else '장중'} {len(px):,}종목 저장")
    return snap


PX_DAYS = 12                   # 사이트로 올리는 레이더 시세: 최근 12거래일 (사이트는 10거래일 보여 줌)


def write_px(log=print):
    """공개용 theme_px.json — 최근 거래일별 [정규장 등락률, 거래대금 억(스냅숏이 있는 날만, 없으면 null)] (테마 종목만)
    사이트(tools/theme_page.py)가 FinanceData KRX 목록 대신 이 값을 먼저 씀 — FinanceData 는 하루 중 아무 때나 갱신돼
    그날 마지막 파일이 장중(15:0x)이나 애프터마켓(18:3x) 값인 날이 있음 (2026-12-07~09)"""
    tmap = _load(DATA / "theme_map.json") or {}
    codes = {c.lstrip("~") for v in (tmap.get("themes") or {}).values() for c in v["c"]}
    days, n = {}, 0
    for d in sorted((OUT / "snap").glob("20[0-9][0-9][0-9][0-9][0-9][0-9]"), reverse=True):
        kc, sp = _load(d / "krx_close.json") or {}, _load(d / "theme_px.json") or {}
        if len(kc) < 300 and not sp.get("px"):
            continue
        px = {}
        for c in codes:
            s, k = (sp.get("px") or {}).get(c), kc.get(c)
            rt = k["rt"] if k and k.get("rt") is not None else (s[0] if s else None)
            if rt is not None:
                px[c] = [round(rt, 2), s[1] if s else None]
        if px:
            day = f"{d.name[:4]}-{d.name[4:6]}-{d.name[6:]}"
            days[day] = {"at": sp.get("at"), "final": bool(kc) or bool(sp.get("final")), "px": px}
            n += 1
        if n >= PX_DAYS:
            break
    if not days:
        return None
    obj = {"asof": max((v["at"] or "") for v in days.values()) or None, "days": days}
    _write_json(DATA / "theme_px.json", obj)
    last = max(days)
    log(f"테마 시세: {len(days)}거래일({min(days)}~{last}) · 마지막 {days[last]['at'] or '종가만'}{'' if days[last]['final'] else ' 장중'}")
    return obj


def upload(log=print):
    """릴리스 theme-data 에 theme_map.json · theme_news.json · theme_px.json 올림 (사이트 daily.yml · theme.yml 이 받아 씀)"""
    sys.path.insert(0, str(ROOT / "tools" / "market"))
    import flow_kiwoom as FK
    if FK.gh("release", "view", RELEASE, check=False).returncode != 0:
        FK.gh("release", "create", RELEASE, "--prerelease", "--title", "테마 분류 데이터",
              "--notes", "사이트 '테마' 페이지용 — 테마별 구성 종목과 최근 3주 기사 제목·링크. 내 PC 의 tools/radar/theme_db.py 가 매일 올림")
    files = [str(DATA / n) for n in ("theme_map.json", "theme_news.json", "theme_px.json") if (DATA / n).exists()]
    FK.gh("release", "upload", RELEASE, *files, "--clobber")
    log("테마 분류표: 릴리스 theme-data 에 올림")


def last_built():
    p = DATA / "theme_map.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("asof", "")
    except Exception:  # noqa: BLE001
        return ""


if __name__ == "__main__":
    build()
    if "--live" in sys.argv:                    # 분류표(약 5분) 뒤에 받음 → 16:00 장후 급등 조회와 키움 조회가 겹치지 않음
        try:
            live_snapshot()
        except Exception as e:  # noqa: BLE001
            print(f"테마 시세 받기 실패: {e!r}"[:200])
    write_px()
    if "--upload" in sys.argv:
        upload()
