"""최근 테마 사전 — '요즘 시장이 같이 묶는 테마'를 텔레그램 글로 만듦 (키움 테마 142개는 오래된 분류라 보조로만)

출처 (최근 60일, 하루에 같은 테마·종목은 한 번만 셈)
  A. 머니서퍼 '테마·대장주' 글 — 매시간 강한 테마 5개와 대장 3종목 (가중치 1)
  B. 특징주 레이더 '[특징주]' 제목 — 제목 속 종목 이름 + 테마 낱말 (가중치 0.8)
  C. 머니서퍼 뉴스 글의 '[관련 종목]', 구독 중인 텔레그램 뉴스 제목(radar-out/telegram) — B와 같은 방식 (가중치 0.3 — 대형주는 뉴스에 자주 나와 엉뚱한 테마가 붙기 쉬움)
점수 = 나온 날마다 가중치 × 0.5^(지난 날수 / 20) 를 더함 → 0.35 이상만 '최근 테마'로 씀 (뉴스 제목 하루만으론 안 됨)
테마 낱말 = 아래 WORDS + A에 나온 테마 이름(괄호 앞 부분) — 새 테마가 A에 나오면 B·C 제목에도 자동으로 붙음

A·B 채널은 공개 채널 웹 미리보기(t.me/s/채널)에서 받음 — 로그인 없음, 1초 간격, 10분에 한 번까지
보관: radar-out/tme/채널.jsonl (받은 글) · radar-out/themes_tg.json (결과) · radar-out/stock_names.json (전 종목 이름, 하루 한 번)
제목만 씀 (기사 본문은 읽지 않음)
"""
import datetime as dt
import html
import json
import re
import threading
import time
from pathlib import Path

import requests

CHANNELS = {"moneythemestock": "머니서퍼", "characteristicstock": "특징주 레이더"}
DAYS, HALF, MIN_S, KEEP_DAYS = 60, 20.0, 0.35, 75
W_A, W_B, W_C = 1.0, 0.8, 0.3                  # 테마 목록 글 · [특징주] 제목 · 그 밖의 뉴스 제목
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
WORDS = {   # 테마 → 제목 낱말 (A의 테마 이름과 같게 맞춤)
    "AI 데이터센터": ["데이터센터", "데이터 센터"], "액침냉각": ["액침냉각"], "양자컴퓨팅": ["양자"],
    "정보 보안": ["보안", "해킹", "랜섬웨어", "사이버"], "의료AI": ["의료AI", "의료 AI"], "로봇": ["로봇", "휴머노이드"],
    "자율주행": ["자율주행"], "스마트 글래스": ["스마트글래스", "스마트 글래스", "AR글래스", "AI 안경", "AI안경"],
    "HBM": ["HBM"], "반도체 유리기판": ["유리기판"], "CXL": ["CXL"], "온디바이스 AI": ["온디바이스"],
    "AI 반도체": ["AI반도체", "AI 반도체", "NPU"], "퓨리오사AI": ["퓨리오사"],
    "전력기기": ["변압기", "전력기기", "전력망", "송전", "배전", "초고압", "버스덕트"], "전선": ["전선", "케이블"],
    "원전": ["원전", "원자력", "SMR", "소형모듈원자로"], "ESS(전력저장장치)": ["ESS", "에너지저장"],
    "태양광": ["태양광"], "풍력": ["풍력"], "수소": ["수소"], "SOFC(고체산화물연료전지)": ["SOFC", "연료전지"],
    "2차전지": ["2차전지", "이차전지", "배터리", "양극재", "음극재", "리튬", "전고체"],
    "조선": ["조선", "LNG선", "선박", "마스가", "MASGA"], "방산": ["방산", "방위산업", "미사일", "전투기", "K9", "K2전차"],
    "우주항공": ["우주", "위성", "발사체", "누리호", "스페이스X", "스페이스엑스"], "드론": ["드론"], "철강": ["철강"],
    "재건축": ["재건축", "재개발"], "전쟁 재건": ["우크라이나 재건", "재건 사업", "재건사업", "전후 재건", "가자 재건"], "지주사": ["지주사", "지주회사", "상법"],
    "밸류업": ["밸류업", "저PBR"], "STO(증권형 토큰 발행)": ["STO", "토큰증권"],
    "스테이블코인": ["스테이블코인", "원화코인", "원화 코인"], "가상자산": ["가상자산", "가상화폐", "비트코인", "코인"],
    "핀테크": ["핀테크", "간편결제"], "제약/바이오": ["임상", "신약", "기술이전", "기술수출", "FDA"],
    "비만치료제": ["비만", "GLP"], "치매": ["치매", "알츠하이머"], "항암제": ["항암"], "ADC": ["ADC"],
    "의료기기": ["의료기기"], "화장품": ["화장품", "K뷰티", "K-뷰티"], "엔터테인먼트": ["엔터", "K팝", "K-팝", "콘서트"],
    "게임": ["게임"], "광통신": ["광통신", "광모듈", "광트랜시버", "CPO"], "PCB/FPCB(회로기판)": ["PCB", "기판"],
    "MLCC(적층세라믹콘덴서)": ["MLCC"], "전기차": ["전기차"], "대북/남북경협": ["남북", "북한", "개성공단"],
    "저출산": ["저출산"], "탈모": ["탈모"], "아이폰": ["애플", "아이폰"], "폴더블폰": ["폴더블"],
    "희토류": ["희토류"], "정유": ["정유"], "증권": ["증권주"], "은행/금융지주": ["은행주", "금융지주"],
    "해운": ["해운"], "초전도체": ["초전도"], "가스터빈": ["가스터빈"],
    "신규상장": ["신규상장", "상장 첫날"], "저가항공(LCC)": ["LCC", "저비용항공"], "카지노/여행": ["카지노", "면세", "관광"],
}
ALIAS = {"조선/LNG선": "조선", "방위산업": "방산", "양자컴퓨터": "양자컴퓨팅", "이차전지": "2차전지"}
GENERIC = {"AI", "IT", "SW", "5G", "건설", "부품", "소재", "장비"}       # A 테마 이름 중 제목 낱말로 쓰면 너무 넓은 것
JOSA = set("은는이가을를의도와과로에만")
URL = re.compile(r"https?://\S+|www\.\S+")
BLK = re.compile(r'<div class="tgme_widget_message_wrap.*?(?=<div class="tgme_widget_message_wrap|$)', re.S)
_ST = {"fetching": False, "last_fetch": 0.0, "err": None, "built": None, "key": None}
_lock = threading.Lock()


