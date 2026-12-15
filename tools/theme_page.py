"""사이트 '테마' 페이지 데이터 → site/data/theme.json (build_site.py 가 한국 빌드 때 부름)

재료
  theme_map.json · theme_news.json   릴리스 theme-data — 내 PC 의 tools/radar/theme_db.py 가 매일 올림
                                     (텔레그램 글로 만든 테마별 구성 종목 · 최근 3주 기사 제목과 링크)
  theme_px.json                      릴리스 theme-data — 내 PC 레이더가 저장한 최근 12거래일 [정규장 등락률, 거래대금]
                                     + 거래일 10·12·16시 키움 장중 시세 (theme_db.py --live) → 아래 FinanceData 보다 먼저 씀
  KRX 일별 전 종목 시세               FinanceData KRX 목록 캐시 (build_site 의 KRX 상장 목록과 같은 곳) — 그 밖의 날 · 종목, 20거래일 평균
                                     → 등락률(ChagesRatio) · KRX 거래대금(Amount)
                                     ※ 하루 중 아무 때나 갱신돼 그날 마지막 파일이 장중(15:0x)·애프터마켓(18:3x) 값인 날이 있음 (2026-12-07~09)
계산 (화면이 다시 계산하지 않는 것만 여기서)
  종목별 날짜별 [등락률 %, 거래대금 억, 직전 20거래일 평균 거래대금 억]
  테마·섹터별 그날 '이유' 후보 — 그날 기사 제목 중
    · 이 테마를 직접 말한 제목('로봇주 강세', '반도체 테마 매수세')        +3
    · 사전 낱말로 이 테마에 걸린 제목                                     +1 (구성 종목이 함께 나올 때만)
    · 이 테마 종목이 그 방향으로 3% 넘게 움직였고 그 종목을 다룬 제목       +1 + 움직임/10
    · 제목이 반대 방향(하락 ↔ 상승)을 말하면 뺌. 직접 말한 제목도 종목 3% 움직임도 없으면 '이유 없음'
  오른 쪽 이유(up)·내린 쪽 이유(dn) 를 따로 최대 2개씩
python tools/theme_page.py theme_map.json theme_news.json out.json [theme_px.json]     # 따로 돌려 보기 (theme.yml 이 이렇게 부름)
"""
import datetime as dt
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

LISTING_URL = "https://raw.githubusercontent.com/FinanceData/fdr_krx_data_cache/refs/heads/master/data/listing/krx/{}.csv"
NDAYS, HIST, MINN, NWHY = 10, 20, 4, 2
KST = dt.timezone(dt.timedelta(hours=9))


def _get(day, session):
    try:
        r = session.get(LISTING_URL.format(day), timeout=30)
        if r.status_code != 200:
            return day, None
        df = pd.read_csv(io.StringIO(r.content.decode("utf-8-sig")), dtype={"Code": str})
        df = df.dropna(subset=["Code"]).drop_duplicates("Code").set_index("Code")
        return day, df
    except Exception:  # noqa: BLE001
        return day, None


def listings(need=NDAYS + HIST, back=70, log=print):
    """최근 거래일 need 개의 KRX 전 종목 목록 (오래된 것 → 최근). 주말·휴장일 파일이 앞 거래일과 똑같으면 앞 날짜로 봄"""
    today = dt.datetime.now(KST).date()
    days = [today - dt.timedelta(days=k) for k in range(back)]
    days = [d.isoformat() for d in days if d.weekday() < 5]
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (krsc theme page)"
    with ThreadPoolExecutor(6) as ex:
        got = dict(ex.map(lambda d: _get(d, s), days))
    out, sig_prev = [], None
    for d in days:                                   # 최근 → 오래된
        df = got.get(d)
        if df is None or "ChagesRatio" not in df or "Amount" not in df:
            continue
        if (pd.to_numeric(df["Amount"], errors="coerce") > 0).sum() < 1000:     # 값이 빈 날 파일 (2026-12-03 처럼 가격이 '-') → 없는 날로
            continue
        for col in ("ChagesRatio", "Amount", "Volume"):
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)     # float — 레이더 값을 덮어쓸 때 새 pandas 가 정수 열에 소수 넣기를 막음
        sig = (float(df["Amount"].sum()), float(df["Volume"].sum()))
        if out and sig == sig_prev:                  # 같은 자료 → 더 오래된 날짜가 진짜 거래일
            out[-1] = (d, df)
            continue
        out.append((d, df)); sig_prev = sig
        if len(out) >= need:
            break
    out.reverse()
    log(f"      테마: KRX 일별 목록 {len(out)}일 ({out[0][0] if out else '-'} ~ {out[-1][0] if out else '-'})")
    return out


