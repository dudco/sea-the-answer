# 최종 평가 대비 기능 추가 3건

- 상태: 진행 중
- 작성: 윤영채 · 2026-12-08
- 담당: 윤영채(검토·병합), Claude(구현)
- 목표 일자: 최종 평가 측정 전
- 관련: 최종보고서 5.3.2 테스트 케이스(FUNC-06, RELI-02, EXTRA-01), [`specs/integrated-answer.md`](../specs/integrated-answer.md), ADR 0026(작성 예정)

## 1. 배경과 목표

최종보고서 5.3.2의 평가 케이스 중 세 개는 현재 코드로는 측정할 수 없거나 불합격이 확정적이다.

- RELI-02: 도구 실행 중 예외가 나면 처리하는 곳이 없어 서버 오류(500)로 끝나고, 도구 실패를 재현할 수단도 없다.
- FUNC-06: 폐기(`retired`) 문서는 검색 후보와 두 색인에서 모두 빠진다. 사용자가 구버전 내용을 물어도 그 문서가 폐기됐다는 안내가 없다.
- EXTRA-01: 운항 지표와 규정을 연계한 부합 판정이 없다. 운항 요약의 `cii`는 항상 `unavailable`이다.

세 기능을 추가해 위 케이스를 실제로 측정할 수 있게 한다.

## 2. 범위

- 포함
  - P4 테스트 전용 장애 스위치와 도구 실패 처리
  - P5 폐기 문서 안내
  - P6 기간 참고 CII 등급 도구(벌크선)
- 제외
  - 운항 기록의 단위 오류 검증(RELI-02의 한 시나리오, 별도 과제)
  - 벌크선 외 선종의 CII 참고 등급
  - 공식 연간 CII 산정, G5 보정계수·항차 제외 반영

## 3. 단계

각 기능은 별도 브랜치·워크트리에서 병렬로 구현하고 기능별 PR로 병합한다.

### P4 — 테스트 전용 장애 스위치와 도구 실패 처리 (`feature/tool-failure-handling`)

- [x] `HAEDAP_ENV=test`일 때만 `HAEDAP_FAULT_INJECTION=tool_execution`을 읽어 데이터 도구 실행 직전에 실패를 일으킨다. 그 외 환경에서는 무시하고, 켜져 있으면 시작 시 경고 로그를 남긴다.
- [x] 통합 질문의 도구 실행(`question_router`의 `tool_dispatch.run`)에서 나는 예외를 잡아 `status: "tool_failed"`, 경고 `TOOL_EXECUTION_FAILED`, 안내 문구로 응답한다. 수치·`toolRuns`는 만들지 않는다.
- [x] `routing.toolCalls`에 실패 상태와 오류 코드를, 감사 로그와 서버 로그에 사유를 남긴다.
- [x] `compose.yaml` backend 환경 변수 두 개 추가(기본값 빈 값), 프런트에 `tool_failed` 경고 표시.
- 완료 조건: 단위 테스트(스위치 환경 제한, 실패 응답에 수치 없음, 감사 로그 기록) 통과, 명세 갱신.

### P5 — 폐기 문서 안내 (`feature/retired-document-notice`)

- [x] 질문에 폐기 문서의 제목·식별 번호가 있으면, 사용 중인 문서로 답하고 그 문서가 폐기 상태임을 안내한다.
- [x] 사용 중인 문서에서 근거를 찾지 못하면, 같은 열람 범위의 폐기 문서 청크를 DB에서 키워드 겹침으로 찾아 "폐기된 문서 X(버전, 발행일)에 관련 내용이 있음"을 안내한다.
- [x] 폐기 문서 내용은 답변 근거(`evidence`)로 쓰지 않는다. 응답에 `retiredMatches`와 경고 `RETIRED_DOCUMENT_MATCH`를 추가한다.
- 완료 조건: 두 경우의 안내, 권한 밖 폐기 문서 비노출, 근거 미사용 테스트 통과, 명세 갱신.

### P6 — 기간 참고 CII 등급 도구 (`feature/cii-reference-rating`)

