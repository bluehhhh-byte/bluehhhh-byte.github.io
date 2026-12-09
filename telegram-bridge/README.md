# telegram-bridge (Phase 0-5)

텔레그램 롱 폴링 단일 프로세스. 작업 지시 → Orca 살바엔 handoff, 링크 → SQLite(WAL) 원문 저장, Orca 항목 변화 → 텔레그램 알림.
야간 분류(Ollama `gemma4:12b`, 03:00~05:00)와 옵시디언 `vault\Links` 내보내기: `python -m tgbridge.nightly --config config.json [--dry-run]`. 상시 실행 설치는 `INSTALL.md`(아직 등록 안 함).

- 설정: `config.example.json`을 복사해 실제 ID를 넣음. 허가 목록이 비면 시작 거부. 토큰은 설정에 넣지 않음(넣으면 거부).
- 토큰: Windows 자격 증명 관리자 Generic 항목 `orca-telegram-bridge`(대상 이름은 `credential_target`). 등록: `cmdkey /generic:orca-telegram-bridge /user:bot /pass` (입력 프롬프트, 화면에 안 남음).
- 실행: `python -m tgbridge --config config.json`
- 테스트: `python -m unittest discover -s tests -t . -v`

## 피클 우편함 연동 (2단계)
- 편지 도착 알림: `scripts/check-mailbox.ps1`이 `to-claude/` 새 편지를 찾으면 살바엔 Orca 메일과 함께 `python -m tgbridge.pickle_notify`로 텔레그램 알림을 outbox에 넣는다(사장님 개인 대화 `command_chat_id`, 제목·보낸 쪽·파일명만). 실제 발송은 상시 실행 중인 브리지가 한다.
- 사장님 답 전달: 개인 대화에서 `피클에게 전해 <내용>`(또는 `피클한테 전해줘 …`) → `to-pickle/<날짜>-from-owner-tg<메시지ID>.md`를 `gh api` PUT으로 만든다. 승인 단계 없음. 살바엔에게는 넘기지 않는다.
  - 토큰·키·비밀번호로 보이는 내용이 있으면 저장·전송하지 않고 종류만 알린다.
  - 전달 기록은 `bridge.db`의 `pickle_relays`(메시지마다 한 줄, 중복 무시). 저장소에 같은 파일이 이미 있으면 보낸 것으로 친다. 저장소 장애 시 대기열에 남았다가 다시 보낸다.
- 설정(선택): `pickle_repo`(기본 `bluehhhh-byte/pickle-claude-bridge`), `gh_cmd`(기본 `gh`). gh 로그인 계정에 이 저장소 쓰기 권한이 필요하다.

## Slack #보관소 링크 저장

`python -m tgbridge.slack_links --db <links.db>` 는 Slack `#보관소` 채널 메시지의 URL과 원문을
텔레그램과 같은 `links` 표에 저장하고(`source='slack'`, 분류 안 함), 같은 URL은 한 번만 저장하며,
결과를 그 메시지 스레드에 회신한다. `orca slack` 을 쓰므로 Orca 봇의 채팅이나 자동 실행에서 돌려야 한다.
채널이 없거나 봇이 초대되지 않았으면 종료 코드 3과 함께 그 사실을 출력한다.
옵시디언 반영: `--db` 를 운영 DB(`C:\Users\psych\.orca\bots\bot\telegram-bridge\bridge.db`, config의 `db_path`)로 주면
텔레그램 링크와 똑같이 밤 작업(`TelegramBridge-Nightly`, 03:00–05:00 분류 후 내보내기)이 노트를 만든다. Slack 링크(source=slack)는 `vault\Seo\<id>-<제목>.md`, 텔레그램 링크는 그대로 `vault\Links`.
임시 DB를 쓰면 노트가 생기지 않는다.

SNS 링크: x.com·twitter.com → `https://x.com/...`, threads.net/threads.com → `https://www.threads.com/...`,
instagram.com → `https://www.instagram.com/...`(틱톡·페이스북도 같은 방식)로 정규화하고 쿼리(공유·추적 값)를 지워서 저장하므로,
다른 주소로 올린 같은 글도 한 번만 저장된다. 야간 분류가 링크마다 학습용 요약(`summary`)을 만들고, Slack 노트(`vault\Seo`)에는
요약·원문 링크·원문 텍스트가 들어간다. 인스타그램처럼 로그인 벽 때문에 본문을 못 가져오면 우회하지 않고 URL과 올린 글만으로 요약한다.