def _radar(px_path, log=print):
    """레이더 시세 theme_px.json → {날짜: {"at", "final", "px": {코드: [등락률, 거래대금 억 | None]}}}"""
    if not px_path:
        return {}
    try:
        return json.load(open(px_path, encoding="utf-8")).get("days") or {}
    except Exception:  # noqa: BLE001
        log("      테마: 레이더 시세(theme_px.json) 없음 → FinanceData 목록만 씀")
        return {}


def merge(L, RD, need=NDAYS + HIST, log=print):
    """FinanceData 일별 목록 L 에 레이더 시세를 덮어씀
    · 같은 날: 등락률 = 레이더(KRX 정규장 종가 기준), 거래대금 = 레이더 스냅숏이 있으면 그 값
    · FinanceData 에 없는 날(오늘 장중 등): 레이더 스냅숏에 거래대금이 1,000종목 이상 있으면 새 날로 넣음 (이름·시장은 가장 최근 목록)"""
    if not L or not RD:
        return L
    have = dict(L)
    tmpl = L[-1][1]
    fixed, added = 0, []
    for d in sorted(RD):
        px = RD[d].get("px") or {}
        rt = pd.Series({c: v[0] for c, v in px.items() if v[0] is not None}, dtype=float)
        am = pd.Series({c: v[1] * 1e8 for c, v in px.items() if v[1] is not None}, dtype=float)
        if d in have:
            df = have[d]
            i = rt.index.intersection(df.index)
            fixed += int((df.loc[i, "ChagesRatio"] - rt[i]).abs().gt(0.005).sum())
            df.loc[i, "ChagesRatio"] = rt[i]
            i = am.index.intersection(df.index)
            df.loc[i, "Amount"] = am[i]
            df.loc[i, "Volume"] = (am[i] > 0).astype(float)      # 거래량은 '거래 있었나'만 씀 (FinanceData 장중 파일엔 0 일 수 있음)
        elif (am > 0).sum() >= 1000 and d > L[0][0]:
            df = tmpl[["Name", "Market"]].copy()
            df["ChagesRatio"] = rt.reindex(df.index)
            df["Amount"] = am.reindex(df.index)
            df["Volume"] = (df["Amount"] > 0).astype(float)
            have[d] = df
            added.append(d)
    out = sorted(have.items())[-need:]
    log(f"      테마: 레이더 시세 {len(RD)}일 반영 (등락률 바로잡은 종목·날 {fixed:,}" + (f" · 새로 넣은 날 {', '.join(added)}" if added else "") + ")")
    return out


def _entries(themes):
    """테마와 섹터(같은 묶음 테마들의 종목 합집합) → {('t'|'g', 이름): (종목 set, 그 안 테마 이름 set)}"""
    ent, grp = {}, {}
    for k, v in themes.items():
        cs = {c.lstrip("~") for c in v["c"]}
        ent[("t", k)] = (cs, {k})
        g = grp.setdefault(v["g"], (set(), set()))
        g[0].update(cs); g[1].add(k)
    for g, v in grp.items():
        ent[("g", g)] = v
    return ent


def _why(news, members, rets, names, groups, g_of, s):
    """그날 기사 제목 중 이 테마가 s 방향(+1 오름, -1 내림)으로 움직인 이유가 될 만한 것 → [(점수, 시각, 번호)]
    names = 이 테마(섹터면 그 안 테마들) 이름 · groups = 그 섹터 이름 · g_of = 테마 → 섹터"""
    out = []
    for i, h in enumerate(news):
        if h["p"] * s < 0:                           # 제목이 반대 방향을 말함
            continue
        direct = bool(names.intersection(h["th"]))
        near = not direct and any(g_of.get(x) in groups for x in h["th"])     # 같은 섹터의 다른 테마를 직접 말함 ('반도체주 급락' → 3D 낸드)
        word = bool(names.intersection(h["tw"]))
        mv = [s * rets[c] for c in h["s"] if c in members and c in rets]
        best = max(mv) if mv else None
        moved = best is not None and best >= 3
        bonus = (1 + min(best, 30) / 10) if moved else (0.3 if best is not None else 0)
        if direct:                                   # 테마를 직접 말한 제목 — 종목이 같이 나오면 더 높게
            score = 3.0 + bonus
        elif near:
            score = 2.0 + bonus
        elif moved and (h["p"] == s or (s > 0 and h["p"] == 0)):
            # 이 테마 종목이 그 방향으로 3% 넘게 움직였고 그 종목을 다룬 제목 — 내린 쪽은 제목이 하락을 말할 때만
            score = 1 + min(best, 30) / 10 + (1 if word else 0)
        else:
            continue
        score += 0.3 * h["k"]
        out.append((round(score, 2), h["t"], i))
    out.sort(key=lambda x: (-x[0], x[1]))
    return out[:NWHY]


