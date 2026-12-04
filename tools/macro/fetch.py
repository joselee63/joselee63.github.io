"""원문 읽기 도우미 — 기사·연설·리서치 페이지의 본문 글자만 뽑아 보여 줌 (robots.txt 확인)

python fetch.py <주소> [<주소> ...] [--max 7000]
  본문(<p>·<li>·제목)만 모아 앞에서부터 --max 글자까지 출력. 저장하지 않음.
  robots.txt 가 막은 곳·유료벽·PDF 는 그렇다고만 알려 줌 → 다른 원문을 고르면 됨.
"""
import re
import sys

from collect import S, allowed, clean


def text_of(html):
    h1 = re.search(r"(?is)<h1\b[^>]*>(.*?)</h1>", html)              # 글 제목 다음부터 읽음 → 앞쪽 메뉴 글자를 건너뜀
    title = clean(h1.group(1)) if h1 else ""
    html = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header|form|aside)\b.*?</\1>", " ", html[h1.end():] if h1 else html)
    m = re.search(r"(?is)<(article|main)\b.*?</\1>", html)
    body = m.group(0) if m and len(m.group(0)) > 2000 else html
    parts = ["## " + title] if title else []
    for tag, inner in re.findall(r"(?is)<(h1|h2|h3|p|li|blockquote)\b[^>]*>(.*?)</\1>", body):
        t = clean(inner)
        if len(t) < 25 and tag in ("p", "li"):
            continue
        parts.append(("## " if tag in ("h1", "h2", "h3") else "") + t)
    out, seen = [], set()
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return "\n".join(out)


def main():
    args = sys.argv[1:]
    mx = 7000
    if "--max" in args:
        i = args.index("--max")
        mx = int(args[i + 1])
        del args[i:i + 2]
    for u in args:
        print("=" * 100)
        print(u)
        if not allowed(u):
            print("[robots.txt 가 막음 — 다른 원문을 고르세요]")
            continue
        try:
            r = S.get(u, timeout=30)
        except Exception as e:                                  # noqa: BLE001
            print("[못 받음]", e)
            continue
        ct = r.headers.get("content-type", "")
        if "pdf" in ct or u.lower().endswith(".pdf"):
            print("[PDF — 이 도우미로는 못 읽음]")
            continue
        if r.status_code >= 400:
            print("[HTTP", r.status_code, "]")
            continue
        t = text_of(r.text)
        if len(t) < 400:
            print("[본문이 거의 없음 — 유료벽이거나 스크립트로 그리는 페이지일 수 있음]")
        print(t[:mx])


if __name__ == "__main__":
    main()
