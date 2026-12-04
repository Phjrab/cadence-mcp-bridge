# Claude 연결 작업 목록

2026-12-04 작성. 나중에 Claude에게 "`docs/handoff/CLAUDE_CONNECTION_TASKS.md`의 작업 C-01부터 진행해줘"라고 요청하면 바로 이어서 할 수 있도록 정리한 목록이다. 이 문서는 계획이며, 실행 승인이나 자원 배정이 아니다. 실제 VM 실행, 설계 쓰기, 예산 사용은 지금까지와 같이 그때마다 사용자의 승인을 받는다.

## 현재 상태 (근거 문서)

- 서버는 Windows 호스트에서 로컬 stdio MCP로 실행된다(`python -m cadence_mcp_bridge`, `serve-operator`). 클라이언트 종류는 도구 실행, 예산, 재실행 판단에 관여하지 않는다. [ARCHITECTURE](../ARCHITECTURE.md) "MCP client boundary"
- `operator-setup export-client --format claude-desktop`가 이미 있다. 내부적으로는 MCP JSON 직렬화와 같다.
- 2026-10-06에 Claude Desktop의 Code 탭에서 읽기 도구만 직접 호출해 검증했다. 채팅 화면, 새 작업 수명주기, 전체 스키마, 종료 처리는 미검증이다. 상태는 **`CLAUDE_REAL_CLIENT_UNVERIFIED`**다. [CLIENT_COMPATIBILITY_V1](../CLIENT_COMPATIBILITY_V1.md)
- Codex 쪽 설정과 검증 방법은 [CODEX_DESKTOP](../CODEX_DESKTOP.md)에 있다. 소스에 등록된 도구 정의는 100개가 넘고(2026-12-04 `main` 기준 `@server.tool` 119곳), 실제 노출 수는 실행 모드와 컨텍스트에 따라 다르다. 레이아웃 도구 6개는 개발 컨텍스트에서만 실행된다. [LAYOUT_MCP_CLI](../LAYOUT_MCP_CLI.md)

## 지켜야 할 경계 (모든 작업 공통)

- Codex와 Claude는 **같은 분석·스윕 저널과 같은 자원 원장**을 쓴다. Claude용으로 원장을 새로 만들거나, 옮기거나, 초기화하지 않는다.
- 두 클라이언트를 동시에 같은 저널에 연결해 쓰기 작업을 하지 않는다. 과거에 동시 읽기에서 공유 잠금 실패가 3건 기록됐다. 동시 사용 정책은 C-07에서 정한다.
- 원격 MCP(claude.ai 커스텀 커넥터, HTTP 노출)는 만들지 않는다. SSH 자격 증명과 VM 접근은 사용자 PC 밖으로 나가지 않는다.
- 셸, SSH, SKILL, OCEAN을 임의로 실행하는 도구를 추가하지 않는다. PDK 내용, 라이선스 값, 원시 파형은 커밋하지 않는다. [SECURITY](../SECURITY.md)
- 이 저장소는 공개 저장소다. 실험 회로 이름과 결과는 비공개 실험 저장소에 둔다.

## 작업 목록