def _kst_now():
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).replace(tzinfo=None)


# ---------------------------------------------------------------------- 공개 채널 받기
def _page(ch, before=None):
    r = requests.get(f"https://t.me/s/{ch}" + (f"?before={before}" if before else ""), headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for b in BLK.findall(r.text):
        m = re.search(r'data-post="[^/]+/(\d+)"', b)
        d = re.search(r'<time datetime="([^"]+)"', b)
        if not (m and d):
            continue
        t = re.search(r'<div class="tgme_widget_message_text[^>]*>(.*?)</div>', b, re.S)
        tx = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", t.group(1)))) if t else ""
        kst = dt.datetime.fromisoformat(d.group(1)).astimezone(dt.timezone(dt.timedelta(hours=9))).replace(tzinfo=None)
        out.append({"dt": f"{kst:%Y-%m-%d %H:%M:%S}", "id": int(m.group(1)), "text": tx})
    return out


def fetch(out, log=print, days=KEEP_DAYS):
    """채널마다 저장된 마지막 글 이후만 받음 (처음이면 days 일치)"""
    d = out / "tme"
    d.mkdir(parents=True, exist_ok=True)
    cut = f"{_kst_now() - dt.timedelta(days=days):%Y-%m-%d}"
    n_new = 0
    for ch in CHANNELS:
        f = d / f"{ch}.jsonl"
        old = {}
        if f.exists():
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    x = json.loads(ln); old[x["id"]] = x
                except Exception:  # noqa: BLE001
                    pass
        top = max(old) if old else 0
        new, before = {}, None
        for _ in range(400):
            rs = _page(ch, before)
            if not rs:
                break
            for x in rs:
                if x["id"] not in old:
                    new[x["id"]] = x
            ids = [x["id"] for x in rs]
            if min(ids) <= top or min(x["dt"] for x in rs) < cut:
                break
            before = min(ids)
            time.sleep(1.0)
        if new:
            old.update(new)
            keep = sorted((x for x in old.values() if x["dt"] >= cut), key=lambda x: x["id"])
            tmp = f.with_suffix(".tmp")
            tmp.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in keep) + "\n", encoding="utf-8")
            tmp.replace(f)
            n_new += len(new)
    return n_new


# ---------------------------------------------------------------------- 종목 이름
def save_names(out, kw):
    """키움 종목정보 리스트(ka10099) → radar-out/stock_names.json (하루 한 번)"""
    f = out / "stock_names.json"
    try:
        if f.exists() and json.loads(f.read_text(encoding="utf-8")).get("day") == str(_kst_now().date()):
            return
    except Exception:  # noqa: BLE001
        pass
    rows = []
    for mk in ("0", "10"):
        cont = None
        while True:
            d, cont = kw.call("ka10099", "/api/dostk/stkinfo", {"mrkt_tp": mk}, cont)
            for r in d.get("list") or []:
                if r.get("marketName") in ("거래소", "코스닥") and r.get("name"):
                    rows.append([r["code"], r["name"].strip()])
            if not cont:
                break
    if len(rows) > 1500:
        f.write_text(json.dumps({"day": str(_kst_now().date()), "rows": rows}, ensure_ascii=False), encoding="utf-8")


