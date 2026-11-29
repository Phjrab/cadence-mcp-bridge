# 프리레이아웃 탐색 실행

## 측정 피드백과 재개 경로 연습

```powershell
$example = @('prelayout', '--definition', 'docs/examples/prelayout/inverter-search.json',
             '--host-fixture', '--campaign-id', '316cab1e-89f6-480a-aeb3-eac1a43c29dc',
             '--journal', '.tmp/prelayout-fixture.sqlite')
python -m cadence_mcp_bridge @example init
python -m cadence_mcp_bridge @example advance
python -m cadence_mcp_bridge @example run
python -m cadence_mcp_bridge @example report
```

이 예제는 명시적인 합성 응답으로 DC 탈락, AC 평가, 다음 라운드 선택과 종료 조건을 시험합니다. 한 단계씩 확인하려면 `advance`, 실행 중인 작업을 자동으로 조회하며 계속 진행하려면 `run`을 사용합니다. `run`은 같은 작업을 1초부터 최대 30초 간격으로 조회하며 캠페인의 기한을 지킵니다. 실행 결과가 불명확하거나 추출 증거가 부족하면 원래 ID를 남깁니다. 별도 표준입출력 MCP 클라이언트는 동일 인자에 `serve`를 붙여 시작합니다. 제공 도구는 `cadence_prelayout_status`와 `cadence_prelayout_advance`입니다. 상태 조회에 직전 `revision`을 주면 변경 없는 응답을 짧게 받을 수 있습니다.

## 실제 회로 연결

운영 실행은 처음부터 `--retained`와 `--native-catalog FILE SHA256`을 지정해 별도 캠페인을 만듭니다. 운영 카탈로그는 같은 자원 영역, 저널, 실물 사본과 검증된 단계별 작업에 연결됩니다. `prepare-geometry`는 다음 후보와 `--native-registration FILE SHA256 --owned-child FILE SHA256`으로 편집 대상과 프로그램 지문을 계산합니다. 실제 다중 소자 편집에는 해당 사본을 소유한 단일 VM 작업자가 필요합니다.

카탈로그에 승인된 단계가 있으면 `run`이 해당 단계의 정확한 작업 ID와 입력을 대조해 저널에 등록하고 진행합니다. 수동 점검에는 `enroll`과 `advance`를 사용할 수 있습니다. 저널에 제출 기록이 있는 작업은 같은 ID로 조회합니다. 자료가 미도착이면 `status`와 `report`에서 해당 단계와 앞선 작업을 확인할 수 있습니다. DC·필수 동작점 검사를 통과한 후보에만 AC를 배정합니다. 새 측정에 사용하는 실제 조건과 운영 권한은 각 등록 작업에서 확인합니다.

새 편집 실행자가 등록된 환경에서는 카탈로그의 `geometry_writers`가 한 후보 사본의 모든 변경을 모아서 저장합니다. 저장 응답을 잃으면 같은 ID로 먼저 조회합니다. 저장이 확인됐고 독립 재개방이 시작되기 전에 중단된 경우에는 같은 인자의 `resume-geometry`가 원래 저장 영수증을 확인하고 이어갑니다. 기존 회로의 완결된 증거를 불러올 때는 `geometry` 항목을 사용합니다.

운영 준비 시 `native_runtime.bundle(..., prelayout_geometry=True)`로 별도 번들을 구성합니다. 새 기능을 선택한 번들만 `prelayout_geometry_v1` 요청을 받습니다. `prepare_geometry_approval_assets`는 지정된 운영 컨텍스트와 사본에 묶인 편집·재개방 프로그램을 만듭니다. 활성화, 유효기간, 사본의 원래 생성 영수증, 용량과 신원은 운영자 경로에서 확인합니다.

실행기가 실제 사용한 입력은 생성 시각과 작업용 셀 이름이 달라 진단용 넷리스트와 파일 지문이 달라질 수 있습니다. 이 경우 `AnalysisSlot.input_join`에 모델 경로 확인 기록, 정규화한 진단 파일, 실행 파일을 받을 로컬 경로를 지정합니다. 측정 전에는 등록된 모델 증거를, 측정 후에는 동일 작업의 원본 사용 입력과 모든 전기적 문장을 대조합니다. 원본이 아직 도착하지 않은 경우 같은 ID로 측정 결과를 다시 확인합니다.

- [소자 범위, 목표, 선택 기준](search-definitions.md)
- [응답 크기와 시간 측정 방법](retained-costs.md)
- [한 명령으로 후보 평가·재개](../../prelayout-workflow.md)
- [실행 전 가설 저장과 실측 후 판정](sizing-decisions.md)
- [원격 왕복과 실행 단계별 계측](operation-timing.md)
- [스케메틱 배치, 배선, 화면 영역과 검증](../../SCHEMATIC_READABILITY.md)
