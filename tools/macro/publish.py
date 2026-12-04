"""데일리 매크로 — Claude 가 쓴 글을 검사해 사이트에 올린다

python publish.py [날짜] [--no-push]
  읽음  Claude_Code/macro-work/<날짜>/report.json (Claude 가 씀) · input.json (collect.py)
  씀    kr-sector-charts/macro/reports/<날짜>.json · macro/list.json  (+ collect.py 가 쓴 macro/data.json)
  push  main 의 macro/ 만 commit → GitHub Actions 'macro' 워크플로가 몇 분 안에 사이트(gh-pages/macro/)에 반영
검사  필수 칸 · 시나리오 확률 합 · 링크 모양 · 근거 id · 한국 언론 링크 · 기사 요약문과 8어절 이상 같은 문장(베낌) → 하나라도 걸리면 멈춤
"""
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SITE = REPO / "macro"
WORK = REPO.parent / "macro-work"
KST = dt.timezone(dt.timedelta(hours=9))
STANCE = {"비우호": -2, "다소 비우호": -1, "중립": 0, "다소 우호": 1, "우호": 2}
SEC_KEYS = ("rates", "fx", "cmd", "ai", "korea")


def git(*args, check=True):
    r = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 실패:\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


def words(s):
    return re.findall(r"[0-9A-Za-z가-힣%.]+", (s or "").lower())


# 한국 언론은 쓰지 않음 (2026-12-04 사용자 요청 — 가공·왜곡이 심함). 공공기관(.go.kr·.or.kr·.re.kr·.ac.kr)과 우리 사이트는 허용
KR_NEWS = ("hankyung.com", "chosun.com", "joins.com", "donga.com", "sedaily.com", "newsis.com", "fnnews.com",
           "heraldcorp.com", "koreaherald.com", "inews24.com", "etnews.com", "newspim.com", "naver.com", "daum.net",
           "kedglobal.com", "ajunews.com", "imbc.com", "bloter.net", "hankookilbo.com", "munhwa.com", "segye.com",
           "newstomato.com", "thelec.net", "businesspost.co.kr", "mt.co.kr", "einfomax.co.kr", "yna.co.kr")