ETF = re.compile(r"ETN|^(KODEX|TIGER|KBSTAR|RISE|ACE|SOL|HANARO|KOSEF|ARIRANG|PLUS|TIMEFOLIO|WOORI|1Q|KIWOOM|BNK|UNICORN|TRUSTON|FOCUS|VITA|KCGI|마이다스|에셋플러스|파워|히어로즈|마이티)\b")


def _names(out, base):
    n2c = {}
    f = out / "stock_names.json"
    rows = []
    try:
        rows = json.loads(f.read_text(encoding="utf-8"))["rows"]
    except Exception:  # noqa: BLE001
        pass
    if base:
        rows = rows + [[c, n] for c, n in zip(base["stocks"]["c"], base["stocks"]["n"])]
    for c, n in rows:
        if not n or len(n) < 2 or ETF.search(n):
            continue
        n2c.setdefault(n, c)
        n2c.setdefault(n.replace(" ", ""), c)
    return n2c


# ---------------------------------------------------------------------- 사전 만들기
def _sources(out):
    """(시각, 출처, 글) — A·B 채널은 웹에서 받은 것, C 는 구독 중인 텔레그램 뉴스 채널"""
    lo = f"{_kst_now() - dt.timedelta(days=DAYS + 1):%Y-%m-%d}"
    for ch in CHANNELS:
        f = out / "tme" / f"{ch}.jsonl"
        if f.exists():
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    x = json.loads(ln)
                except Exception:  # noqa: BLE001
                    continue
                if x["dt"] >= lo:
                    yield x["dt"], ch, x["text"]
    d = out / "telegram"
    if d.exists():
        for f in sorted(d.glob("*.jsonl")):
            if f.stem < lo.replace("-", ""):
                continue
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    x = json.loads(ln)
                except Exception:  # noqa: BLE001
                    continue
                if "머니서퍼" in str(x.get("chat")):               # 같은 채널을 웹에서도 받으므로 건너뜀
                    continue
                yield x["dt"], "tg", x.get("text") or ""


