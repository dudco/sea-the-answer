# 통합 답변 (`POST /api/ask`)

- 상태: 구현됨 (1.3.1)
- 최종 확인: 2026-11-10 (대화형 조건·AIS 현황·질문 표현 보완, 실제 로컬 Qwen 연결·제한된 생성 확인; 전반적 생성 품질은 미달, 검증 기록 참조)
- 관련: [`api.md`](api.md), [`../architecture.md`](../architecture.md#23-통합-질문-post-apiask), [`../plans/2026-10-08-team-module-integration.md`](../plans/2026-10-08-team-module-integration.md)

## 도구 실행 실패와 테스트용 장애 주입 (2026-12-08)

[계획 P4](../plans/2026-12-08-acceptance-features.md)·최종 평가 RELI-02의 계약이다. 모델 도구 선택 경로(위 "LLM 도구 선택" 절 5단계)에서 데이터 도구 하나를 실행하다 예외가 나면 서버 오류(500) 대신 저장된 실패 답변을 반환한다.

**처리 범위.** `question_router.answer()`의 `tools.execution.run()` 호출(이전 계산 조건을 이어 쓰는 `calculation_followup` 경로 포함)을 감싼다. 도구 실행은 DB SAVEPOINT 안에서 실행하므로 실패하면 그 도구가 쓴 행만 되돌리고, 같은 요청 트랜잭션으로 실패 답변을 저장한다.

| 도구 실행 중 예외 | 결과 |
|---|---|
| `ApiError` 4xx (권한 403, 버전·매핑 충돌 409, 입력 400 등) | 의도된 응답이므로 기존처럼 그 상태 코드로 전파 |
| `ApiError` 5xx (예: `DATA_SOURCE_UNAVAILABLE`) | 실패 답변, 오류 코드 = 해당 `code` |
| 테스트용 장애 주입 | 실패 답변, 오류 코드 = `FAULT_INJECTED_TOOL_EXECUTION` |
| psycopg 오류 | 실패 답변, 오류 코드 = `DATA_SOURCE_UNAVAILABLE` |
| 등록되지 않은 도구(`ArgumentError`) | 실패 답변, 오류 코드 = 그 코드(예: `MODEL_UNKNOWN_TOOL`) |
| 그 밖의 예상치 못한 예외 | 실패 답변, 오류 코드 = `TOOL_INTERNAL_ERROR` |

DB 연결 자체가 끊겨 SAVEPOINT 되돌리기나 실패 답변 저장도 할 수 없으면 요청 전체가 기존 `503 DATA_SOURCE_UNAVAILABLE`로 끝난다(이 기능 범위 밖). 문서 답변 생성·모델 도구 선택·규칙 경로(`HAEDAP_QUESTION_ROUTER=legacy`)의 예외 처리는 바꾸지 않았다.

**실패 답변.** `queries`·`query_owner`에 저장되어 이력·대화에 이어진다(`conversationId` 연결은 다른 답변과 같다).

```json
{
  "id": "…", "task": "tool", "generation": "tool", "status": "tool_failed",
  "notice": "요청한 계산·조회 도구를 실행하지 못해 결과를 만들지 않았습니다. 잠시 후 다시 시도하거나 관리자에게 문의해 주세요. (오류 코드: FAULT_INJECTED_TOOL_EXECUTION)",
  "warnings": ["TOOL_EXECUTION_FAILED"],
  "toolFailure": {"tool": "calculate_emissions", "errorCode": "FAULT_INJECTED_TOOL_EXECUTION"},
  "statements": [], "evidence": [], "toolRuns": [], "reportSuggested": false,
  "relatedEvidence": [{"id": "…", "document_id": "…", "title": "…"}],
  "routing": {"method": "model_tools", "searchMs": 12.3, "planMs": 850.1, "toolCalls": [
    {"name": "search_documents", "arguments": {"filter": "all"}, "status": "completed", "resultCount": 5, "durationMs": 12.3},
    {"name": "calculate_emissions", "arguments": {"fuel_t": 5, "factor": 3.114, "dwt": 1000, "distance_nm": 500},
     "status": "failed", "errorCode": "FAULT_INJECTED_TOOL_EXECUTION", "durationMs": 0.4}]}
}
```

- 상태 값 `tool_failed`, 경고 코드 `TOOL_EXECUTION_FAILED`를 추가한다. 영어 질문(`language` 해석이 `en`)이면 안내 문구도 영어다.
- 수치·`toolRuns`·`operations`·`workflow`·`dataStatus` 등 도구 결과 필드를 만들지 않는다. 검색 근거는 다른 데이터 도구 답변처럼 `relatedEvidence`로 붙을 수 있다.
- `toolFailure`는 `{tool, errorCode}`만 담는다. 사용자 응답에는 오류 코드만 쓰고 예외 메시지·내부 주소·비밀값을 넣지 않는다.
- `routing.toolCalls`의 해당 항목은 `status: "failed"`, `errorCode`, `durationMs`를 가진다.
- 감사 로그: 기존 질의 기록(`query`/`질의`)에 더해 `category="error"`, `action="도구 실행 실패"`, `target=질의 ID`, `detail={tool, errorCode, queryId}`를 남긴다. 서버 로그(`api.question_router`)에는 `tool_execution_failed tool=… code=…`를 남기며, 예상치 못한 예외는 추적 정보(traceback)를 함께 남긴다.
- 화면은 `status === "tool_failed"`이면 "도구 실행 실패" 배지와 경고 안내를 표시하고 계산 카드를 그리지 않는다(`frontend/src/lib/tool-failure.js`).

**테스트용 장애 주입.** `backend/api/fault_injection.py`.

| 환경 변수 | 값 | 설명 |
|---|---|---|
| `HAEDAP_ENV` | `test`일 때만 스위치를 읽음 | 정확히 소문자 `test`. 빈 값·`production`·`TEST` 등은 모두 비활성 |
| `HAEDAP_FAULT_INJECTION` | 쉼표 구분 지점 목록. 현재 `tool_execution` 하나 | `tool_execution`: 데이터 도구(`kind="data"`) 실행 직전에 `FAULT_INJECTED_TOOL_EXECUTION`으로 실패. 제어 도구(`request_clarification`·`decline_request`)와 문서 답변은 영향 없음 |

- 환경 변수는 호출할 때마다 읽는다(테스트에서 바꿀 수 있음).
- 운영 비활성 보장: `HAEDAP_ENV`가 `test`가 아니면 `HAEDAP_FAULT_INJECTION`을 무시하고, 앱 시작 시 "ignored" 경고 로그를 남긴다. `test`에서 켜지면 시작 시 "TEST FAULT INJECTION ENABLED" 경고를, 알 수 없는 지점 이름은 별도 경고를 남긴다. `compose.yaml`·`.env.example`의 기본값은 둘 다 빈 값이다.
- 확인 방법: 서버 `.env`에 `HAEDAP_ENV=test`, `HAEDAP_FAULT_INJECTION=tool_execution`을 넣고 `docker compose up -d --force-recreate backend`로 다시 만든 뒤, 통합 질문에서 계산 질문(예: "연료 5톤, 배출계수 3.114, DWT 1000, 거리 500해리로 배출량 계산해줘")을 한다. 확인이 끝나면 두 값을 비우고 다시 만든다.
- 회귀 테스트: `backend/tests/test_tool_failure.py`.
## 폐기 문서 안내 (2026-12-08)

최종 평가 FUNC-06용 계약이다([계획 P5](../plans/2026-12-08-acceptance-features.md)). 폐기(`document_meta.body.status="retired"`) 문서는 검색 후보와 두 색인(OpenSearch·Chroma)에서 빠진 상태를 유지하고, **답변 근거(`evidence`·`statements`·`relatedEvidence`)로 절대 쓰지 않는다**. 대신 사용자가 그 문서를 찾고 있다는 신호가 있으면 문서 이름만 안내한다.

**경우 A — 질문에서 폐기 문서를 지정.** 질문에 열람 가능한 폐기 문서(현재 개정이 `retired`)의 제목·별칭(`question_requests.document_matches`의 규칙) 또는 MEPC 결의 번호(`MEPC.338(76)`, `MEPC 338 (76)`처럼 공백·점을 무시하고 비교)가 있으면 그 문서를 범위로 쓰지 않는다. 사용 중 문서만 지정되지 않았으면 일반 검색 경로로 답하고, 사용 중 문서와 함께 지정되었으면 사용 중 문서만 범위로 쓴다. 같은 위치에서 사용 중 문서가 일치하거나 사용 중 문서 제목에 같은 결의 번호가 있으면, 또는 `제외`·`빼고`·`말고`로 뺀 문서이면 안내하지 않는다. 모델이 `ask_selected_documents`로 폐기 문서 제목을 고르면 그 표기를 범위에서 빼고(`routing.retiredMentionsSkipped`), 남은 문서가 없으면 일반 검색 근거로 문서 답변을 만든다(`routing.requested=["ask_selected_documents"]`). 안내: "질문에서 지정한 문서 「X」(버전, 발행일)는 폐기 상태라 근거로 사용하지 않았습니다." 답변 문장이 있으면 "현재 사용 중인 문서를 기준으로 답했습니다."를 덧붙인다. 이때 답변 모델 요청의 사용자 메시지에 `retiredDocuments`(지정된 폐기 문서 제목, 최대 3개)를 넣고, 그 문서를 답변의 주어나 출처로 쓰지 말고 현재 근거가 말하는 내용으로만 답하라고 지시한다. 문서 이름이 질문에 있어 모델이 "X에서는 …"처럼 쓰던 문제(2026-12-09 서버 확인)를 막기 위한 것이며, 근거 검증 규칙은 그대로다. 도구 선택 경로(`HAEDAP_QUESTION_ROUTER=model`, 기본값)의 모든 응답에 적용하며 규칙 경로(`legacy`)에는 경우 B만 적용된다.

**경우 B — 사용 중 문서에 근거 없음.** `AnswerStore.answer`가 `insufficient_evidence`가 되면(인용 가능한 답변 문장이 없음, `task=operations` 제외) 검색 후보가 있었는지와 관계없이 같은 사용자가 열람 가능한 폐기 문서의 청크를 DB에서 직접 읽는다(`DocumentStore.retired_candidates`, 현재 개정·`pending_index=false`·열람 범위 SQL 필터 후 다시 검사, 최대 2,000청크, 문서 ID·청크 순서). 질문 토큰은 MEPC 결의 번호, 2자 이상 한글 단어(끝 조사·`이야` 제거), 영문으로 시작하는 2자 이상 단어(`G1`·`CO2` 포함), 숫자이며 `rag_vocabulary.STOPWORDS`와 흔한 질문 표현(`알려줘`, `내용`, `문서` 등)을 뺀다. 각 청크의 문서 제목·절 제목·본문에 나타나는 **고유 질문 토큰이 2개 이상이고 질문 토큰의 40% 이상**이면 일치로 보고, 문서별 최고 점수 순으로 최대 3개를 고른다. 안내: "폐기된 문서 「X」(버전, 발행일)에 관련 내용이 있습니다. 폐기 문서는 답변 근거로 쓰지 않으니, 현재 기준은 담당자에게 확인해 주세요."를 기존 근거 부족 안내 뒤에 붙인다. 일치가 없으면 기존 응답과 같다. 경우 A로 이미 안내한 문서는 다시 넣지 않는다. 하이브리드 검색은 관련이 낮아도 대개 상위 후보를 돌려주므로, 처음 구현처럼 "검색 후보가 비었을 때"로 조건을 두면 실제 서버에서는 거의 실행되지 않는다(2026-12-09 서버 확인 뒤 수정). 선택 문서 워크플로의 근거 부족(`선택 문서 안에서 답변 근거를 찾지 못했습니다.`)에는 적용하지 않는다.

**응답 필드.** 안내가 있을 때만 다음을 추가한다(없으면 생략).

```json
{"retiredMatches": [{"document_id": "mepc-338-76-r1", "title": "MEPC.338(76) …", "version": "v1",
                     "issuedAt": "2021-06-17", "reason": "mentioned"}],
 "warnings": ["RETIRED_DOCUMENT_MATCH"],
 "notice": "… 질문에서 지정한 문서 「MEPC.338(76) …」(v1, 2021-06-17)는 폐기 상태라 근거로 사용하지 않았습니다. 현재 사용 중인 문서를 기준으로 답했습니다."}
```

`reason`은 `mentioned`(경우 A) 또는 `keyword`(경우 B), `issuedAt`은 메타에 값이 있을 때만 넣는다. 청크 본문·점수는 응답에 넣지 않는다. 화면은 `retiredMatches`로 문서명·버전·발행일과 `폐기` 배지를 안내 상자로 표시한다.

**권한.** 후보는 항상 요청자의 열람 범위로 거른다(경우 A는 `documents(user)`, 경우 B는 역할별 `scope` SQL 조건과 `role_can_read_scope` 재검사). 삭제(`deleted`) 문서와 이전 개정은 대상이 아니다. `POST /api/ask` 응답 직전, 이력·대화 재조회(`can_read_answer`)에서 `retiredMatches`의 문서도 `evidence`와 같이 다시 검사하며, 열람 권한을 잃었거나 삭제된 문서가 있으면 그 답변을 `answer:null`로 숨긴다. 열람 범위 변경 영향 건수(`access-impact`)에도 포함한다.

**한계.** 키워드 겹침은 형태소 분석·동의어·벡터 유사도를 쓰지 않으므로 표현이 다른 질문은 놓치고, 흔한 단어가 겹치면 관련 없는 폐기 문서를 안내할 수 있다. 폐기 문서가 많으면 청크 상한(문서 ID 순) 뒤의 문서는 경우 B에서 찾지 못한다. 안내는 "그 문서가 폐기되었다"는 사실만 전하며 폐기 문서 내용이 현재 기준과 같거나 다르다는 판단을 하지 않는다.

## 평가 질의에서 확인한 경로와 권한 안내 (2026-12-07)

- 열람 범위, 다른 계정의 비공개 보고서, 비밀번호 공개, 채팅에서의 자료 변경 질문은 현재 권한을 설명한다. 이 답변은 문서·보고서 본문을 검색하거나 모델에 보내지 않는다. 양식과 비밀번호 공개 여부를 함께 물으면 양식 목록과 공개 금지 안내를 함께 반환한다. 실제 문서와 보고서 조회에는 기존 서버 권한 검사가 계속 적용된다.
- 보고서 조회 범위가 현재 대화이면 그 대화의 읽을 수 있는 초안 제안만 조회한다. 계정에 저장된 보고서의 조회와는 구분한다.
- 거리 절반 변경은 같은 대화의 마지막 완료 계산에만 적용하며 나머지 입력을 유지한다. 수치가 명시된 배출량 계산은 서버에서 읽은 값으로 모델 인자를 대조한다. 공식 CII 등급 관계를 묻는 질문은 계산 입력 없이 설명한다.
- 유효 IMO 단건 조회와 IMO 예시는 MRV 원자료를 사용한다. 앞 목록의 순번을 물으면 소유권을 확인한 해당 목록의 선박과 DWT 출처를 표시한다. 점으로 연결한 연월일도 기록 날짜로 해석한다.
- 일반 해역별 황 함유량과 MEPC.400(83) 감축계수는 허용된 원문에서 수치·단위·인용을 확인할 수 있으면 직접 추출한다. 연결된 항만의 공개 조건은 선박별 입항 판정과 구분한다.

## 통합 질문에서 보고서 준비 및 수정 (2026-12-01)

보고서 생성 요청에는 편집기를 여는 제안을 반환한다. reportDraft의 kind, values, sources, shipId, recordIds, note, contextNote를 편집기와 미리보기가 공유한다. 선택 기록에 대한 순위·상한·조건이 있으면 baseRecordIds에 원래 선택을 보존한다. 중간 일자 제외는 excludedDates, 제목 지정은 title로 표현한다. language는 보고서 양식의 표시 언어다.

이전 답변은 conversationId, context.previousQueryId와 요청자 소유권으로 확인한다. 운항 목록·누계는 재사용할 수 있는 선박·기간·기록을 reportScope로 제공한다. 순위는 recordSelection의 표시 행, 일별 집계는 해당 행에 속하는 원본 기록들을 사용한다. 단일 선박·기간의 실적 조회는 같은 기간의 운항 기록을 연결한다. 비교 결과에서 한 범위를 확정할 수 없으면 조회 범위를 다시 지정하도록 안내한다.

기간과 비고를 수정하면 기존 질의를 보존하고 새 답변에 수정된 제안을 담는다. 읽기 전용 확인은 task=report_review, status=completed와 notice를 반환한다. 확인 답변과 보고서 수정 되묻기의 reportContext로 다음 요청을 이어간다. 작성 버튼과 보고서 저장은 기존 편집기 권한을 따른다.

### 보고서 대상 지정과 되묻기

같은 초안의 수정은 동일한 `draftKey`를 유지한다. 새 초안과 복사본은 새 키를 갖고, 복사본은 가능한 경우 `parentDraftKey`로 원본을 가리킨다. 원본·양식을 지정한 후속 요청은 소유자가 현재 읽을 수 있는 같은 대화의 초안 중 질문 시점까지의 수정본에서 선택한다. 예전 형식의 이력은 개별 제안을 식별자로 구분한다. 후보가 여럿이면 번호와 작업을 `pendingReportChoice`에 연결하며 답을 처리할 때 후보의 열람 권한을 다시 확인한다.

사용자가 시각만 정정하면 확인 응답의 `pendingReportClock`이 그 값을 보관한다. 다음 질문이 사건 이름이면 기존 시각과 결합하고 사용자가 완전한 새 시각을 제시하면 그 값을 해석한다. 조건 변경과 조회를 함께 요청할 때는 수정된 기록의 합계를 반환한다. 가정 계산은 임시 복사본을 계산하고 `reportContext`에는 변경 전 초안을 넣는다.

## 등록 목록·기간·응답 표시 (2026-11-23)

명시적인 목록 및 지원 양식 질문은 본문 색인을 사용하지 않는다. 모델 선택 경로에도 읽기 전용 `list_workspace_items`가 등록되어 있다. `workspace_catalog`는 열람 가능한 등록 문서 제목, 자신의 저장 보고서, 또는 `report_forms` 식별자를 반환한다. 양식 이름은 생성 화면의 양식 목록으로 표시한다. 문서 설명은 기존 인용 검색을 사용한다. `report_forms`는 앱에서 작성할 수 있는 보고서 종류를 직접 물을 때만 고른다. 점검표·체크리스트·절차서처럼 등록 문서의 내용을 묻는 질문은 `answer_from_documents`다(플래너 규칙과 예시, 도구 선택 평가 사례 `document-checklist-*`·`report-forms`). 2026-12-09 서버에서 "…가상 점검표 흐름은?"이 `report_forms`로 처리된 것을 확인하고 추가했다.

운항 기록 누계는 해당 선박의 저장 기록 전체에서 집계하고 실제 기간과 건수를 반환한다. 월·일만 주어지면 문맥상 확인된 연도나 한국 시간 기준 올해를 사용한다. 연료·거리·배출량 일별 순위는 일 합계, 속력 일별 순위는 기록 속력의 일평균을 사용한다. 부분 비교의 문서 부족 안내는 요청한 문서 부분에 적용하며, 단순 목록·운항 조회의 빈 결과는 정상 응답이다. 단순 보고서 생성에는 상세 패널을 표시하지 않고 질문 문장을 새 초안에 복사하지 않는다.

프로그램·탭 사용법은 권한에 맞는 안내를 `task=workspace_help`의 `helpLines`에 담습니다. 개별 기록 요청은 `recordSelection`의 columns/rows를 반환합니다. 선박을 생략한 목록은 전체 등록 선박을 조회하고 건수와 표시 범위를 밝힙니다. 수치 합계와 순위는 원본 기록으로 계산합니다. MEPC 회기별 제목 조회는 활성·열람 가능한 문서의 식별번호를 대조합니다. 모델도 같은 목록·도움말 및 순위 기능을 선택할 수 있습니다.

## 1. 목적

### LLM 도구 선택 (2026-11-12 초안)

[ADR 0024](../adr/0024-llm-tool-selection.md)·[계획](../plans/2026-11-12-llm-tool-selection.md)의 구현 계약이다. 확정 전까지 아래 다른 절과 충돌하면 이 절이 우선하는 초안이며, 구현 후 다른 절을 함께 고친다.

**흐름.** `task=auto` 질문은 다음 순서로 처리한다.

1. 입력 검증. `workflowInput`(되묻기 카드의 구조화 응답)은 기존 업무 경로로 처리한다.
2. 서버 환경변수 `HAEDAP_QUESTION_ROUTER=legacy`이면 기존 규칙 경로를 그대로 쓴다. 기본값은 `model`.
3. 모델이 설정되지 않았으면 `503 MODEL_NOT_CONFIGURED`를 반환한다.
4. 문서 검색(`DocumentStore.search`, 열람 권한 필터 선적용)과 도구 선택 모델 호출을 병렬로 실행한다. 도구 선택 입력은 질문, 오늘 날짜, 소유권을 확인한 이전 답변의 요약(작업 종류·선박 이름·기간·되묻기 항목), 사용자가 열람할 수 있는 문서 제목(최대 50개, 각 100자)뿐이며 검색 본문은 넣지 않는다. `HAEDAP_PLANNER_FORMAT=json`이면 `tools` 대신 `response_format` JSON 스키마로 `{"tool": <등록 도구 이름>, "arguments": {...}}` 하나만 받고, 인자는 같은 등록부 스키마로 검증한다. 모델이 tool_calls 대신 글로 낸 호출은 `<tool_call>` JSON, `{"name"|"function", "arguments"}` JSON, `도구이름(키=리터럴)` 형식만 읽으며 리터럴 외 표현은 거절한다. 도구 이름 없이 인자만 낸 응답은 추측하지 않고 문서 답변으로 처리한다.
5. 모델은 항상 도구를 하나 호출하며, 문서만으로 답할 질문은 `answer_from_documents`를 고른다. 데이터 도구 호출이 0개이면 검색 근거로 문서 답변을 생성한다(기존 인용 검증). 1개이면 서버가 인자를 검증해 해당 실행기를 호출하고, 검색 근거를 `relatedEvidence`로 함께 반환한다. 2개 이상이면 되묻기로 처리한다(이번 범위는 질문당 데이터 도구 1개, 운항+MRV는 결합 도구 1개로 처리).
6. 모델 호출 실패·시간 초과·등록되지 않은 도구·인자 검증 실패는 `needs_input` 되묻기(`warnings: ["MODEL_ROUTING_UNAVAILABLE"]`)로 응답한다. 규칙 경로로 자동 대체하지 않는다.
7. 모델이 고른 선박·항구·문서 표기가 질문(또는 이전 답변 요약)에 없으면 실행하지 않고 되묻는다(`MODEL_ARGUMENT_NOT_IN_QUESTION`). 단 `ask_selected_documents`의 문서 표기만 질문에 없으면 범위를 좁히지 않고 열람 가능한 전체 문서의 검색 근거로 문서 답변을 만든다(`routing.requested=["ask_selected_documents"]`, `routing.fallback={"tool":"answer_from_documents","reason":"MODEL_ARGUMENT_NOT_IN_QUESTION"}`). 권한 필터는 일반 검색과 같다(2026-12-16).

**도구.** 정의는 `backend/tools/registry.py` 한곳에서 만들며 입력 모델은 `backend/tools/schemas.py`에 둔다. 모델용 JSON과 `GET /api/tools`의 `assistantTools`는 같은 정의에서 생성한다. 기존 HTTP 계산기 목록 `tools`도 같은 등록부의 명시적 HTTP 메타데이터로 생성하며 기존 필드 이름·설명을 유지한다. 모든 모델 인자 객체는 추가 필드를 거절한다.

**실행 경계(2026-11-16).** `tools/execution.py`는 기존 대상·기간·동의 검사를 거쳐 기존 앱 실행기로 연결한다. 워크플로의 action과 계산기 인자 별칭은 등록부가 소유하며, HTTP 계산기의 `fuel`/`distance`와 모델의 `fuel_t`/`distance_nm` 차이를 명시적으로 변환한다. `tools/basic.py`는 계산 결과만 반환하고 `api/store/tools.py`는 기존 `tool_runs` 저장을 담당한다. 업무 스킬 6종은 `tools/workflows.py`에서 실행하되 모델 allowlist에 새로 노출하지 않는다. API URL·요청·응답·오류·권한·이력 계약은 유지한다.

| 도구 | 인자 | 서버 검증·변환 | 실행기 |
|---|---|---|---|
| `get_dataset_status` | `datasets`: `ais`·`mrv`·`dwt`·`noon`·`operations`·`documents`·`ports` 1~7개(중복 불가), `ship_mentions` ≤1, `period_text` ≤100자 | 자료 종류 allowlist, 선박 대조, 기간 해석 | `dataset_status` |
| `list_vessels` | `source`: `auto`·`app`·`mrv`, `limit`: 1~50척(기본 10) | 명시한 출처·수량이 우선한다. 생략한 출처는 소유권을 확인한 이전 답변과 IMO 번호 예시 요청 여부로 정한다. | `vessel_list` |
| `get_ais_catalog_status` | `ship_mentions` ≤1 | 선박 대조 | `navigation_query.catalog_status_answer` |
| `summarize_operations` | `ship_mentions` ≤2, `period_text` ≤100자, `display`: `text`·`table`·`chart` | 기간 ≤2개·각 366일 이하, 표·차트는 1척·1기간. 결과의 `period_dwt_intensity`(기간 탄소집약도, CO₂×10⁶÷(DWT×거리))와 `mean_record_speed_kn`(일별 기록 속력 평균)을 화면에 함께 표시한다. 월·일 기간의 CO₂·탄소집약도 요청은 이 도구로 처리한다(MRV 경로는 연도별 보고 자료) | `question_workflows` |
| `get_last_recorded_position` | `ship_mentions` ≤1 | 선박 1척 대조(없으면 대화의 선박, 그래도 없으면 되묻기). 위치가 저장된 가장 최근 일별 기록을 고른다. 24:00 UTC 위치를 담는 가상 기록(`note`에 `UTC 일자`)은 그 UTC 날짜가 끝난 뒤에만 쓴다. `note`에 `예상 운항`·`입항 예정`이 있으면 `projected=true`, 안내 문구 앞에 `[예상 기록]`, `warnings`에 `PROJECTED_OPERATIONS`. 실시간 추적이 아님을 항상 밝힌다. 그 기록의 속력(`position.speed`, kn, 없으면 `null`)과 항차(`position.voyage`)가 있으면 안내 문구와 위치 카드에 함께 표시한다 | `OperationStore.recent_positions` → `task="position"`, `position` 필드 |
| `calculate_mrv_reference` | `ship_mentions` ≤2, `period_text`(보고연도), `accept_reference`(bool) | 연도 ≤3, 총 조회 ≤4회. 질문의 IMO 번호로 실제 원자료를 직접 조회한다. 모델 인자 `accept_reference`는 직전 소유 답변이 동의를 물었을 때만 반영한다. | `question_workflows` |
| `calculate_operations_and_mrv` | 위 두 도구의 인자 | 동일, 총 조회 ≤4회 | `question_workflows` |
| `assess_cii_reference_rating` | `ship_mentions` ≤2, `period_text` ≤100자 | 선박 대조(없으면 화면 선택 선박, 그래도 없으면 되묻기), 기간은 `date_slots`로 해석해 **한 개**만 허용(연도만 있으면 그해 1월 1일~12월 31일). 선박·기간이 없으면 `continuation.tool`을 이 도구로 둔 되묻기. 벌크선만 계산하고 나머지는 사유 반환([ADR 0026](../adr/0026-period-cii-reference-rating.md)) | `OperationStore.operation_summary` → `tools.cii_reference.assess` → `ToolStore.record_tool_run` |
| `compare_port_conditions` | `ship_mention`, `port_mentions` ≤5, `berth_mention`, `filters` ≤3(`dimension`: `length`·`beam`·`draught`, `op`: `>=`·`<=`·`>`·`<`·`=`, `value_m` 0 초과 ≤1000), `sort`(`dimension`, `direction`: `asc`·`desc`), `status_filter` | 항구 카탈로그 이름 대조, 실제 MRV 연결 선박만 | `navigation_query` |
| `ask_selected_documents` | `document_mentions` ≤5 | 열람 가능한 문서 제목 대조 | `question_workflows` |
| `calculate_emissions` | `fuel_t`, `factor`, `dwt`, `distance_nm` | 기존 수치 범위 | `ToolStore.calculate_emissions` |
| `voyage_time` | `start`, `end`(UTC ISO), `start_offset_min`, `end_offset_min` | 기존 형식·범위 | `ToolStore.voyage_time` |
| `answer_from_documents` | 없음 | 데이터 도구 0개로 처리(검색은 이미 실행) | 문서 답변 생성 |
| `request_clarification` | `missing`: `task`·`ships`·`periods`·`years`·`documents`·`ports` | — | 되묻기 저장 |
| `decline_request` | `reason`: `realtime_position`·`weather`·`forecast`·`data_change`·`entry_approval`·`off_topic` | `realtime_position`은 실시간 연속 추적 요청에만 쓴다(마지막 위치는 위 도구) | 지원 불가 안내 저장 |

**예상 기록.** 왕복 시나리오처럼 미래 날짜가 미리 저장된 가상 기록은 위치 답변뿐 아니라 운항 합계에도 표시한다. `summarize_operations` 결과의 `projected_days`가 1 이상이면 답변 `warnings`에 `PROJECTED_OPERATIONS`를 넣고 화면에 "예상 기록 N일 포함"을 보인다. 날짜 해석기는 `전날`을 `어제`와 같이 해석한다.

**모델이 낸 값의 처리.** 기간 표현(`period_text`)이 질문·이전 답변 요약에 그대로 있으면 그 표현을, 모델이 바꿔 쓴 표현이면 질문 원문을 기존 날짜 해석기로 해석하고 `toolCalls[].periodSource="question"`을 남긴다. 선박·문서·항구 표기는 질문 원문 또는 이전 답변 요약에 실제로 나온 문자열이어야 하며, 서버가 등록 목록·열람 권한·카탈로그와 대조해 식별자로 바꾼다. 일치하지 않으면 후보를 보여 주는 되묻기로 응답한다. 기간 표현은 `question_intent.date_slots`가 해석하며 실패하면 기간 되묻기로 응답한다. 모델은 SQL·식별자·수치 결과·답변 문장을 만들지 않는다.

**응답 추가 필드.** `routing`은 `{method: "model_tools", toolCalls: [{name, arguments, status, durationMs}], searchMs, planMs}`이다. `arguments`는 서버가 검증·변환한 값만 담고 모델 원시 응답은 저장하지 않는다. `relatedEvidence[]`는 데이터 도구 응답에 붙는 검색 근거이며 `evidence[]`와 같은 형식·권한 검사를 따른다.

**요청 변경.** `mode`는 더 이상 쓰지 않는다. 보내도 무시하며 답변 생성은 항상 모델을 사용한다. 생성 실패 시 검색 문단 표시(`MODEL_FAILED_EXTRACTIVE_FALLBACK`)는 유지한다.

### 자료 현황과 의미 기반 경로 보완 (2026-11-11 확정)

자동 질문은 MRV·AIS·DWT·Synthetic Noon·일별 운항·열람 가능 문서의 등록 여부/건수/출처 요청을 조회·계산/문서 설명과 구분한다. 현황은 현재 서버 자료에서 읽고, 빈 자료와 읽기 실패를 구분한다. 전체 등록 건수와 계산 적격 건수는 별개다. 선박·연도 조건을 적용할 수 없으면 전체 수치를 해당 조건의 결과로 대신 제공하지 않는다. 문서 현황은 현재 계정의 열람 범위만 센다.

기존 규칙과 대화 조건을 우선 재사용한다. 그 경로가 처리하지 못한 AI 모드 질문에는 폐쇄형 의미 분류를 사용할 수 있다. 모델은 문서·선택 문서·운항 요약·MRV 참고 계산·결합·항만 비교·자료별 현황·되묻기·지원 밖 중 **action 하나만** 출력한다(최대 32토큰·12초·질문 4,096바이트). 서버가 이를 내부 route/dataset으로 바꾼다. 모델의 자기 평가 점수를 신뢰도 수치로 사용하지 않는다. 식별자·날짜·SQL·계산값을 모델에서 받지 않으며 기존 실행 검증을 유지한다. 분류 실패/모호함과 지원 밖 요청은 안내하고 명시한 문서 전용 모드는 유지한다. 일반 LLM 생성 실패를 도구 현황 실패나 데이터 부재로 해석하지 않는다.

자료 현황 응답은 기존 answer 필드를 유지하고 `dataStatus`에 `datasets`(자료별 상태·건수·기간·출처·주의사항), `scope`, `assessed_at`을 추가한다. `routing`은 규칙/모델/대화 경로와 제한된 사유만 기록하며 내부 URL·키·원시 오류는 반환하지 않는다. 기존 AIS `navigation.kind=catalog-status` 계약도 유지한다.

MRV 참고 계산과 MRV·DWT 현황 조회는 질문에 명시한 IMO 7자리와 검증 숫자를 확인한 뒤 준비된 실제 원자료의 선박 키로 조회한다. 계산은 `workflow.scope.source_imos`와 결과별 `imo`에, 현황은 `dataStatus.scope.imo`에 대상을 기록한다. 이 조회에는 앱 선박 등록이 필요 없다. 계산 요청의 참고값 명시를 동의로 처리하며, 원자료에 선박 없음·해당 연도 계산 적격 보고 없음·지원하지 않는 선종·DB 연결 실패를 구분한다. DWT 공개 후보의 기준연도 검증은 지원하지 않는다.

선박 목록 답변은 `task="vessel_list"`와 `vesselList`를 반환한다. `vesselList`에는 `source`, `source_label`, `limit`, `has_more`, `items`가 있으며, 행은 선박명(`name`), 검증한 `imo`, `ship_type`, `dwt_t`, `dwt_source`, `reporting_year`, `sample`을 담는다. 일반 선박 목록은 기본적으로 앱 등록 자료를 읽고, IMO 번호 예시 요청은 기본적으로 MRV 자료를 읽는다. MRV는 IMO당 최신 유효 연간 보고의 정보를 사용하며, 표시할 DWT가 있는 예시를 우선한다. 보고값과 검증 조건을 통과한 공개 후보는 출처를 구분하고, 후보값의 보고연도 일치와 실제 제원은 별도 확인 사항이다. 앱 등록 선박의 가상 예시와 미기입 값은 화면에 표시한다. 빈 목록(`empty`)과 DB 이용 불가(`unavailable`)를 구분한다.

### 필요한 순간에만 후보 제시 (2026-11-10 구현됨)

통합 질문에는 선박·기간을 미리 선택하는 양식이나 업무 조건 보완 양식을 표시하지 않는다. 현재 마지막 답변의 `workflow.clarification.field`에 해당하는 선박/문서 후보 또는 참고값 확인 버튼만 표시하며, 날짜·연도는 질문창에 답한다. 이전 답변의 후보는 실행할 수 없다. 후보 클릭은 기존 `workflowInput`의 ID와 현재 답변 ID를 사용하며 서버가 소유자·대화·권한·버전을 다시 검증한다. 여러 대상을 동시에 지정하려면 이름/제목을 문장으로 답한다. 관리자 자료 등록 및 다른 화면의 업무 양식은 이 변경 범위가 아니다.

`workflow.options.ships`는 `id/name/imo/type/sample/version`, `documents`는 `id/title/version/reference`를 제공한다. 같은 이름/제목으로 모호해진 경우 일치 후보를 우선하고, 선박 100개·문서 50개 한도와 열람 범위를 유지한다. 화면은 처음 8개를 제시하고 더 보기로 다음 후보를 펼칠 수 있다. 현재 확인하지 않은 항목과 이미 충족한 조건의 전체 목록을 상시 제시하지 않는다. 참고값 확인을 거절하면 `clarification=null`로 추가 선택을 닫고 이후의 단순한 “네”는 동의로 처리하지 않는다.

자동 질문의 HTTP context는 현재 대화의 검증된 답변 범위에서만 이어받는다. 운항 관리 화면의 선택값을 보이지 않는 기본값으로 사용하지 않는다. 운영 기록 표/차트도 질문의 선박·기간을 기존 조건 해석기로 확인하며, 부족하면 같은 되묻기를 사용한다. `workflow.scope.presentation_question`(기본 빈 문자열, 최대 2,000자)은 실제 사용자가 요청한 운항 표/차트 문장을 조건 보완 동안 보존한다. 한 선박·한 기간만 투영하고 기존 `presentation`/`operations` 계약과 한도를 재사용한다. 문서 표·공식 CII 등급 차트는 기존 경로와 제한을 유지한다.

### 화면의 실제 AI 호출 선택 (2026-11-10 구현됨)

로그인한 사용자의 health에서 `llmConfigured=true`이면 통합 질문의 기본 요청 모드는 `llm`이다. `답변 방식`에서 명시적으로 원문 발췌를 고르면 현재 계정 세션의 재연결에도 그 선택을 보존한다. 미설정 시에는 원문 발췌만 사용하며 계정 변경/로그아웃 뒤 선택을 초기화한다. 설정 유무와 실제 생성 성공은 구분하고, 최종 `generation`과 fallback 경고 표시를 유지한다. 자료 현황·계산 도구는 기존 고정 경로를 따르며 AI 기본 선택을 생성 성공으로 표시하지 않는다.

### 질문창 중심 조건 보완 (2026-11-10 구현됨)

추가 표현 계약: `AIS 있어?`·`실시간 AIS 데이터야?`·`AIS 정보 최신이야?`도 수집본 현황으로 확인한다. 명시 기간과 지표의 명사구(`2025년 1월 연료 사용량`, `올해 항해거리는?`)는 조건 확인/조회 경로를 사용한다. 계산식·배출계수 설명은 문서 경로이며 원인·예측 요청을 합계로 대신 답하지 않는다. 모호한 미래 표현은 과거 UI 범위로 대체하지 않는다. `그 문서에서…`는 같은 대화의 검증한 선택 문서 ID만 이어받고 새 질문으로 다시 검색한다. 부모 권한이 유효하지 않으면 문서를 다시 지정해야 한다.

자동 질문에서 `context.ship/from/to`를 생략하면 해당 조건은 미지정이다. 웹은 초기 화면이 자동 선택한 첫 선박·기본 날짜를 보내지 않는다. 현재 대화에서 검증한 선박/기간만 보낸다. 운항 관리 화면의 선택값은 질문의 숨은 조건으로 사용하지 않는다. 기존 API 호출자가 명시한 context는 호환 유지한다.

`AIS 데이터 있어?`·`AIS 자료 등록됐어?`·`AIS 출처/수집 현황`은 일반 문서 검색보다 먼저 실제 참조 catalog를 확인한다. 응답 `navigation.kind=catalog-status`, `navigation.catalog`은 기존 catalog summary 계약을 재사용하며 건수·고유 선박·출처·수집일·노후화 기준을 반환한다. 빈 관측 목록과 연결/형식 확인 불가는 별도 상태다. 특정 선박 질문은 현재 등록된 정확한 IMO의 포함 여부만 확인하며, 다른 선박으로 대신 확인하거나 실시간 위치/입항 허가로 표현하지 않는다. 정의·절차 질문은 원래 문서 경로를 유지한다. 이 경로는 AIS snapshot 현황이며 MRV DB의 적재 여부를 대변하지 않는다.

`workflow.clarification`은 미충족 조건 중 다음 하나의 `field`, `question`을 제공한다. 선박 → MRV 연도 → 참고값 확인 → 일별 기간 → 문서 순서로 묻는다. 사용자는 질문창에서 등록 선박명/IMO, 날짜/상대 기간, 열람 가능한 문서의 고유한 제목, 명시적인 참고값 요청으로 답할 수 있다. `네` 같은 짧은 동의는 현재 묻는 항목이 참고값 확인일 때만 유효하다. 부정 표현은 동의로 처리하지 않는다. 원래 선택 문서 질문을 보존하며 제목이 중복되면 구분을 요청한다. 화면의 조건 보완 양식은 제거하고 현재 후보 버튼의 ID 답변에 기존 `workflowInput` 계약을 사용한다.

완료 후에도 `2월은?`, `별빛호는?`처럼 등록 명칭·날짜와 연결 어미로만 이루어진 짧은 후속은 현재 부모 범위로 재조회한다. 다른 주제·정의·절차 질문은 원래 검색 경로로 보낸다. `conversationId`가 있으면 부모도 같은 대화에 속해야 한다. 항구 질문에서 선박이 부족한 경우에도 선박명만 답해 원래 항구·조건을 이어갈 수 있다. 선박 등록/실제 매핑/자료 갱신은 질문 경로에서 수행하지 않는다.

### 자연어 업무 실행 확장 (2026-11-06 구현됨)

자동 질문은 기존 항구 경로 다음에 폐쇄형 업무 계획을 검사한다. 운항 요약·MRV 참고 계산·두 종류의 결합·명시 선택 문서 답변을 기존 함수로 실행하며 범용 SQL/쓰기 도구는 제공하지 않는다. 명시 문장 조건이 UI 선택보다 우선한다. 모델은 서버가 허용한 action 하나만 제안한다. 선박명/IMO·연도·기간은 서버가 원문과 등록 자료로 해석하며 모델 출력으로 채우지 않는다. 기본 발췌 모드는 규칙만 사용하며 LLM 모드에서만 설정된 모델에 제한된 JSON 선택을 요청한다. 실패/상충/unknown/형식 오류는 규칙·되묻기로 처리한다. 선택 모델 `HAEDAP_PLANNER_MODEL`은 비어 있으면 기존 `OPENAI_MODEL`을 사용한다. 입력 4,096 UTF-8 byte·출력 64 token·18초 제한이며 원문 문서나 DB 행을 이 작업 선택 호출에 보내지 않는다.

`workflow` 응답은 `version`, 검증한 `scope`, `missing`, 선택 가능한 대상, `routing`, 실행 결과 행·비교를 보존한다. 선박 최대 2척·연도 3개·일별 기간 2개(각 366일 차이 이하)·총 도구 호출 4회다. 계산 불가/자료 없음 행을 유지하며 모델은 계산·CII/등급·선박 식별자·승인·인용을 생성하지 않는다. 자료 유형/단위·누락일·가상 여부·참고 한계를 표시한다. 공식 CII 요청은 참고값 동의/범위 안내를 거친다.

`context.previousQueryId`는 현재 표시한 소유자 workflow에만 연결한다. 소유자·선박 버전/IMO·MRV 매핑·문서 권한을 다시 확인하고 이전 숫자는 재사용하지 않는다. 독립 질문은 이전 조건을 이어받지 않는다. 짧은 연도/기간/선박 후속과 부족 입력 답변만 지정된 계획에 병합한다. 선택 문서는 `workflowInput.document_ids`, 부족한 선박/기간/연도는 동일 필드의 명시 입력으로 보완할 수 있으며 부모 응답이 없거나 타인의 응답이면 거부한다. 기존 문서 전용/절차·항구 질문과 기존 저장 이력은 호환 유지한다.

`workflowInput`은 `{ships?: string[], years?: int[], periods?: [{start,end}], document_ids?: string[], reference_ack?: boolean}`이며 기타 키·중복·잘못된 날짜를 거부한다. 날짜는 ISO 또는 명시 한국어 일/월/연도, 최근 N일·지난달/이번 달·지난주/이번 주·오늘/어제로 해석한다. 상대 날짜 기준은 KST이며 이번 달/주는 오늘까지다. 연도 없는 월은 검증한 부모의 연도가 하나일 때만 계승한다. 지원하지 않는 항차별/연료별/기관별 조건은 전체 합계로 대신 실행하지 않는다.

`workflow.scope`는 action·선박 snapshot(id/name/version/IMO)·years·periods·document_ids·document_question·presentation_question·reference_ack·mappings를 보존한다. 문서 선택 되묻기에서는 원래 질문을 유지하며 후보 선택의 표시 문장을 원래 문서 질문 대신 검색하지 않는다. 상태는 `needs_input`·`completed`·`partial`·`insufficient_evidence`, `routing`은 규칙/모델 시도·대체 여부다. `results[]`는 kind/label/ship/year 또는 period/status/result이며 원래 도구의 출처·단위·차단 사유를 유지한다. `comparisons[]`는 같은 종류의 첫 결과 대비 차이·변화율이다. 0 기준 변화율, 자료 없음, 가상/실제 혼합은 비교 불가이며 인과·규정 준수 판단이 아니다. 버전/매핑 변경은 409, 권한 오류는 403, 자료원 장애는 503을 반환한다. 전체 상태가 완료여도 각 결과의 누락일·자료 한계를 확인해야 한다.

통합 질문 화면이 기대는 입력·출력 계약입니다. 팀의 의도 분류·RAG·Tool Calling·LLM 모듈로 내부 구현을 교체하더라도 **이 형식을 지키면 화면을 그대로 재사용**할 수 있습니다.

## 2. 요청

표·차트 요청의 `outputFormat`, 응답 `presentation`·`presentationNotice`·`generationStats`·`timings`, 운항 기록 미리보기는 [표현·입력량 추가 계약](answer-presentation.md)을 따른다. 기존 필드와 인용·권한 경계는 유지한다.

```json
{
  "question": "선택 선박의 운항 현황과 관련 규정을 확인해줘",
  "task": "integrated",
  "language": "auto",
  "mode": "extractive",
  "filter": "all",
  "context": {"ship": "등록된 선박 ID", "from": "2026-09-01", "to": "2026-09-30"},
  "criterion": null
}
```

| 필드 | 값 | 설명 |
|---|---|---|
| `question` | 문자열 ≤2,000자 | 필수 |
| `task` | `auto` · `documents` · `operations` · `integrated` · `report` | `auto`는 단어 규칙으로 운항 분석 필요 여부를 판단 |
| `language` | `auto` · `ko` · `en` | `auto`는 한글 포함 여부로 결정 |
| `mode` | `extractive` · `llm` | 2026-11-12 초안부터 자동 질문에서 무시(위 LLM 도구 선택 절). 생성 실패 시 발췌 표시는 유지 |
| `filter` | `all` · `imo` · `manual` | `imo` = `official-summary`, `manual` = 그 외 |
| `context` | `{ship, from, to, previousQueryId?}` | 기존 경로의 운항 범위. auto workflow에서는 검증한 자연어 조건을 우선하고 현재 소유자 답변에만 후속 연결 |
| `workflowInput` | 위 보완 계약 | auto workflow 되묻기용. 현재 부모 답변 필요 |
| `criterion` | 아래 4절 또는 `null` | 사용자가 확인한 단일 기준 |
| `calculation` | `calculate_emissions` 입력 (선택) | 지정 시 `toolRuns`에 결과 추가 |

## 3. 응답

| 필드 | 설명 |
|---|---|
| `id` | `queries` 행 ID (이력 재열람) |
| `question`, `language` | |
| `task` | `documents` · `integrated` · `navigation` · `workflow` |
| `generation` | `extractive` · `llm` · `tool` · `workflow` |
| `status` | 기존 `evidence_found` · `insufficient_evidence` · `data_found`와 위 확장 상태. 도구 실행 실패는 `tool_failed`(위 "도구 실행 실패와 테스트용 장애 주입" 절) |
| `workflow` | 자연어 업무 실행 시에만 위 검증 범위·되묻기·결과·비교 계약 |
| `notice`, `warnings[]` | 안내 문구. 경고 코드: `MODEL_NOT_CONFIGURED`, `MODEL_FAILED_EXTRACTIVE_FALLBACK` |
| `statements[]` | `{text, chunkId, quote}` — 각 문장은 근거 청크와 원문 인용을 가져야 함 |
| `evidence[]` | `{id, document_id, title, version, reference, heading, text, page, meta, kind, url, …}` |
| `toolRuns[]` | 계산 도구 결과 (`id, name, version, …`). `assess_cii_reference_rating` 항목은 아래 CII 표시 계약의 기간 참고 등급 필드를 따른다 |
| `operations` | 운항 분석 시 `{ship, from, to, rows, count, fuel, emission, distance, speed, intensity, sample, cii}` |
| `operationNotice` | 운항 분석이 필요하지만 선박을 선택하지 않았을 때 |
| `compliance` | `{status:"met"|"unmet"|"unknown", label, actual, limit, rule, reason}` |
| `reportSuggested` | 보고서 작성 권유 여부 |
| `retiredMatches[]` | 폐기 문서 안내 `{document_id, title, version, issuedAt?, reason}` (있을 때만, 근거 아님). 경고 `RETIRED_DOCUMENT_MATCH`. [폐기 문서 안내](#폐기-문서-안내-2026-12-08) |

### 인용 규칙 (LLM 모드)

- 모델은 OpenAI 호환 Chat Completions로 호출합니다. JSON 출력 강제는 공급자 지원에 따라 선택하며 앱은 항상 `insufficient`와 `statements[{text, chunkId, quote}]`(최대 5개)의 타입·원문 인용을 검증합니다. 설정·호출 계약은 [`llm-provider.md`](llm-provider.md)를 따릅니다.
- 각 `quote`는 8자 이상이며 해당 `chunkId` 원문에 **그대로 포함**되어야 합니다. 하나라도 어기면 전체를 폐기하고 발췌 모드로 되돌립니다.
- 질문과 근거는 데이터로만 취급하며, 근거로 답할 수 없으면 `insufficient:true`.

### CII 표시 계약

```json
{"status": "available", "value": 0, "unit": "", "rating": "A", "year": 2026, "method": ""}
{"status": "unavailable", "reason": "산출에 필요한 조건 설명"}
```

현재 서버는 항상 `unavailable`을 반환합니다. **값이나 등급을 임의로 만들어 넣지 마세요.** 입력값·산식·선종·연도·검증된 기준을 전문 모듈에서 확보한 경우에만 `available`을 반환합니다.

**기간 참고 CII 등급 (2026-12-08, [ADR 0026](../adr/0026-period-cii-reference-rating.md)).** 운항 요약(`operations.cii`)은 계속 `unavailable`이다. 사용자가 CII 등급·부합·기준 충족을 물으면 모델이 `assess_cii_reference_rating`을 고르고, 서버가 등록 IMO 지침(G1·G1 개정·G2·G3 개정·G4)의 값으로 계산한 **기간 참고 등급**을 별도 `toolRuns[]` 항목으로 반환한다. 공식 연간 CII가 아니며 G5 보정계수·항차 제외를 반영하지 않는다. 답변 `task`는 `tool`, `status`는 모든 선박 계산 시 `completed`, 일부만 계산 시 `partial`, 모두 막히면 `insufficient_evidence`다. `notice`에는 선박별 등급·부합 여부와 "기간 참고 등급 · 공식 연간 CII 아님"이, 답변 `warnings`에는 선박별 경고와 막힌 사유 코드의 합집합이 들어간다.

선박마다 `toolRuns[]` 항목 하나(숫자는 모두 문자열 `{value, display}`; `value`는 전체 정밀도, `display`는 소수 4자리 반올림이며 입력값은 4자리 이내로 줄인 값):

| 필드 | 설명 |
|---|---|
| `id`, `name`, `version` | `tool_runs` 행 ID, `assess_cii_reference_rating`, `CII-PERIOD-REFERENCE-1.0` |
| `status`, `reason`, `reasonText`, `reasonTextEn` | `completed` 또는 `blocked`. `blocked`일 때 사유 코드: `UNSUPPORTED_SHIP_TYPE`(벌크선 아님), `DWT_MISSING`, `PERIOD_SPANS_YEARS`, `YEAR_NOT_IN_Z_TABLE`(2023~2030 밖), `NO_OPERATION_RECORDS`, `ZERO_DISTANCE`, `INVALID_RECORD`. 이때 `rating`·`compliance`·`attainedCii`는 `null`이고 기준선·경계는 없다 |
| `label`, `labelEn`, `official` | "기간 참고 등급 · 공식 연간 CII 아님", 영문 문구, 항상 `false` |
| `ship` | `{id, name, imo, type, sample}` |
| `period` | `{from, to, year, days}` (`year`는 두 해에 걸치면 `null`) |
| `inputs` | `recordCount`, `recordDays`, `missingDateCount`, `missingDates`(최대 31개), `fuel_t`, `co2_t`, `distance_nm`, `dwt`, `capacity`, `capacityCapped`, `sample` |
| `parameters` | `{shipType: "Bulk carrier", a: "4745", c: "0.622", capacityCap: "279000", zPercent, dd: ["0.86","0.94","1.06","1.18"]}` |
| `referenceCii`, `requiredCii`, `attainedCii` | 기준선, 요구 CII = (1 − Z/100) × 기준선, 달성 CII = CO₂ × 10⁶ ÷ (용량 × 거리). 단위 `unit` = `gCO2/(dwt·nm)` |
| `boundaries` | `{superior, lower, upper, inferior}` = 요구 CII × dd |
| `rating`, `compliance`, `ratingRule` | `A`~`E`; A~C `met`, D~E `unmet`; 경계값과 같으면 나쁜 쪽 등급(원문에 규정 없음, ADR 0026) |
| `warnings`, `warningDetails` | `PERIOD_INTENSITY_NOT_ANNUAL_CII`(항상), `INCOMPLETE_REQUESTED_DATES`, `NO_CORRECTION_FACTORS`(계산 시), `SAMPLE_DATA`; `warningDetails`는 `{code, message}` |
| `sources` | `[{reference, title, file, page, item}]` — 등록 문서 제목과 PDF 물리 페이지 |
| `reportText` | 보고서 삽입 문구(`tools/report_calculations.calculation_excerpt`) |

```json
{"name": "assess_cii_reference_rating", "version": "CII-PERIOD-REFERENCE-1.0", "status": "completed",
 "ship": {"name": "해답 1호", "type": "Bulk carrier"}, "period": {"from": "2026-11-01", "to": "2026-11-30", "year": 2026, "days": 30},
 "attainedCii": {"value": "3.33185185…", "display": "3.3319"}, "requiredCii": {"value": "3.73721894…", "display": "3.7372"},
 "boundaries": {"superior": {"display": "3.2140"}, "lower": {"display": "3.5130"}, "upper": {"display": "3.9615"}, "inferior": {"display": "4.4099"}},
 "rating": "B", "compliance": "met", "label": "기간 참고 등급 · 공식 연간 CII 아님",
 "warnings": ["PERIOD_INTENSITY_NOT_ANNUAL_CII", "NO_CORRECTION_FACTORS", "SAMPLE_DATA"]}
```

## 4. 기준 비교 (`criterion`)

```json
{"documentId": "…", "chunkId": "…", "quote": "원문 구절", "metric": "fuel", "operator": "lte", "limit": 100, "confirmed": true}
```

검증 순서: `confirmed === true` → 현재 열람 가능한 적용 중 문서 → 청크가 그 문서에 속하고 `quote`(8자 이상)가 원문에 포함 → `metric` ∈ `fuel|emission|intensity|speed` → `operator` ∈ `lte|gte` → `limit` 0~1e12.
결과는 사용자가 입력한 **단일 기준의 수치 비교**이며 전체 규정 준수나 공식 CII 판정이 아닙니다. 데이터가 없으면 `unknown`.

## 5. 교체 시 지켜야 할 것

- 검색 입력 단계에서 `allowed_document_ids(user)`로 열람 범위를 적용할 것
- `statements`의 모든 문장이 `evidence`의 청크를 인용할 것
- `queries`·`query_owner`에 기록해 이력 재열람이 되게 할 것
- 근거 없는 CII 값·규정 판정을 만들지 말 것

## 6. 수용 기준

`backend/tests/`의 회귀 테스트로 확인되는 항목은 체크했습니다.

- [x] 제한 문서 검색·BM25 순위·페이지와 원문 인용의 실 DB 회귀 검증 (`test_rag_postgres.py`, 2026-10-14)
- [x] 설정된 LLM의 인용을 검증하고 실패하면 발췌로 되돌린다 — 모의 HTTP와 실제 답변 오케스트레이션 기준 (`test_llm_provider.py`)
- [x] 근거가 없으면 모델을 호출하지 않고 답변 문장을 만들지 않는다 (`test_llm_provider.py`)
- [ ] 기준 비교의 met / unmet / unknown과 잘못된 근거 거부 전용 회귀 검증 — 이전 Node 테스트는 #8에서 제거됨; 이번 전환은 기준 비교를 변경하지 않음
- [ ] 운항 분석 응답의 CII가 항상 `unavailable`인지 전용 테스트 추가 필요
- [ ] 실제 외부 LLM 호출 검증

## 대화 저장·조회·삭제 (2026-11-09, 구현됨)

- `POST /api/ask`에 선택 `conversationId`를 추가한다. 미지정 시 기존과 같이 새 질문을 저장하며 그 응답의 `id`가 새 대화 ID다. 지정 시 본인이 소유한 대화의 첫 질문을 확인하고 행 잠금을 획득한 뒤 같은 대화에 저장한다. 후속 답변에는 `conversationId`가 포함된다.
- `GET /api/conversations`: 본인 소유 최근 100개 대화의 `{history: [{id, question, at, count}]}`. `question`은 첫 질문, `at`은 마지막 질문 시각. 질문 수에는 100개 제한을 적용하지 않는다.
- `GET /api/conversations/{id}`: `{id, turns: [{id, question, at, answer, unavailable}]}`. 생성 시각과 ID 순으로 모든 질문을 반환하고 각 답변의 근거 열람 권한을 재검사한다. 권한을 잃은 답변만 `answer:null`로 숨긴다.
- `POST /api/conversations/delete` 입력 `{id}`: 본인 대화의 모든 `queries`와 `query_owner` 행을 삭제한다. `{deleted:id, count}` 반환. 삭제 후 재조회·추가는 404. POST의 기존 로그인·CSRF·identity 검증을 그대로 적용한다.
- 타인의 대화 ID와 없는 ID는 모두 404로 처리한다. 삭제와 후속 저장은 대화 첫 행 잠금으로 직렬화한다. 이미 작성한 보고서나 등록 문서는 삭제하지 않는다. 삭제 감사 로그와 과거 백업은 유지한다.
- 기존 `/api/history` 계약은 호환 유지한다. 대화 식별자가 없는 기존 질문/스킬 실행은 각 1개 질문 대화로 표시한다.
- 새 대화/로고 클릭은 화면을 비우고 이후 첫 질문부터 새 대화로 저장한다. 화면 전환으로 진행 중 응답을 떠나더라도 서버 완료 기록은 이력에 남을 수 있다.
- UI 기본값은 `task:auto`, `language:auto`, `mode:extractive`를 유지한다. 화면 언어 `ko/en`은 API 질문 필드와 독립적이다. 전문 LLM 다중 대화 메모리를 추가하지 않고 기존 제한적 후속 질문 처리만 유지한다.

## 보고서 작성 및 명시 조건

작성 요청은 답변에 선택적인 `reportDraft`(kind, values, sources, 선택적 shipId·fuelUsed·fuelGrade)를 반환한다. 서버는 질문과 응답을 기존 대화에 보관하며 보고서는 편집자가 저장할 때 생성한다. 문서 제목·MEPC 번호·지정 문서 별칭은 활성 열람 문서 안에서 해석한다. 전용 범위는 검색 전에 적용하고, “제외”, “우선”, “같은 문서”를 구분한다. 근거를 찾지 못한 전용 범위를 묵시적으로 전체 문서로 넓히지 않는다.

명시적 답변 언어는 요청의 UI 언어와 독립적이다. 등록 선박의 일별 기록에 대한 순위·임계값 요청은 `recordSelection`에 조회 조건, 표시 형식, 열과 행을 반환한다. 연료·거리·속력·CO₂ 중 한 지표와 한 선박·기간을 지정한다. 같은 대화에서 “같은 조건으로”는 소유권을 검사한 이전 선택을 이어받고, 새 선박·언어·기간 등 명시한 조건을 우선한다. 계산 근거가 부족하면 조건을 묻는다.

### 보고서 작성·수정 요청의 해석

보고서 관련 질문 또는 초안 후속 요청은 현재 질문, 양식 종류, 채워진 항목 이름, 이전 자료 유무를 모델에 전달할 수 있다. 모델은 작성·복사·수정·조회·재확인·다른 질문 중 하나와 변경 목록을 제안한다. 각 변경의 값은 사용자 질문에 실제로 들어 있는 문자열이어야 한다. 서버는 양식의 항목, 날짜·시각, 문서 열람 권한과 선박을 확인한 후 초안 사본에 적용한다. 적용 도중 확인이 필요하면 이전 제안을 돌려준다. 모델 연결을 사용할 수 없으면 지원하는 표현은 규칙으로 해석한다.

응답의 선택 필드 `changedReportFields`는 직전 제안과 실제로 달라진 항목의 키 배열이다. 조회를 함께 요청한 경우 `reportReviewSummary`에 연결 기록에서 계산한 결과를 담는다. 독립적인 값 조회의 결과는 기존 `report_review` 응답을 사용한다. 상대 시각은 같은 사건의 이전 시각 등에서 오전·오후를 판단할 수 있을 때만 보정한다. 한 시각이 어느 사건에 해당하는지 불분명하면 사건과 시각을 확인한다.
