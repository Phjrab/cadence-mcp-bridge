# 연구용 회로 작성 및 검증

## 검증 가능한 synthetic 예제

`inverter.synthetic.json`은 `ResearchCircuit` 형식의 필드 완비 합성 사례입니다. `TestPdk`, 두 MOS, D/G/S/B, DUT와 testbench, 심볼, 펄스 입력, DC 분석, gm 관측을 담아 Python validator에 전달할 수 있습니다. GPDK090이나 논문 회로의 셀·CDF·전기적 근거는 제공하지 않습니다. 이 파일은 design registry 문서와 다른 구조라서 `design validate --registry` 입력으로 사용하지 않습니다.

저장소 루트에서 현재 checkout의 validator를 호출하는 로컬 예시는 다음과 같습니다. 이 검사는 회로 문서 구조만 확인하며 cellview를 만들거나 native registration 또는 실행 권한을 생성하지 않습니다.

```powershell
uv run --locked python -c "from pathlib import Path; from cadence_mcp_bridge.research_circuit import ResearchCircuit, validate_research_circuit; p=Path('docs/examples/research/inverter.synthetic.json'); d=validate_research_circuit(ResearchCircuit.model_validate_json(p.read_text(encoding='utf-8'))); print(d.binding.design_id, len(d.circuits), d.source.reference)"
```

실제 회로는 합성 예제를 등록에 재사용하지 않습니다. 허용된 경로로 작업용 회로를 만들고 저장·독립 재오픈·단자/CDF·Spectre Netlist를 확인한 뒤, 운영자 context의 `native-registration schema`, `reader-schema`, `observe`, `assemble` 절차로 등록합니다. 설명용 design registry와 실행 등록은 별개입니다. [운영자 설정](../../POST_01_OPERATOR_SETUP.md)

## 설치 MCP에서 시작하는 순서

연결한 stdio 클라이언트에서 `tools/list`로 도구를 확인합니다. 아래는 각 `tools/call`의 도구 이름과 인수 조합입니다. `definition`에는 예제 파일을 파싱한 JSON 객체를 사용합니다. `output_library`에는 계획할 새 작업용 라이브러리 이름을 넣습니다.

```text
cadence_validate_research_circuit({"request": {"definition": definition}})
cadence_plan_research_mos_block({"request": {
  "definition": definition, "expected_binding": definition.binding,
  "expected_definition_sha256": validation.definition_sha256, "output_library": output_library
}})
```

계획 뒤에는 담당자가 지원되는 Cadence 생성 경로에서 작업 사본을 저장하고, 독립 재오픈 및 실제 Netlist를 확인합니다. `cadence_verify_research_mos_block`으로 계획과 추출 증거를 대조한 뒤 해당 revision과 DC·AC·TRAN reader를 등록합니다. 아래 기호는 이 등록과 기존 실행 범위에서 얻습니다. `values`는 분석에 등록된 모든 명시 변수를 담고, `bytes`는 해당 작업의 등록된 결과 예약량입니다.

```text
request = {"schema_version": 1, "design_id": design_id, "analysis_id": analysis_id,
           "values": [{"logical_id": variable_id, "value": number_text, "unit": unit}],
           "result_reservation_bytes": bytes}
plan = cadence_plan_operation({"request": request})
key = {"operation_id": uuid, "expected_plan_sha256": plan.plan_sha256}
cadence_submit_operation({"submission": {"operation_id": uuid,
  "expected_plan_sha256": plan.plan_sha256, "request": request}})
cadence_operation_status({"request": key})
cadence_operation_result({"request": key})
```

작업마다 UUID와 계획 해시를 함께 보관합니다. 같은 결과를 확인할 때는 보관한 두 값으로 상태와 결과를 다시 조회합니다. 보존 AC에는 `cadence_research_ac_gain_result`, DC 공급전력에는 `cadence_research_supply_power_result`, TRAN 구간에는 `cadence_research_transient_result`를 사용합니다.

## 결과 조회와 Netlist 확인 예

등록된 DC operation에서 OP 읽기는 아래 입력만 받습니다. `device_op_catalog_path`와 `device_op_catalog_sha256`는 operator context에 함께 고정된 설정이며 요청에 경로나 파일 내용을 직접 전달하지 않습니다. 이 도구는 보존 결과를 읽기만 합니다.

```text
cadence_research_device_op_result({
  "request": {
    "registration_id": "DEVICE_OP_REGISTRATION_ID",
    "operation_id": "SUCCEEDED_DC_OPERATION_UUID",
    "expected_plan_sha256": "CANONICAL_PLAN_SHA256"
  }
})
```

Raw Spectre Netlist 파일은 MCP에 보내지 않습니다. 로컬 operator CLI에서 계획·파일 해시로 제한해 비교합니다.

```powershell
uv run cadence-mcp-bridge operator-candidates verify-research-raw-netlist `
  --plan PLAN.json --expected-plan-sha256 PLAN_SHA256 `
  --netlist DUT_NETLIST.scs NETLIST_FILE_SHA256 --output NEW_RESULT.json
```

MCP OP readback과 raw Netlist CLI 비교는 기존에 보존된 입력에 대한 국소 확인이며, 새 회로 생성·편집·시뮬레이션 권한을 부여하지 않습니다. 실제 등록, 분석 실행과 같은 operation ID의 결과 조회는 운영자 연결 설정과 승인 범위 안에서만 진행합니다. [운영자 연결 안내](../../POST_01_OPERATOR_SETUP.md)

## 새 테스트벤치를 등록할 때