def build(map_path, news_path, out_path, px_path=None, log=print):
    tmap = json.load(open(map_path, encoding="utf-8"))
    try:
        tnews = json.load(open(news_path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        tnews = {"days": {}}
        log("      테마: 기사 제목(theme_news.json) 없음 → 이유 없이 만듦")
    themes = tmap["themes"]
    RD = _radar(px_path, log)
    L = merge(listings(log=log), RD, log=log)
    if len(L) < NDAYS + 1:
        raise RuntimeError(f"KRX 일별 목록이 {len(L)}일뿐")
    codes = sorted({c.lstrip("~") for v in themes.values() for c in v["c"]})
    amt = pd.DataFrame({d: df["Amount"] for d, df in L}).reindex(codes)              # 원
    rat = pd.DataFrame({d: df["ChagesRatio"] for d, df in L}).reindex(codes)
    vol = pd.DataFrame({d: df["Volume"] for d, df in L}).reindex(codes)
    alld = [d for d, _ in L]
    show = alld[-NDAYS:]
    stocks = {}
    for d, df in reversed(L):                        # 이름·시장은 가장 최근 목록 기준
        for c in codes:
            if c not in stocks and c in df.index:
                stocks[c] = [str(df.at[c, "Name"]), str(df.at[c, "Market"])[:6]]
    px, why, news_out = {}, {}, {}
    ent = _entries(themes)
    g_of = {k: v["g"] for k, v in themes.items()}
    for d in show:
        j = alld.index(d)
        base = amt.iloc[:, max(0, j - HIST):j].where(lambda x: x > 0).mean(axis=1)
        day = {}
        for c in codes:
            a, r, v = amt.at[c, d], rat.at[c, d], vol.at[c, d]
            if pd.isna(a) or pd.isna(r) or not v or a <= 0:
                continue
            b = base.get(c)
            day[c] = [round(float(r), 2), round(float(a) / 1e8, 1), round(float(b) / 1e8, 1) if pd.notna(b) else None]
        key = d.replace("-", "")
        px[key] = day
        nw = tnews.get("days", {}).get(d, [])
        rets = {c: v[0] for c, v in day.items()}
        used, W = {}, {"t": {}, "g": {}}
        for (u, k), (mem, names) in ent.items():
            inside = [c for c in mem if c in rets]
            if len(inside) < MINN:
                continue
            pair = []
            for s in (1, -1):
                pick = _why(nw, set(inside), rets, names, {g_of[x] for x in names}, g_of, s)
                idx = []
                for _, _, i in pick:
                    if i not in used:
                        used[i] = len(used)
                    idx.append(used[i])
                pair.append(idx)
            if pair[0] or pair[1]:
                W[u][k] = pair
        why[key] = W
        news_out[key] = [[nw[i]["t"], nw[i]["h"], nw[i]["u"], nw[i]["k"], nw[i]["s"]] for i in sorted(used, key=used.get)]
    lr = RD.get(show[-1]) or {}
    live = {"day": show[-1].replace("-", ""), "at": lr["at"]} if lr.get("at") and not lr.get("final") else None    # 마지막 날이 장중 시세
    res = {"asof": show[-1].replace("-", ""), "built": f"{dt.datetime.now(KST):%Y-%m-%d %H:%M}", "live": live,
           "px_at": lr.get("at"),
           "map_asof": tmap.get("asof"), "news_asof": tnews.get("asof"), "n_messages": tmap.get("n_messages"),
           "dates": [d.replace("-", "") for d in show], "stocks": stocks, "themes": themes, "px": px, "news": news_out, "why": why}
    js = json.dumps(res, ensure_ascii=False, separators=(",", ":"))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(js)
    n_why = sum(len(w["t"]) for w in why.values())
    log(f"      테마 페이지: 테마 {len(themes)}개 · 종목 {len(stocks)}개 · {show[0]}~{show[-1]} · 이유 붙은 테마·날 {n_why} · {len(js) // 1024}KB")
    return res


if __name__ == "__main__":
    build(*sys.argv[1:5])
