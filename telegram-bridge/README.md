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

## Slack #뉴스(민들레정원) 노트 저장
`python -m tgbridge.news_slack --config config.json` 은 `slack:T0CQUQKAYCS:C0CRPBLJZCG`(#뉴스)를 `orca slack read`로 읽어
`news_messages` 표에 (채널, Slack ts) 기준으로 한 번만 저장하고, 03:00–05:00 창에서 gemma4:12b로 요약·분류(AI/지역/정책/의료·방역/기타)한 뒤
`vault\News\<날짜>-<id>-<제목>.md` 로 내보낸다(frontmatter: source_url, slack_ref, channel, posted_at, summary, kind, tags, status, classified_at, classified_model). 모델은 일이 있을 때만 로드하고 끝나면 언로드하며, 다른 작업이 이미 모델을 쓰는 중이면 건너뛴다.
`orca slack` 때문에 Orca 봇 자동 실행으로 돌린다: 자동화 "민들레정원 #뉴스 야간 노트 저장 (03:40)"(매일 03:40, 03:05 야간 작업 뒤). 야간 작업(03:05)도 남은 미분류 건을 요약·내보내기만 한다.
창 밖 수동 시험은 `--ignore-window`, 읽기 없이 요약·내보내기만은 `--skip-read`.

## Slack 링크 즉시 요약 (항목 13)
`python -m tgbridge.slack_summary --config config.json --channel <slack:T…:C…> --channel-id <C…> --ts <메시지 ts>` 는 그 메시지(`orca slack read <ref>`)의 링크마다
기사 본문을 가져와(`tgbridge/article.py`, SSRF 방어는 fetch.py와 같음) 로컬 모델 gemma4:12b로 요약해 답글 텍스트를 출력한다.
대상 채널 3곳: #보관소(`slack:T0CR9DE9VAL:C0CQJ9E51GS`), 민들레정원 #뉴스(`slack:T0CQUQKAYCS:C0CRPBLJZCG`), Orca #뉴스(`slack:T0CR9DE9VAL:C0CPZLVF415`).
Orca 봇 자동화 3개("… 링크 즉시 요약", 이벤트 `slack.message` + 글에 `http` 포함)가 글이 올라오면 이 명령을 돌리고, 출력을 최종 답변으로 내면 Orca가 그 스레드에 게시한다(1분 안 목표). `--post`는 스레드 밖(수동)에서 `orca slack post`로 직접 올릴 때.
- 본문을 못 가져오면(접근 차단 403, 로그인 벽, 본문 200자 미만, HTML 아님 등) 요약하지 않고 사유를 답한다.
- 같은 링크는 한 번만(`bridge_state` 키 `slack_sum_url:*`, 채널 무관), 같은 메시지도 한 번만(`slack_sum_msg:*`, 처리 중 선점 10분).
- 봇 자신의 글·입장/퇴장 알림은 건너뜀. 한 글에 링크 3개까지.
- 야간 분류와 충돌 방지: 03:00–05:00에는 모델을 쓰지 않고 "미룹니다"라고 답하며(표시 안 함, 나중에 다시 올리면 처리), `ollama ps`에 모델이 떠 있으면 30초 기다린 뒤 미룬다. 쓴 뒤에는 언로드하고 `ollama ps`로 확인한다.
- 시험 전용 `--include-bot`(봇 글도 처리), `--from-file`(메시지 JSON).

### 요약 모델: llama.cpp CUDA 서버 (Ollama 대신)
이 PC의 Ollama 0.40.21은 RTX 5060 Ti를 못 써서 gemma4가 CPU로 돌아 4분 넘게 걸린다. 링크 즉시 요약(`slack_summary`)만 llama.cpp b13132 CUDA 서버를 쓴다(`tgbridge/llama_server.py`):
실행파일 `C:\Users\psych\.orca\bots\bot\tools\llamacpp\llama-server.exe`, 모델은 Ollama의 gemma4:12b GGUF 파일(`~\.ollama\models\blobs\sha256-bb72…`), 포트 8089, `-ngl 99 -c 8192`, `/v1/chat/completions` + `enable_thinking=false`.
요약할 때만 서버를 띄우고(약 25초) 끝나면 프로세스를 종료해 언로드한다. 잠금 파일 `tools\llamacpp\server.lock`으로 동시 실행을 막고, 이미 쓰는 중이면 30초 기다린 뒤 "미룹니다"라고 답한다. 서버를 못 띄우면 사유를 답글로 남긴다.
야간 분류(03:05)와 민들레정원 저장(03:40)은 아직 Ollama를 쓴다(느림, 건드리지 않음).