Source9 형식의 인버터를 새 작업용 라이브러리에 생성할 때는 DUT와 테스트벤치를 한 번에 저장합니다. 별도 Cadence 프로세스에서 두 셀을 다시 열고, 그 테스트벤치의 전체 Spectre 입력을 생성합니다. 같은 작업 ID에 속한 세 단계의 기록과 실제 실행한 생성·재개방 스크립트를 보존합니다.

운영자 코드의 `verify_mos_block_handoff`는 선언·CDF로 스크립트를 재생성해 실행된 바이트와 대조합니다. 전체 Netlist에서 DUT의 포트 순서와 내부 소자, 최상위 DUT 연결, 전원·입력·부하를 확인합니다. 운영자는 이 결과와 `native-registration observe`의 관측값을 다음 명령에 전달합니다.

```powershell
cadence-mcp-bridge operator-candidates assemble-research-registration `
  --settings SETTINGS --context CONTEXT --request REQUEST.json REQUEST_FILE_SHA256 `
  --output NEW_REGISTRATION.json
```

`REQUEST.json`에는 스키마 버전 1, `expected_context_sha256`, `expected_handoff_sha256`, `identity_manifest_sha256`와 네 입력(`probe`, `observation`, `reader_definition`, `handoff`)의 `path`·`sha256` 쌍이 들어갑니다. 파일 해시는 실제 바이트 기준이고, `expected_handoff_sha256`은 검증된 handoff 객체의 정규화된 해시입니다. 등록 대상은 테스트벤치 셀과 해당 ADE 상태입니다. 라이브러리 전체, DUT 셀, 테스트벤치 셀의 지문을 구분해 보관합니다.

출력은 운영자가 검토할 등록 후보입니다. 이후 활성화된 대상과 권한을 갖춘 context에서 위의 MCP 계획·제출·조회 절차를 사용합니다.

## 버전별 구현과 검증 상태

| 기능 | 구현·MCP 연결 상태 | 검증 수준과 근거 | 관련 커밋/PR | 남은 입력 또는 작업 |
|---|---|---|---|---|
| 등록된 분석과 동일 ID 조회 | 개발용 stdio MCP에서 계획·제출·상태·결과 조회 | 설치본에서 합성 DC 실행 1회. 재제출·반복 조회·없는 결과 조회 후 추가 예약과 실행 0회 | `e548621` | 실제 연구 revision, 등록한 분석·reader 및 실행 범위 |
| 회로 정의·MOS 블록 | MCP에서 선언 검증·계획·증거 비교. 운영자 코드에서 DUT·심볼·테스트벤치를 생성하고 CLI에서 등록 후보 조립 | 실제 GPDK090 인버터의 세 뷰 저장, 별도 Cadence 프로세스의 배치·연결·속성 재조회, 전체 테스트벤치의 Spectre DC Netlist 생성 확인. 이전 사본의 NMOS 좌표 불일치도 독립 재조회에서 검출 | `9a8ac69`, [PR 172](https://github.com/Phjrab/cadence-mcp-bridge/pull/172) | 실제 생성 사례는 Source9 형식의 2 MOS·단일 finger 인버터. 새 분석 실행에는 해당 revision에 등록한 reader와 운영자 실행 권한 필요 |
| MOS 변경과 저장값 | MCP에서 등록된 변경을 계획하고 증거를 비교. 실제 자동 편집은 운영자가 대상과 범위를 고정한 Cadence 경로에서 실행 | 작업용 AMP에서 PM0의 폭·접합 관련 명시 속성 6개를 제거하고 저장. 독립 프로세스에서 재개방한 유효 W/FW는 120 nm, L은 1 µm, 모드는 Minimum. 전체 DC Netlist에서 기준 대비 PM0의 `w/as/ad/ps/pd`만 달라졌고 수동 변경 사본의 정규화된 입력과 일치 | `345aba3`, `4aab9ca`, `e548621`, [PR 172](https://github.com/Phjrab/cadence-mcp-bridge/pull/172) | 저장 시 Cadence가 도형 갱신 카운터를 변경해 최초 편집 요청의 상태는 `OUTCOME_UNKNOWN`으로 보존. 실제 저장값과 Netlist는 이후의 읽기 전용 관측으로 확인. 새 revision의 DC·AC 성능 측정과 범용 MCP 자동 편집은 별도 단계 |
| AC·DC·OP | MCP에서 복소 이득·unity 교차·부호 있는 공급전력·등록 소자 OP 조회 | 설치 합성 입력에서 교차와 DC 2 mW 확인. OP 예제에서 id −3 µA와 gm 누락 사유 반환. 기존 AMP Bias 두 값의 실제 DC/AC·CLI 비교는 이전 실측 | `65f1ffd`, `e548621`, [PR 171](https://github.com/Phjrab/cadence-mcp-bridge/pull/171) | 실제 OTA 관측 경로·소자 OP catalog·전류 방향. 위상여유는 별도의 검증된 loop-gain 조건 필요 |
| TRAN 구간 측정 | MCP에서 원래 저장된 표본으로 delay·slew·settling·평균 공급전력을 평가. CLI는 크기가 제한된 파일 출력 지원 | 설치된 reader의 합성 전류 포함 결과에서 평균 3 mW, 전류 없는 버전에서는 미평가 확인. 표시용 축소 파형은 정밀 지표에서 제외 | `4c153f8`, `5012914`, `e548621` | 실제 공급전류 selector·부호, 등록된 native reader와 해상도 확인 |
| 작업용 Layout | 기존 조회·fork·편집·저장·재개방·diff 도구 유지 | 이전 실제 Cadence 작업용 Layout에서 instance 이동, 도형·연결 pin 추가 후 재개방. 동일 ID 재호출 시 추가 실행 0회 | [PR 167](https://github.com/Phjrab/cadence-mcp-bridge/pull/167) | 연구 회로 Layout·DRC·LVS·PEX는 별도 단계 |