| ID | 작업 | 완료 기준 | 필요한 사용자 조치 |
|---|---|---|---|
| C-01 | **연결 방식 결정.** Claude Desktop(채팅/Code 탭), Claude Code CLI, Desktop 앱에 연결된 claude.ai 클라우드 세션(로컬 MCP 프록시) 중 무엇을 쓸지 정한다. 권장은 Claude Desktop에 등록하는 것이다. 클라우드 세션은 Desktop에 등록된 로컬 서버를 프록시로 쓰므로 같은 등록 하나로 해결되는지 확인한다. | 선택과 이유를 이 문서 하단 기록에 남김 | 사용할 앱 선택 |
| C-02 | **설정 내보내기.** 현재 Codex가 쓰는 runtime settings와 context에서 `cadence-mcp-bridge operator-setup export-client --settings … --context … --output claude-fragment.json --format claude-desktop`을 실행한다. Codex 설정과 같은 Python 경로, settings, context, 저널 경로를 가리키는지 비교한다. | 두 설정의 실행 파일, 인자, 환경변수 차이가 "클라이언트 형식"뿐임을 표로 확인 | 없음(로컬) |
| C-03 | **Claude Desktop에 등록.** `%APPDATA%\Claude\claude_desktop_config.json`을 백업한 뒤 `mcpServers`에 한 항목만 원자적으로 추가한다. 같은 내용으로 다시 실행해도 변경이 없어야 한다. Codex의 `install-codex-mcp.ps1`과 같은 방식의 스크립트(`scripts/install-claude-mcp.ps1`, `-WhatIf`/`-Confirm`)를 만든다. | 스크립트 테스트(백업, 멱등, 중복 없음), 앱 재시작 후 서버 연결 확인 | 앱 재시작 |
| C-04 | **도구 목록과 스키마 호환성.** Claude 앱이 실제로 노출하는 도구 이름을 읽어 검토된 목록과 비교한다. 도구 수가 많아 앱에서 잘리거나, 일부 스키마(예: `$ref`, `oneOf`, 큰 `request` 객체)를 거부하는지 확인한다. 문제가 있으면 클라이언트별 분기 대신 서버 공통 스키마를 고친다. | 노출 이름 = 검토 목록, 거부된 스키마 0 | 없음 |
| C-05 | **승인 정책.** Codex는 설정 파일의 `approval_mode`로 쓰기 도구에 확인을 요구한다. Claude Desktop은 앱 안에서 도구별 허용을 관리하므로, 읽기 도구만 "항상 허용"하고 제출·취소·설계 쓰기·`cadence_layout_apply`는 매번 확인하도록 안내문을 만든다. 쓰기 도구 목록은 서버의 read-only annotation에서 자동으로 생성한다. | 쓰기 도구 목록 문서와 annotation 일치 테스트 | 앱에서 허용 설정 |
| C-06 | **시간 제한.** Codex는 시작 20초, 호출당 180초다. Claude 앱의 MCP 호출 제한 시간을 실제로 측정하고, 긴 작업이 제출→상태 조회→결과 패턴을 지키는지 확인한다. 한 번의 호출에서 끝까지 기다리는 도구가 있으면 제한 시간 안에 반환하도록 고친다. | 측정값 기록, 제한 초과 도구 0 | 없음 |
| C-07 | **동시 사용 정책.** Codex와 Claude가 같은 저널을 쓸 때 쓰기 작업은 한 클라이언트만 하도록 정한다. 서버 쪽 잠금으로 강제할지, 운영 규칙으로 둘지 결정하고 테스트한다. | 두 클라이언트 동시 접속 시 쓰기 충돌이 실패로 닫히는 테스트 | 정책 선택 |
| C-08 | **읽기 검증(채팅 화면).** 2026-10-06 Code 탭 검증을 채팅 화면에서 반복한다. health, 설계 목록, 기존 결과 읽기, 측정 도구, 앱 재시작 후 같은 결과 재조회. | 보고서 `docs/validation/claude-desktop/<시각>/REPORT.md` | 앱 사용 |
| C-09 | **작업 수명주기 검증.** 승인된 고정 프로파일 하나를 Claude에서 제출하고, 상태 조회, 결과 회수, 같은 ID 재요청(추가 실행 0), 앱 재시작 후 재조회까지 확인한다. Codex의 [수명주기 검증](../CLIENT_LIFECYCLE_QUAL_01.md)과 같은 판정을 쓴다. | 새 실행 1회, 재실행 0회, 원장 증가가 승인 범위 안 | 실행 1회 승인 |
| C-10 | **레이아웃 도구 읽기.** `cadence_layout_inspect`를 Claude에서 호출해 Codex와 같은 결과가 나오는지 확인한다. 쓰기(`apply`)는 [레이아웃 인계서](LAYOUT_DESIGN_RULES_HANDOFF.md)의 단계가 준비된 뒤에 한다. | inspect 결과 해시가 Codex 결과와 같음 | 없음 |
| C-11 | **Claude용 저장소 안내.** Claude Code는 `CLAUDE.md`를 읽는다. 루트에 짧은 `CLAUDE.md`를 두고 "`AGENTS.md`와 그 안의 권한 문서를 먼저 읽을 것"만 적는다. 규칙을 복사하지 않는다(두 벌이 되면 어긋난다). 비공개 실험 저장소에도 같은 방식으로 둔다. | 두 저장소에 `CLAUDE.md` | 없음 |
| C-12 | **상태 갱신.** 위 검증이 끝나면 `CLAUDE_REAL_CLIENT_UNVERIFIED`를 검증한 범위만큼 좁혀서 [CLIENT_COMPATIBILITY_V1](../CLIENT_COMPATIBILITY_V1.md)에 날짜와 함께 기록한다. 검증하지 않은 범위는 미검증으로 남긴다. | 문서 갱신, 기존 기록 보존 | 없음 |

## 순서

C-01 → C-02 → C-03 → C-04 → C-05/C-06/C-07(병렬) → C-08 → C-09 → C-10 → C-11 → C-12.
C-01~C-07은 VM 실행이 필요 없다. C-09만 새 Spectre 실행 1회가 필요하다.

## 기록

| 날짜 | ID | 결과 | 근거 |
|---|---|---|---|
| | | | |
