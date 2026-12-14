# telegram-bridge 상시 실행 설치 (Phase 5)

**아직 등록하지 않았습니다.** 아래 등록은 사장님 승인 뒤에만 합니다.

## 작업 스케줄러 항목 (등록 스크립트만 준비됨)

| 이름 | 실행 | 시점 | 비고 |
|---|---|---|---|
| TelegramBridge | `python -m tgbridge --config config.json` | 로그온 시 | 실패하면 1분 간격 3회 재시작, 시간 제한 없음 |
| TelegramBridge-Nightly | `python -m tgbridge.nightly --config config.json` | 매일 03:05 | 분류(03:00~05:00에만 실행, 코드가 시간 검사) 뒤 옵시디언 내보내기. 110분 제한 |
| TelegramBridge-Backup | `scripts\backup-db.ps1` | 매일 05:30 | DB 백업 14개 보관, 30일 지난 로테이션 로그 삭제 |

1. 확인(드라이런, 기본값): `powershell -ExecutionPolicy Bypass -File scripts\install-tasks.ps1 -DryRun`
2. 등록(승인 뒤): `powershell -ExecutionPolicy Bypass -File scripts\install-tasks.ps1 -Apply -Python "<python.exe 실제 경로>"`
   - `-Task Bridge|Nightly|Backup`으로 하나씩 등록할 수 있습니다.
   - `python`이 `WindowsApps\python.exe`(스토어 별칭)로 잡히면 작업 스케줄러에서 실패할 수 있으니 실제 설치 경로를 `-Python`으로 주세요.
3. 해제: `Unregister-ScheduledTask -TaskName TelegramBridge -Confirm:$false` (다른 두 이름도 같음)

컴퓨터가 03:00~05:00에 꺼져 있으면 그날 분류는 건너뜁니다(밀린 실행을 낮에 하지 않음, `StartWhenAvailable` 끔).

## 로그
- 데몬 `bridge.log`, 야간 `nightly.log`. 각 프로세스가 5MB마다 돌려 5개(`*.log.1`~`.5`)까지 남깁니다.
- `scripts\rotate-logs.ps1 [-DryRun]`: 30일 지난 `*.log.N`을 지웁니다. 쓰는 중인 `*.log`는 건드리지 않습니다.
- 로그에는 토큰이 마스킹되고, 메시지 본문은 남기지 않습니다.

## DB 백업
- `scripts\backup-db.ps1 [-DryRun]`: SQLite 온라인 백업 API로 `backups\bridge-YYYYMMDD-HHmmss.db`를 만듭니다(WAL 중에도 일관됨).
- **백업 파일에는 텔레그램에 올린 원문 URL과 메시지 원문이 그대로 들어 있습니다.** 이 컴퓨터 밖(클라우드 동기화 폴더, 메일 등)으로 옮기지 마세요. 토큰은 DB에 없습니다.

## 야간 분류 동작 요약
- 대상: `classification_status`가 pending 또는 failed이고 시도 3회 미만, 한 번에 30건, 최대 15분(05:00을 넘기지 않음).
- 대상이 0건이면 모델을 로드하지 않습니다. 있으면 `gemma4:12b`를 로드하고, 끝나면 정상이든 오류든 `keep_alive: 0`으로 내린 뒤 `ollama ps`로 확인합니다.
- 결과(완료/실패 건수)는 outbox에 넣고, 데몬이 개인 대화로 보냅니다.
- 내보내기: `vault\Links\<id>-<짧은 제목>.md`. frontmatter의 우리 키와 `<!-- auto:start -->`~`<!-- auto:end -->`만 바꾸고, 그 밖의 내용(사장님 메모, 직접 추가한 frontmatter 키)은 그대로 둡니다. 표시가 깨진 노트는 건드리지 않고 로그에 남깁니다.