def korean_press(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    if not host or host.endswith(("github.io", ".go.kr", ".or.kr", ".re.kr", ".ac.kr")):
        return False
    return host.endswith(".kr") or any(host == d or host.endswith("." + d) for d in KR_NEWS)


def check(R, I):
    E = []
    need = ("date", "title", "summary", "stance", "sections", "reads", "scenarios", "watch", "calendar")
    for k in need:
        if k not in R:
            E.append(f"'{k}' 칸이 없음")
    if E:
        return E
    if not (2 <= len(R["summary"]) <= 5):
        E.append("summary 는 2~5줄")
    st = R["stance"]
    if st.get("label") not in STANCE:
        E.append(f"stance.label 은 {list(STANCE)} 중 하나")
    keys = [s.get("key") for s in R["sections"]]
    for k in SEC_KEYS:
        if k not in keys:
            E.append(f"sections 에 '{k}' 없음")
    ids = {r.get("id") for r in R["reads"]} | {h["id"] for h in I.get("heads", [])}
    kr_heads = {h["id"] for h in I.get("heads", []) if korean_press(h.get("link"))}
    for s in R["sections"]:
        if not s.get("lead") or not s.get("body"):
            E.append(f"섹션 {s.get('key')}: lead·body 필요")
        for x in s.get("refs", []):
            if x not in ids:
                E.append(f"섹션 {s.get('key')}: 근거 id '{x}' 없음")
            elif x in kr_heads:
                E.append(f"섹션 {s.get('key')}: 근거 '{x}' 는 한국 언론 기사 → 해외 원문으로 바꾸기")
    if not (3 <= len(R["reads"]) <= 10):
        E.append("reads 는 3~10개")
    for r in R["reads"]:
        for k in ("id", "src", "title", "url", "gist", "so_what"):
            if not r.get(k):
                E.append(f"read {r.get('id')}: '{k}' 필요")
        if not str(r.get("url", "")).startswith("http"):
            E.append(f"read {r.get('id')}: 링크가 http 로 시작하지 않음")
        if korean_press(r.get("url")):
            E.append(f"read {r.get('id')}: 한국 언론 기사({urlsplit(r['url']).hostname}) → 해외 원문이나 리포트 요약으로 바꾸기")
        if len(r.get("gist", "")) > 420:
            E.append(f"read {r.get('id')}: gist 가 너무 김(420자 안)")
    p = sum(int(s.get("prob", 0)) for s in R["scenarios"])
    if len(R["scenarios"]) != 3 or not (95 <= p <= 105):
        E.append(f"시나리오는 3개, 확률 합 100 (지금 {len(R['scenarios'])}개 · {p})")
    # 베낌 검사: RSS 요약문(원문 일부)과 8어절 연속 같으면 안 됨
    src = set()
    for h in I.get("heads", []):
        w = words(h.get("desc"))
        src |= {" ".join(w[i:i + 8]) for i in range(len(w) - 7)}
    texts = [*R["summary"], R["title"], st.get("why", "")]
    for s in R["sections"]:
        texts += [s["lead"], *s["body"]]
    for r in R["reads"]:
        texts += [r["gist"], r["so_what"]]
    for t in texts:
        w = words(t)
        hit = next((" ".join(w[i:i + 8]) for i in range(len(w) - 7) if " ".join(w[i:i + 8]) in src), None)
        if hit:
            E.append(f"기사 요약문과 8어절이 같음 → 우리 말로 고쳐 쓰기: '{hit}'")
    return E


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    day = args[0] if args else dt.datetime.now(KST).date().isoformat()
    wd = WORK / day
    R = json.loads((wd / "report.json").read_text(encoding="utf-8"))
    I = json.loads((wd / "input.json").read_text(encoding="utf-8"))
    E = check(R, I)
    if E:
        print("[macro] 검사 실패 — report.json 을 고친 뒤 다시 실행하세요:")
        for e in E:
            print("  -", e)
        raise SystemExit(1)
    R["date"] = day
    R["stance"]["score"] = STANCE[R["stance"]["label"]]
    R["made"] = dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    R["data_built"] = I.get("built")
    # 그날 숫자 요약 (지난 글을 볼 때 그날 점검표를 보여 주려고)
    keep = ("us2y", "us10y", "s2s10", "ff", "hy", "dxy", "usdkrw", "usdjpy", "wti", "gold", "copper", "vix", "spx", "sox", "kospi", "kosdaq")
    R["snap"] = {"check": I.get("check"), "score": I.get("score"),
                 "board": {b["key"]: {k: b.get(k) for k in ("name", "last", "d1", "m1", "unit", "date")} for b in I.get("board", []) if b["key"] in keep},
                 "fed": {"eff": I["fed"]["eff"], "meets": I["fed"]["meets"][:4]} if I.get("fed") else None}
    # 근거로 쓴 헤드라인은 제목·매체·링크만 붙여 둠 (다음 날 data.json 이 바뀌어도 링크가 남게)
    used = {x for s in R["sections"] for x in s.get("refs", []) if x.startswith("h")}
    R["heads"] = {h["id"]: {k: h[k] for k in ("src", "title", "link", "t")} for h in I.get("heads", []) if h["id"] in used}
    (SITE / "reports").mkdir(parents=True, exist_ok=True)
    (SITE / "reports" / f"{day}.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    items = []
    for f in sorted((SITE / "reports").glob("*.json")):
        x = json.loads(f.read_text(encoding="utf-8"))
        items.append({"date": x["date"], "title": x["title"], "stance": x["stance"]["label"], "score": x["stance"]["score"],
                      "check": (x.get("snap") or {}).get("score"), "made": x.get("made")})
    items.sort(key=lambda x: x["date"], reverse=True)
    (SITE / "list.json").write_text(json.dumps(items, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")
    print(f"[macro] {day} 검사 통과 → macro/reports/{day}.json · 목록 {len(items)}개")
    if "--no-push" in sys.argv:
        return
    git("add", "-f", "macro")                                  # 로컬 .gitignore 의 reports/ 규칙이 macro/reports 도 막으므로 -f
    if not git("diff", "--cached", "--name-only", "--", "macro"):
        print("[macro] 바뀐 것 없음 — push 생략")
        return
    git("commit", "-q", "-m", f"macro: {day} 데일리 매크로", "--", "macro")
    git("pull", "-q", "--rebase", "--autostash", "origin", "main")
    git("push", "-q", "origin", "main")
    print("[macro] push 완료 → 몇 분 뒤 https://joselee63.github.io/macro.html 에 반영")


if __name__ == "__main__":
    main()
