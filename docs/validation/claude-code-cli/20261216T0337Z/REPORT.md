# Claude Code CLI 검증 보고서 (2026-12-16)

대상은 Windows 호스트의 Claude Code CLI 2.1.347(네이티브 설치)과 로컬 stdio로 실행한 bridge 1.0.0 `serve`다. 기준은 Codex 사용자 설정의 `cadence-mcp-bridge` 항목이다. 개인 경로, 호스트 정보, 환경변수 값, 산출물 내용은 이 보고서에 적지 않는다. 해시는 도구 응답 본문 SHA-256의 앞 16자리다.

## 경계

- 원격 MCP, HTTP 노출, claude.ai 커스텀 커넥터, Claude Desktop 등록은 만들지 않았다.
- 저널과 자원 원장은 Codex 설정과 같은 것을 썼고, 새로 만들거나 옮기거나 초기화하지 않았다.
- 검증하는 동안 Codex는 닫혀 있었다.
- 셸, SSH, SKILL, OCEAN 실행 도구는 추가하지 않았다. 레이아웃 쓰기도 하지 않았다.

## C-02 등록

- `claude mcp add -s local cadence-mcp-bridge --env …(15개) -- <python> -m cadence_mcp_bridge serve`로 등록했다. 값은 Codex 항목에서 그대로 읽었다.
- 저장된 항목의 command, args, env를 Codex 항목과 프로그램으로 대조했고 모두 같다. user 범위와 다른 프로젝트에는 항목이 없다.
- `claude mcp list`와 `claude mcp get`은 Connected, 범위는 "Local config"로 나왔다.
- 같은 등록을 다시 실행하면 `already exists in local config`로 거부된다(종료 코드 1). 중복은 생기지 않는다.
- `operator-setup export-client`는 bridge 1.0.0에 없다. 1.0.0의 `client-config --format mcp-json`은 사용 가능한 환경 프로필로 `onboarding_contract_invalid`를 반환했다. 이 명령은 성공해도 Codex 값이 아니라 패키지 기본값을 내보낸다.
- Codex 항목에는 `cwd`가 있지만 Claude Code에는 해당 필드가 없다. 같은 체크아웃 폴더에서 CLI를 실행해 작업 디렉터리를 맞췄다.

## C-04 도구 목록

- 85개 이름이 그대로 보였다. 이름이 바뀌거나 빠진 도구는 없고, 형식이 잘못된 이름도 없다.
- Codex의 `enabled_tools` 26개는 모두 포함된다. Claude Code는 서버별 도구 필터가 없어 나머지 59개도 노출된다.
- 스키마가 거부된 도구는 없다. `$ref`와 `anyOf`를 쓰는 `cadence_submit_profile`도 정상 호출됐다.
- MCP 도구는 지연 로드된다. 모델이 도구 검색으로 불러온 뒤 호출한다. headless 시작 이벤트 시점에는 서버가 `pending`으로 보고된다.

## C-05 승인

- 사용자 설정의 `permissions.allow`에 Codex 읽기 도구 26개를, `permissions.ask`에 submit·prepare·cancel·execute 도구 17개를 넣었다.
- headless에서 `cadence_cancel_job`(존재하지 않는 ID)을 호출하게 하자, 실행 없이 permission denial로 기록됐다.
- `--allowedTools`로 `cadence_submit_profile`을 지정해도 `ask` 규칙이 우선해 거부됐다.
- 대화형 세션에서는 `cadence_submit_profile` 확인 창이 떴고, 사용자 승인 뒤 실행됐다.
- 쓰기 도구 목록을 서버 read-only annotation에서 자동으로 만들고 일치를 확인하는 테스트는 아직 없다.

## C-06 시간

| 항목 | 값 |
|---|---|
| `claude mcp list`(서버 시작과 상태 확인 포함) | 7.5초 |
| 읽기 1차 실행(9턴) | 47.7초 |
| 읽기 2차 실행(13턴) | 21.6초 |
| C-09 제출에서 succeeded까지(서버 기록) | 약 1초 |

- Claude Code 기본값: `MCP_TIMEOUT` 30초, `MCP_TOOL_TIMEOUT`은 설정하지 않으면 약 28시간. Codex는 시작 20초, 호출 180초다.
- 서버는 원격 작업당 SSH 120초로 끊는다. 최대 300초 폴링 루프는 CLI 검증 경로에만 있고 MCP 도구에는 없다.
- 장시간 작업은 MCP 도구에서 제출→상태→결과로 나뉜다. Codex와 같은 상한이 필요하면 Claude Code 실행 환경에 `MCP_TOOL_TIMEOUT=180000`을 지정한다.

## C-07 동시 사용

