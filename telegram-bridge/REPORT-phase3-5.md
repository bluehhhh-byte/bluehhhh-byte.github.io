# 2차 구현 보고 (Phase 3~5), 2026-12-04

## 작업한 파일
- 새로: `tgbridge/fetch.py`(SSRF 방어 제목·설명 가져오기), `tgbridge/classify.py`(야간 배치), `tgbridge/export.py`(옵시디언), `tgbridge/nightly.py`(진입점), `tests/test_phase3.py`, `tests/test_phase4.py`, `scripts/install-tasks.ps1`, `scripts/backup-db.ps1`, `scripts/rotate-logs.ps1`, `INSTALL.md`, 이 보고서
- 고침: `tgbridge/db.py`(links에 attempts, last_error, kind, tags, title, description, classified_at, classified_model, exported_at, note_path 열 자동 추가), `tgbridge/logmask.py`(RotatingFileHandler 5MB×5), `config.json`·`config.example.json`(nightly_log_path, vault_links_dir 추가), `README.md`
- `2nd Brain\vault\Links\`: 아직 만들지 않음(실제 DB에 분류 완료 행이 없음). 첫 내보내기 때 이 폴더만 생깁니다.

## 테스트
- `python -m unittest discover -s tests -t .` → 55개 통과(1차 28 + 새 27).
- 확인한 것: 미분류 0건이면 로드 안 함, 03~05시 밖이면 실행 안 함, malformed·허용 안 된 종류/상태/태그 거부, 시도 3회 뒤 제외, 성공·로드 실패·예상 못 한 예외 모두 언로드, 30건·15분·05시 상한, SSRF(스킴, 사설/루프백/링크로컬/IPv4-mapped, 포트, userinfo, 리다이렉트 3회째 거부, 리다이렉트로 사설 IP, 256KB, 8초), 노트 특수문자·Markdown·마커 주입, 두 번 내보내도 노트 1개(제목 바뀌어도), 사용자 메모와 직접 넣은 frontmatter 키 보존, rename 실패 시 기존 노트 그대로·임시 파일 정리, 마커 깨진 노트는 건드리지 않음.
- 드라이런: `install-tasks.ps1 -DryRun`, `backup-db.ps1 -DryRun`(rotate-logs 포함), `python -m tgbridge.nightly --config config.json --dry-run` 모두 오류 없음. PowerShell 파서 오류 0.

## 실제 모델 샘플 (gemma4:12b, 임시 DB, 3건 43초)
| URL | 종류 | 태그 | 상태 |
|---|---|---|---|
| youtube.com/watch?v=kCc8FmEb1nY (메모: 카파시 GPT 강의) | 영상 | GPT, 강의, 인공지능 | 보기 전 |
| arxiv.org/abs/1706.03762 | 논문 | Transformer, Attention, Deep-Learning, NLP | 보기 전 |
| github.com/astral-sh/uv | 도구 | 파이썬, 패키지-관리자, uv, Rust, 개발-도구 | 보기 전 |
- 배치 뒤 `ollama ps` 비어 있음(언로드 확인). 알림 문구는 임시 DB outbox에만 들어갔고 텔레그램으로 보내지 않음.
- 이 샘플은 낮에 돌리려고 시간 검사를 끈 함수 호출로 했습니다. 실제 진입점(`nightly`)은 시간 검사를 끌 수 없습니다.
- 유튜브는 제목을 못 가져옴: 페이지 앞 256KB 안에 제목 태그가 없음. URL과 메모로 분류는 정상.

## 토큰 스캔
- 토큰 모양 정규식: telegram-bridge 전체(소스, 설정, 로그, 문서, DB) 0건.
- 실제 토큰 값(자격 증명 관리자에서 읽어 바이트 비교, 출력 안 함): telegram-bridge, docs/telegram, 작업용 임시 폴더 60개 파일 0건.

## 등록하지 않은 스케줄
- TelegramBridge(로그온 시 데몬), TelegramBridge-Nightly(매일 03:05), TelegramBridge-Backup(매일 05:30). 현재 등록된 것 0개.

## 사장님 확인이 필요한 것
1. 작업 스케줄러 등록 승인(`install-tasks.ps1 -Apply -Python <실제 경로>`). `python`이 스토어 별칭으로 잡혀 실제 경로를 줘야 할 수 있습니다.
2. 상태 동기화: 옵시디언에서 상태를 "봤음"으로 바꿔도 DB는 모릅니다. 지금은 재분류될 때만 노트를 다시 쓰므로 거의 덮어쓰지 않지만, 다시 쓰면 frontmatter `status`가 DB 값(보기 전)으로 돌아갑니다. 노트의 상태를 우선할지 정해 주세요(설계와 달라 구현하지 않음).
3. 백업에 원문 URL·메시지가 들어갑니다(INSTALL.md에 적음). 백업 폴더를 클라우드 동기화에서 빼 두세요.