def build(out, base=None):
    n2c = _names(out, base)
    if not n2c:
        return None
    pat = re.compile("|".join(re.escape(n) for n in sorted(n2c, key=len, reverse=True)))

    def find(text):
        res = []
        for m in pat.finditer(text):
            nm, a, b = m.group(0), m.start(), m.end()
            if a > 0 and re.match(r"[가-힣A-Za-z0-9]", text[a - 1]):
                continue
            if len(nm) <= 2 and b < len(text) and re.match(r"[가-힣]", text[b]) and text[b] not in JOSA:
                continue
            if re.match(r"[A-Za-z0-9]", nm[-1]) and b < len(text) and re.match(r"[A-Za-z0-9]", text[b]):
                continue
            res.append(n2c[nm])
        return list(dict.fromkeys(res))

    obs = []                                     # (날짜, 테마, 코드, 가중치, 근거)
    heads = []                                   # (날짜, 제목, 코드들, 가중치, 근거 앞말)
    a_names = set()
    for t, src, tx in _sources(out):
        if src == "moneythemestock" and "테마·대장주" in tx:
            th = None
            for line in tx.splitlines():
                m = re.match(r"^\d+\.\s*(.+?)\s*\|\s*([+-]?[\d.]+)%", line)
                if m:
                    th = ALIAS.get(m.group(1).strip(), m.group(1).strip()); a_names.add(th); continue
                m = re.match(r"^-\s*(.+?)\s*\|\s*([+-]?[\d.,]+)%", line)
                if m and th:
                    c = n2c.get(m.group(1).strip()) or n2c.get(m.group(1).replace(" ", ""))
                    if c:
                        obs.append((t, th, c, W_A, f"{t[5:7]}/{t[8:10]} {t[11:16]} 테마 대장 {m.group(2)}%"))
            continue
        if src == "moneythemestock":
            rel = re.search(r"\[관련 종목\](.+)", tx)
            if rel:
                nms = [re.sub(r"\(.*?\)", "", x).strip() for x in rel.group(1).split("|")]   # '한국카본 | 태광산업' (코드 없음, 해외는 괄호에 가격)
                cs = [n2c.get(x) or n2c.get(x.replace(" ", "")) for x in nms]
                cs = list(dict.fromkeys(c for c in cs if c))
                head = URL.sub(" ", tx.split("[관련 종목]")[0]).strip().splitlines()
                if cs and head and len(cs) <= 3:
                    heads.append((t, head[0][:140], cs, W_C, "뉴스"))
            continue
        for line in URL.sub(" ", tx).splitlines():
            line = line.strip()
            tz = line.startswith("[특징주]")
            if src == "characteristicstock" and not tz:
                continue
            if not (8 <= len(line) <= 160):
                continue
            cs = find(line.replace("[특징주]", " "))
            if cs and len(cs) <= 3:
                heads.append((t, line, cs, W_B if tz else W_C, "특징주" if tz else "뉴스"))
    words = {th: list(ws) for th, ws in WORDS.items()}
    for th in a_names:                           # A에 나온 테마 이름도 제목 낱말로 (괄호 앞 부분)
        w = re.sub(r"\(.*?\)", "", th).strip()
        if len(w) >= 2 and w not in GENERIC and not re.fullmatch(r"[A-Za-z0-9 ]{1,3}", w):
            words.setdefault(th, []).append(w)
    rx = [(th, re.compile("|".join(re.escape(w) for w in sorted(set(ws), key=len, reverse=True)))) for th, ws in words.items()]
    for t, line, cs, w, tag in heads:
        ths = [th for th, r in rx if r.search(line)]
        for th in ths[:2]:
            for c in cs:
                obs.append((t, th, c, w, f"{t[5:7]}/{t[8:10]} {tag}: {line.replace('[특징주]', '').strip()[:70]}"))
    today = _kst_now().date()
    agg = {}
    for t, th, c, w, ev in obs:
        day = dt.date.fromisoformat(t[:10])
        k = (c, th)
        a = agg.setdefault(k, {"d": {}, "last": "", "ev": "", "src": set()})
        a["d"][day] = max(a["d"].get(day, 0), w)
        a["src"].add("A" if "테마 대장" in ev else ("B" if "특징주:" in ev else "C"))
        if t >= a["last"]:
            a["last"], a["ev"] = t, ev
    by, members = {}, {}
    for (c, th), a in agg.items():
        s = sum(w * 0.5 ** ((today - d).days / HALF) for d, w in a["d"].items())
        if s < MIN_S:
            continue
        by.setdefault(c, []).append([th, round(s, 2), a["last"][5:10].replace("-", "/"), "".join(sorted(a["src"])), a["ev"], len(a["d"])])
        members.setdefault(th, []).append([c, round(s, 2)])
    for c in by:
        by[c].sort(key=lambda x: -x[1])
    for th in members:
        members[th].sort(key=lambda x: -x[1])
    res = {"asof": f"{_kst_now():%Y-%m-%d %H:%M}", "days": DAYS, "half": HALF, "n_obs": len(obs),
           "n_stocks": len(by), "n_themes": len(members), "by": by, "members": members}
    (out / "themes_tg.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return res


def _src_key(out):
    fs = [out / "tme" / f"{ch}.jsonl" for ch in CHANNELS] + [out / "stock_names.json"]
    d = out / "telegram"
    if d.exists():
        fs += sorted(d.glob("*.jsonl"))[-3:]
    return tuple((str(f), f.stat().st_mtime) for f in fs if f.exists()) + (str(_kst_now().date()),)


def get(out, base=None, log=print, fetch_every=600):
    """지금 가진 사전을 바로 돌려주고, 10분이 지났으면 뒤에서 새 글을 받아 다시 만듦 (갱신을 기다리게 하지 않음)"""
    with _lock:
        if not _ST["fetching"] and time.time() - _ST["last_fetch"] > fetch_every:
            _ST["fetching"], _ST["last_fetch"] = True, time.time()

            def job():
                try:
                    n = fetch(out, log)
                    _ST["err"] = None
                    if n:
                        log(f"테마 채널 새 글 {n}개")
                except Exception as e:  # noqa: BLE001
                    _ST["err"] = f"테마 채널 받기 실패: {e!r}"[:160]; log(_ST["err"])
                finally:
                    _ST["fetching"] = False
            threading.Thread(target=job, daemon=True).start()
    key = _src_key(out)
    if _ST["built"] is not None and _ST["key"] == key:
        return _ST["built"]
    try:
        res = build(out, base)
    except Exception as e:  # noqa: BLE001
        _ST["err"] = f"테마 사전 만들기 실패: {e!r}"[:160]; log(_ST["err"])
        res = None
    if res is None:
        f = out / "themes_tg.json"
        try:
            res = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        except Exception:  # noqa: BLE001
            res = None
    _ST["built"], _ST["key"] = res, key
    return res


def status():
    return {k: _ST[k] for k in ("fetching", "err")}


if __name__ == "__main__":                       # 수동 실행: 받기 + 만들기 + 요약
    import sys
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "radar-out"
    print("새 글", fetch(out))
    r = build(out)
    print({k: r[k] for k in ("asof", "n_obs", "n_stocks", "n_themes")})
