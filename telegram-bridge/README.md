# telegram-bridge (Phase 0-5)

텔레그램 롱 폴링 단일 프로세스. 작업 지시 → Orca 살바엔 handoff, 링크 → SQLite(WAL) 원문 저장, Orca 항목 변화 → 텔레그램 알림.
야간 분류(Ollama `gemma4:12b`, 03:00~05:00)와 옵시디언 `vault\Links` 내보내기: `python -m tgbridge.nightly --config config.json [--dry-run]`. 상시 실행 설치는 `INSTALL.md`(아직 등록 안 함).

- 설정: `config.example.json`을 복사해 실제 ID를 넣음. 허가 목록이 비면 시작 거부. 토큰은 설정에 넣지 않음(넣으면 거부).
- 토큰: Windows 자격 증명 관리자 Generic 항목 `orca-telegram-bridge`(대상 이름은 `credential_target`). 등록: `cmdkey /generic:orca-telegram-bridge /user:bot /pass` (입력 프롬프트, 화면에 안 남음).
- 실행: `python -m tgbridge --config config.json`
- 테스트: `python -m unittest discover -s tests -t . -v`