- [x] 도구 `assess_cii_reference_rating`(선박 최대 2척, 기간)을 등록한다. 앱 운항 기록으로 Decimal 계산한다.
- [x] 달성 CII = Σ(연료×배출계수)×10⁶ ÷ (용량×총 항해거리). 용량은 DWT, 279,000 DWT 이상은 279,000.
- [x] 기준선 MEPC.353(78) p.4, 감축률 Z MEPC.400(83) p.2, 등급 경계 MEPC.354(78) p.6. 파라미터마다 문서명·물리 페이지를 결과에 담는다.
- [x] 등급 A~E, A~C는 `met`, D~E는 `unmet`. "기간 참고 등급 · 공식 연간 CII 아님"과 관련 경고를 표시한다.
- [x] 벌크선 외 선종, 두 해에 걸친 기간, 2023~2030년 밖, 기록 없음은 값 대신 사유를 반환한다.
- [x] 프런트 결과 카드, 보고서 삽입 문구, 도구 선택 평가 사례를 추가한다.
- [x] ADR 0026을 작성하고 `specs/integrated-answer.md`의 도구 표와 CII 절을 고친다.
- 완료 조건: 테스트 선박 값(1호 3.3319 → B, 2호 5.3418 → E), 경계값, 막는 경우의 테스트 통과.

### 통합 확인

- [ ] 세 PR 병합 후 서버에서 backend·frontend를 다시 빌드하고 기능별 동작을 확인한다.
- [x] `docs/changelog.md`에 실제 수행한 검증을 기록한다.

## 4. 영향 받는 파일·문서

| 경로 | 변경 |
|---|---|
| `backend/api/question_router.py` | P4 도구 실패 처리, P5 문서 지정 경로 |
| `backend/api/fault_injection.py` | P4 신규 |
| `backend/api/store/answers.py`, `store/documents.py` | P5 근거 부족 시 폐기 문서 조회 |
| `backend/tools/cii_reference.py`, `registry.py`, `schemas.py`, `execution.py`, `report_calculations.py` | P6 |
| `frontend/src/views/views.jsx` | P4·P5 안내, P6 결과 카드 |
| `compose.yaml`, `.env.example` | P4 환경 변수 |
| `docs/specs/integrated-answer.md`, `docs/adr/0026-*.md`, `docs/changelog.md` | 계약·결정·검증 기록 |

## 5. 위험과 대응

| 위험 | 대응 |
|---|---|
| 세 브랜치가 `views.jsx`·`question_router.py`·문서 색인을 함께 고쳐 충돌 | 기능별 변경 범위를 작게 유지하고, 병합 순서(P4 → P6 → P5)대로 리베이스 |
| 모델이 CII 질문에 기존 MRV 참고 도구를 고름 | 도구 설명을 구분하고 도구 선택 평가 사례로 확인 |
| CII 참고 등급이 공식 등급으로 오해됨 | 결과·화면·보고서 문구에 "공식 연간 CII 아님"을 항상 표시 |
| 장애 스위치가 운영에서 켜짐 | `HAEDAP_ENV=test`가 아니면 무시, 켜지면 경고 로그 |

## 6. 열린 질문

- 없음 (지원 선종은 벌크선, 폐기 문서는 안내 방식으로 결정)

## 7. 진행 기록

- 2026-12-08: 계획 작성, 지원 선종(벌크선)·폐기 문서 안내 방식 결정.
- 2026-12-08: 세 기능을 PR #45로 병합. 서버(qwen3.6:35b)에서 도구 선택 평가 28/29, CII 사례 3/3 일치. 불일치 1건(`status-all` → `list_workspace_items`)은 기존 사례다.
- 2026-12-09: 서버 화면 확인. P4는 실패 배지·`FAULT_INJECTED_TOOL_EXECUTION` 안내·CO₂ 카드 없음·`calculate_emissions (실패)`·시스템 로그 "도구 실행 실패" 기록을 확인했고, 스위치를 끈 뒤 같은 질문에서 CO₂ 15.570 t·31.140 gCO₂/(DWT·nm)로 돌아왔다. P5 경우 A는 안내와 현재 문서 기준 답변을 확인했으나, 답변 문장이 폐기 문서를 주어로 썼다. 경우 B는 두 질문이 `report_forms`로 잘못 선택됐고, 문서 답변으로 간 질문은 검색 후보 5건이 있어 키워드 안내 조건(후보 없음)이 실행되지 않았다. 세 가지를 `fix/retired-notice-followups`에서 고쳤다(근거 부족 조건, 모델에 폐기 문서 전달, 플래너 규칙·평가 사례). 서버 반영 뒤 경우 B와 도구 선택 평가를 다시 확인한다. P6 결과 카드는 테스트 선박 등록 뒤 확인한다.
- 2026-12-09: PR #47 반영 뒤 서버 확인. P5 경우 B 키워드 안내, 경우 A 문구(폐기 문서를 주어로 쓰지 않음), 사용 중 복구 뒤 점검표 재검색을 확인했다. 도구 선택 평가 32/32. 남은 항목은 P6 결과 카드(테스트 선박 등록 후)다.
