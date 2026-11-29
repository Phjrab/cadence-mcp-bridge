# 후보를 실행하기 전에 남기는 설계 판단

새 캠페인은 라운드를 계획할 때 후보별 가설을 SQLite 저널에 한 번씩 저장한다. 작업 ID와 회로 사본을 배정하는 단계에서 부모 측정, 조건과 전체 편집 벡터를 대조한다. 재개하면 같은 카드와 결과를 읽는다. 아래 인버터는 두 소자의 합성 응답으로 이 경로를 확인하는 예제다.

```powershell
$case = @('prelayout', '--definition', 'docs/examples/prelayout/inverter-search.json',
          '--host-fixture', '--campaign-id', 'a02e98f1-ef3d-45ba-a8b7-a86f6b7c7a47',
          '--journal', '.tmp/inverter-hypotheses.sqlite')
python -m cadence_mcp_bridge @case init
python -m cadence_mcp_bridge @case advance
$before = python -m cadence_mcp_bridge @case hypothesis | ConvertFrom-Json
$before.hypothesis | ConvertTo-Json -Depth 12
python -m cadence_mcp_bridge @case run
$after = python -m cadence_mcp_bridge @case report | ConvertFrom-Json
$after.decisions[0].outcome | ConvertTo-Json -Depth 8
```

첫 번째 `advance`는 계획을 저장한다. `parent`에는 실측 출처와 원본 작업 ID가 들어간다. 합성 예제에서는 출처가 `host_fixture`로 표시된다. 각 `changes` 항목에는 독립 변수의 부호 있는 변화량과 배율, 허용 단계 전체, 연동 소자별 전후 치수와 OP 단위가 있다. 폭·길이는 nm, 배수·핑거 수는 개수다. `criteria`의 단위·목표·최소 유의 변화량은 회로 정의에서 온다. 등록된 DC/OP 한계를 벗어나면 AC를 생략한다. `meaningful_change`를 넘는 방향성은 설계 목표의 상대 판정 기준이며 제품의 합격 규격은 별도 입력한다.

결과의 `objective_verdict`는 **이번 우선 지표가 부모 대비 유의하게 개선됐는가**에 답한다. 메커니즘을 지지하는지는 별도 OP와 대조한다. `geometry_evidence_sha256`는 해당 캠페인의 성공한 기하 검증 단계가 제공한 원본의 참조다. 실제 저장·재개방 치수와 DC/AC 유효 입력은 등록된 native 경로의 해당 증거에서 확인한다. 합성 캠페인의 같은 필드에는 합성 참조가 들어간다. 전체 보고서의 `frontier`와 `planned`로 대안과 다음 선택을 확인한다.

등록된 native 캠페인에서 작업자에게 다음 카드 원본을 전달할 때는 같은 캠페인 인자에 `hypothesis`를 사용한다. 아래 명령은 파일의 SHA-256이 캠페인 저널과 일치할 때만 새 파일을 쓴다. 이 파일은 작업자 manifest의 `hypothesis` 참조다. 위의 인버터 예제를 실행하면 합성 출처가 유지되며 실제 실행 등록에서 이를 확인한다.

```powershell
python -m cadence_mcp_bridge @case hypothesis | python -c "import sys,json,hashlib; x=json.load(sys.stdin); b=json.dumps(x['hypothesis'],sort_keys=True,separators=(',',':')).encode(); assert hashlib.sha256(b).hexdigest()==x['hypothesis_sha256']; open('.tmp/hypothesis.json','xb').write(b)"
```
