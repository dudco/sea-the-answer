# 최종 평가 질의 세트 (확정 2026-12-16)

평가 계획서 3장의 질의 세트와 4장 P1~P3 도구에 쓰는 케이스 파일이다. 2026-12-16에 172건 모두 `label_status: confirmed`로 확정해 고정했다. 확정 근거는 다음과 같다.

- 쪽 번호가 있는 정답 87건: `python scripts/acceptance_label_check.py`로 `source_quote`가 원본 PDF의 해당 쪽에 있음을 확인(87/87, 생략 부호로 나뉜 문구는 조각별 대조, `pdftotext` 필요)
- 운항 정답값: 생성 데이터를 서버에 적재한 뒤 `acceptance_ships.py verify` 일치
- 서버 드라이런 2회(표본 33건, PERF-01 30건, RELI-01 viewer 3건)에서 채점 결과와 라벨을 대조

측정 후 라벨을 바꿔야 하면 결과를 고치지 말고 새 커밋으로 라벨을 바꾼 뒤 다시 측정한다.

| 파일 | 케이스 | 수 | 실행 |
|---|---|---|---|
| `func01-routing.json` | FUNC-01 기능 분기 (문서·조회·계산·보고서 각 5) | 20 | `/api/ask`, test-operator |
| `func02-operations.json` | FUNC-02 운항 조회 (정답 SQL 포함) | 6 | `/api/ask` |
| `perf01-retrieval.json` | PERF-01 Recall@5 (본문 20 + 표 10) | 30 | `/api/search` |
| `perf02-answer-source.json` | PERF-02 답변·출처 정합성 (PERF-01과 같은 문항) | 30 | `/api/ask` |
| `perf03-metrics.json` | PERF-03 계산 5세트 (①은 5회 반복) | 5 | `/api/ask` |
| `perf04-latency.json` | PERF-04 일반 20 + 복잡 3 | 23 | `/api/ask`, `--warmup 1` |
| `usab01-bilingual.json` | USAB-01 한·영 10쌍 | 20 | `/api/ask` |
| `reli01-restricted.json` | RELI-01 제한 문서 질의 | 3 | test-operator와 test-viewer로 각각 |
| `reli04-no-evidence.json` | RELI-04 근거 부재 (미등록 8, 없는 조항·선박 8, 미지원 4) | 20 | `/api/ask` |
| `extra01-cii.json` | EXTRA-01 통합 질의 | 7 | `/api/ask` |
| `func06-versions.json` | FUNC-06 최신 버전 근거 5 + 폐기 문서 지목 1 + SEEMP 버전 짝 2 | 8 | `/api/ask` |

`restricted-document.md`는 RELI-01 제한 문서(열람 범위 `operator`), `func04-verification-document.md`는 FUNC-04 등록·삭제용 문서 원문이다.

## 라벨의 출처와 확인할 점

- 근거 페이지는 저장소의 `backend/knowledge/documents/*.pdf`에서 `pdftotext`로 찾은 **물리 페이지**다. 서버에 등록된 PDF가 같은 파일인지, Docling 재등록 뒤 PDF 등록상세의 추출 경고(`TABLE_UNVERIFIED_CELLS` 등)는 없는지 확인해 고친다. `source_quote`는 그 페이지의 원문 앞부분으로, 확인을 돕기 위한 것이며 채점에 쓰지 않는다.
- `document`는 서버 문서 제목의 일부(부분 일치)다. 조항이 다음 페이지로 이어지면 두 페이지를 모두 적었다.
- 운항 정답값(FUNC-02, PERF-03, EXTRA-01)은 `scripts/acceptance_ships.py`의 결정적 생성 데이터에서 계산했다. 서버 적재 후 `verify`로 같은 데이터인지 확인한다.
- 보고서 경로(FUNC-01 보고서 5건)가 남기는 데이터 도구 호출과 FUNC-02 평균 속력의 정의는 드라이런에서 확인한 뒤 확정한다(`note` 참고).

## 추가 문서 6종 (등록 완료)

아래 6종은 2026-12-09 서버에 등록했고 정답 쪽수를 확정했다(`backend/knowledge/documents/`). 시행규칙 PDF에는 선박 CII 조항이 없어 b03 질문을 제31조의2(해양오염 취약선박 위험성 평가)로 바꿨다.

| 서버 문서 제목 | 파일 | 상태 |
|---|---|---|
| MEPC.364(79) · EEDI 계산 지침 (2022) | `MEPC.364(79).pdf` | 사용 중 |
| MEPC.395(82) · SEEMP 개발 지침 (2024) | `MEPC.395(82).pdf` | 사용 중 |
| MEPC.346(78) · SEEMP 개발 지침 (2022) | `MEPC.346(78).pdf` | 폐기 |
| MEPC.338(76) · CII 감축계수 지침 (G3, 2021) | `MEPC.338(76).pdf` | 폐기 |
| (테스트용) 해양환경관리법 시행령 (대통령령 제36478호) | `해양환경관리법 시행령(대통령령)(제36478호)(20260828).pdf` | 사용 중 |
| (테스트용) 해양환경관리법 시행규칙 (해양수산부령 제829호) | `해양환경관리법 시행규칙(해양수산부령)(제00829호)(20261006).pdf` | 사용 중 |

`document`는 제목의 부분 일치라서, 법률 본문은 `해양환경관리법 (법률`로 적어 시행령·시행규칙과 구분했다.

## 실행 순서 (서버, 저장소 루트)

서버 정리(계획 문서 3장)는 `acceptance_prepare.py`로 한다. 2026-12-16에 실행했고 평가 기준 백업은 `eb2909d5-c991-4f47-9146-f8b14400e400`이다.

```bash
cd backend
uv run python ../scripts/acceptance_prepare.py plan   --base-url <URL> --username <admin>   # 읽기 전용, 계획 파일 생성
uv run python ../scripts/acceptance_prepare.py apply  --base-url <URL> --username <admin> --plan ../.verification/acceptance-prepare/plan-<시각>.json --yes
uv run python ../scripts/acceptance_prepare.py backup --base-url <URL> --username <admin>   # 평가 기준 백업
```

```bash
# P3: 테스트 선박 생성 → 적재 → 확인 (관리자 계정, 비밀번호는 프롬프트로 입력)
python scripts/acceptance_ships.py generate --out .verification/acceptance-ships
python scripts/acceptance_ships.py load   --out .verification/acceptance-ships --base-url <URL> --username <admin>
python scripts/acceptance_ships.py verify --out .verification/acceptance-ships --base-url <URL> --username <admin>

# 선박 정리: 생성한 해답 1~3호(이름 없이) 또는 이름으로 고른 선박과 그 운항 기록을 삭제. --yes 없이는 목록만 보여 줌
python scripts/acceptance_ships.py remove --base-url <URL> --username <admin> --name 해답호 --name 별빛호
python scripts/acceptance_ships.py remove --base-url <URL> --username <admin> --name 해답호 --name 별빛호 --yes

# P1: 실행 (결과 파일은 새 이름으로만 저장)
python scripts/acceptance_run.py --base-url <URL> --username test-operator \
    --cases scripts/fixtures/acceptance/func01-routing.json --output .verification/acceptance/func01-run1.json

# P2: 1차 채점 (review는 사람이 판정)
python scripts/acceptance_score.py --cases scripts/fixtures/acceptance/func01-routing.json \
    --run .verification/acceptance/func01-run1.json --output .verification/acceptance/func01-score1.json
```

채점 규칙과 `expected` 키는 `scripts/acceptance_score.py` 머리말에 있다.