운영 규칙은 "같은 저널에 쓰기 작업은 한 클라이언트만"이다. 이번 검증은 Codex를 닫은 상태에서 했다. 서버 쪽 잠금으로 강제하는 방법과 두 클라이언트 동시 접속 충돌 테스트는 하지 않았다.

## C-08 읽기

| 도구 | 1차 | 새 CLI 프로세스 후 | 해시 |
|---|---|---|---|
| cadence_runtime_info_v2 | ok | ok | eb164bbdcd5fd5d2 (같음) |
| cadence_health | ok | ok | 24cefb03f2cc7732 (같음) |
| cadence_list_designs | ok | ok | 69f1c1d658e6ad3b (같음) |
| cadence_list_analyses | ok(등록 분석 0) | ok | df90605c4a4a7cb9 (같음) |
| cadence_measurement_catalog | ok | ok | c008e3ee68c400d2 (같음) |
| cadence_storage_summary | remote_failure(exit 69) | — | — |
| cadence_list_measurements, design_pdk_status, describe_design, amplifier_specification_catalog | — | ok | — |
| cadence_list_storage_artifacts | — | 요청 객체 필요로 거부(서버 검증) | — |

- `cadence_health`는 Codex 허용 목록에 없다. 이 실행에서만 명시적으로 허용했다.
- 분석 저널에는 등록된 분석과 측정이 없다.

### 기존 스윕 결과

읽기 도구에는 스윕 목록이 없다. 그래서 스윕 저널을 읽기 전용으로 열어 ID 2개만 꺼냈다. 값은 읽지 않았다.

| 도구 | Claude Code 1차 | 새 CLI 프로세스 후 | MCP SDK 직접 호출 |
|---|---|---|---|
| cadence_amplifier_sweep_status (2건) | ok, SUCCEEDED | 같음 (e15ca75d2b91ab98, 333c8df4e60f9302) | — |
| cadence_amplifier_sweep_result (2건) | remote_failure | 같음 (9915812539e930c4) | 같은 오류, 같은 해시 |
| cadence_storage_summary | remote_failure, exit 69 | — | 같은 오류, 같은 해시 (efd1a9f0739c4084) |

- 기존 스윕의 상태 읽기와 재시작 후 같은 결과는 통과했다.
- 결과 본문 읽기와 storage summary는 클라이언트 없이 SDK로 호출해도 같은 응답으로 거부된다. Claude Code 문제가 아니라 서버·VM 쪽 상태이고, 원인은 조사하지 않았다.
- Codex는 2026-10-07에 같은 설정으로 두 읽기에 성공했다. 그 뒤 원격 상태가 바뀐 것으로 보인다.

## C-09 작업 수명주기

사용자가 승인한 1회 실행이다. 프로파일은 `fixture-rc-transient`, corner는 `nominal`, 변수는 검토된 기본값이다.

| 단계 | 결과 | 해시 |
|---|---|---|
| 첫 제출(빈 변수) | `invalid_input`, 작업 생성 없음 | 864cc658bb631eb0 |
| 제출 | queued, job `8c5aabea-4c19-4945-9255-f53a3703e4e4` | 94bd972c860c5f2d |
| 상태 | succeeded, Spectre 오류 0·경고 0·notice 1 | 09f23416c957a5e0 |
| 결과 | succeeded, exit 0, 산출물 6개 | dcab124a65651070 |
| 같은 ID 재조회(상태·결과) | 같음, 새 작업 없음 | 09f23416c957a5e0 / dcab124a65651070 |
| 새 CLI 프로세스 후 재조회 | 같음 | 09f23416c957a5e0 / dcab124a65651070 |

- 새 실행은 1회다. 재조회로 인한 추가 실행은 0회다.
- 이 도구에는 멱등 키가 없다. 같은 요청을 다시 제출하면 새 작업이 된다. 그래서 "같은 ID 재요청"은 같은 job ID로 상태와 결과를 다시 읽는 것으로 판정했다.
- 관찰된 이상 두 가지가 있다. 상태 응답의 `submitted_at`이 null이다(제출 응답에는 값이 있음). 산출물 메타데이터의 `sha256`도 null이다.
- 공유 자원 원장의 증가량은 이번에 조회하지 않았다.

## C-10 레이아웃

미검증이다. bridge 1.0.0에는 `cadence_layout_inspect`가 없다. Codex의 남은 항목 중에도 이 도구를 허용한 것이 없어 비교할 결과가 없다.

## 미검증으로 남긴 것

- 기존 스윕 결과 본문 읽기와 `cadence_storage_summary` (서버·VM 쪽 거부, SDK로도 재현)
- 레이아웃 읽기
- `serve-operator` 경로와 `export-client`
- 취소와 장애 수명주기
- 정상 종료(EOF)
- 원장 증가량
- 서버 쪽 동시 사용 강제
- Claude Desktop 채팅 화면과 Desktop 등록
