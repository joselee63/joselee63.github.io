# 예약 작업: 데일리 매크로 (매일 아침, 주말 포함)

1. `C:\Users\nankb\OneDrive\문서\Claude_Code\kr-sector-charts\tools\macro\prompts\daily.md` 를 Read 하고 그대로 따릅니다.
2. 오늘 날짜(한국 시각)로 씁니다. 같은 날짜 report.json 이 이미 있고 macro/reports/<오늘>.json 도 있으면 이미 올린 것이므로 "이미 게시됨"이라고 답하고 끝냅니다.
3. collect.py 가 숫자를 하나도 못 받으면(인터넷 문제 등) 5분 뒤 한 번만 다시 시도하고, 그래도 안 되면 이유를 답하고 끝냅니다.
4. publish.py 가 git push 에 실패하면 `git -C <kr-sector-charts> pull --rebase --autostash origin main` 뒤 한 번 더 `publish.py` 를 실행합니다. 그래도 안 되면 이유를 답합니다.
5. kr-sector-charts 의 다른 파일은 건드리지 않습니다(이 저장소는 다른 작업도 같이 씀). commit 은 publish.py 가 macro/ 만 합니다.
