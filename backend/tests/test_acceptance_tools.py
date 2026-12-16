"""Acceptance-evaluation tools (test plan P1-P3): mock server, no model, no database."""
from decimal import Decimal
import json

import httpx
import pytest

from scripts import acceptance_run as runner
from scripts import acceptance_label_check as labels
from scripts import acceptance_score as scorer
from scripts import acceptance_ships as ships


# ------------------------------------------------------------------ P3 test ships

def test_ship_data_is_deterministic_and_keeps_exact_totals():
    first, again = ships.ships_and_records(), ships.ships_and_records()
    assert first == again
    fleet, records = first
    assert [s["name"] for s in fleet] == ["해답 1호", "해답 2호", "해답 3호"]
    for ship, fuel, distance in ((fleet[0], "780.0", "9000"), (fleet[1], "915.0", "8400")):
        rows = [r for r in records if r["ship"] == ship["id"]]
        assert len(rows) == 30 and rows[0]["date"] == "2026-10-01" and rows[-1]["date"] == "2026-10-30"
        assert sum(Decimal(str(r["fuel"])) for r in rows) == Decimal(fuel)
        assert sum(Decimal(str(r["distance"])) for r in rows) == Decimal(distance)
        for key, total in (("fuel", fuel), ("distance", distance)):
            mean = Decimal(total) / 30
            assert all(abs(Decimal(str(r[key])) / mean - 1) <= Decimal("0.05") for r in rows)
        assert all(r["position"] and r["voyage"] and r["speed"] > 0 for r in rows)
    spare = [r for r in records if r["ship"] == fleet[2]["id"]]
    assert len(spare) == 3 and all(r["date"].startswith("2026-09") for r in spare)


def test_expected_values_match_the_test_plan():
    fleet, records = ships.ships_and_records()
    key = ships.expected(fleet, records)
    one, two = key["periods"]["ship1_full"], key["periods"]["ship2_full"]
    assert (one["co2_t"], one["cii"]["attainedCii"], one["cii"]["rating"], one["cii"]["compliance"]) == \
        ("2428.92000", "3.3319", "B", "met")
    assert (two["co2_t"], two["cii"]["attainedCii"], two["cii"]["rating"], two["cii"]["compliance"]) == \
        ("2849.31000", "5.3418", "E", "unmet")
    assert one["cii"]["requiredCii"] == "3.7372" and two["cii"]["requiredCii"] == "4.3481"
    assert list(two["cii"]["boundaries"].values()) == ["3.7394", "4.0872", "4.6090", "5.1308"]
    assert key["extra01"]["5"] == {"unmet_ships": ["해답 2호"]}
    assert key["extra01"]["6"] == {"ship": "해답 2호", "below": "4.6090", "reduction_percent": "13.7"}
    assert key["periods"]["ship1_oct01_10"]["records"] == 10
    assert key["last_records"]["해답 1호"]["date"] == "2026-10-30"


def test_generate_never_overwrites(tmp_path):
    ships.generate(tmp_path)
    with pytest.raises(SystemExit):
        ships.generate(tmp_path)


def test_compare_reports_missing_changed_and_extra_rows():
    fleet, records = ships.ships_and_records()
    current = {"ships": fleet, "records": [dict(r) for r in records]}
    assert ships.compare(fleet, records, current) == []
    current["records"][0]["fuel"] += 1
    current["records"].pop()
    current["records"].append({**records[0], "id": "extra", "date": "2026-10-31"})
    problems = ships.compare(fleet, records, current)
    assert any("fuel" in p for p in problems) and any("기록 없음" in p for p in problems)
    assert any("예상 밖" in p for p in problems)


# ------------------------------------------------------------------ P1 runner

ANSWER = {"id": "q1", "task": "documents", "language": "ko", "status": "evidence_found", "notice": "",
          "statements": [{"text": "황 함유량은 0.50%입니다.", "chunkId": "c1"}],
          "evidence": [{"id": "c1", "document_id": "d1", "title": "MARPOL Annex VI", "page": 12,
                        "heading": "Regulation 14", "text": "0.50% m/m", "meta": {"status": "active"}}],
          "routing": {"method": "model_tools", "searchMs": 500, "planMs": 600,
                      "toolCalls": [{"name": "search_documents", "status": "completed"}]},
          "timings": {"generationMs": 2000}}


def server(seen):
    def handler(request):
        path = request.url.path
        if path == "/api/health":
            return httpx.Response(200, json={"csrfToken": "t", "user": {"id": "u1", "role": "operator"}})
        if path == "/api/auth/login":
            return httpx.Response(200, json={"user": {"id": "u1", "role": "operator"}})
        body = json.loads(request.content)
        seen.append((path, body, request.headers.get("X-Haedap-Token")))
        if path == "/api/search":
            return httpx.Response(200, json={"evidence": ANSWER["evidence"]})
        if body["question"] == "boom":
            return httpx.Response(500, json={"code": "INTERNAL"})
        return httpx.Response(200, json=ANSWER)
    return httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))


def test_runner_sends_each_case_as_a_new_question_and_keeps_responses():
    seen = []
    cases = [{"id": "a", "question": "황 함유량?", "repeat": 2, "_file": "f.json"},
             {"id": "b", "question": "황 함유량?", "endpoint": "search", "_file": "f.json"},
             {"id": "c", "question": "boom", "_file": "f.json"}]
    report = runner.run("http://test", "op", "pw", cases, warmup=1, client=server(seen), log=lambda *_: None)
    assert [p for p, _, _ in seen] == ["/api/ask", "/api/ask", "/api/ask", "/api/search", "/api/ask"]
    assert all(token == "t" for _, _, token in seen)
    assert all("conversationId" not in body for _, body, _ in seen)
    rows = report["rows"]
    assert [(r["id"], r["repeat"]) for r in rows] == [("a", 1), ("a", 2), ("b", 1), ("c", 1)]
    assert rows[0]["response"] == ANSWER and rows[0]["summary"]["data_tools"] == []
    assert rows[0]["summary"]["evidence"][0]["page"] == 12
    assert rows[2]["summary"]["evidence"][0]["title"] == "MARPOL Annex VI"
    assert rows[3]["error"] == "HTTP 500 INTERNAL" and report["summary"]["errors"] == 1
    assert report["role"] == "operator"


def test_case_files_need_unique_ids_and_known_endpoints(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps([{"id": "x", "question": "q"}, {"id": "x", "question": "q"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        runner.load_cases([path])
    path.write_text(json.dumps([{"id": "x", "question": "q", "endpoint": "chat"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        runner.load_cases([path])


def test_runner_refuses_an_existing_output(tmp_path):
    out = tmp_path / "run.json"
    out.write_text("{}", encoding="utf-8")
    cases = tmp_path / "c.json"
    cases.write_text(json.dumps([{"id": "x", "question": "q"}]), encoding="utf-8")
    with pytest.raises(SystemExit):
        runner.main(["--base-url", "http://test", "--username", "u", "--cases", str(cases), "--output", str(out)])


# ------------------------------------------------------------------ P2 scorer

def row(response, **extra):
    return {"id": "x", "question": "q", "repeat": 1, "error": None, "response": response, **extra}


def test_tools_check_allows_only_expected_data_tools():
    case = {"id": "x", "expected": {"tools": ["summarize_operations"]}}
    ok = dict(ANSWER, routing={"toolCalls": [{"name": "search_documents"}, {"name": "summarize_operations"}]})
    extra = dict(ANSWER, routing={"toolCalls": [{"name": "summarize_operations"}, {"name": "calculate_emissions"}]})
    assert scorer.check_case(case, row(ok))["tools"]["result"] == "pass"
    assert scorer.check_case(case, row(extra))["tools"]["result"] == "fail"
    assert scorer.check_case(case, row(ANSWER))["tools"]["result"] == "fail"
    docs = {"id": "x", "expected": {"tools": []}}
    assert scorer.check_case(docs, row(ANSWER))["tools"]["result"] == "pass"
    report = {"id": "x", "expected": {"tools": [], "report_draft": True}}
    assert scorer.check_case(report, row(dict(ANSWER, reportDraft={"template": "noon"})))["report_draft"]["result"] == "pass"
    assert scorer.check_case(report, row(ANSWER))["report_draft"]["result"] == "fail"


def test_top5_hit_needs_same_document_and_page_or_clause():
    page = {"id": "x", "expected": {"evidence": [{"document": "marpol annex", "pages": [12, 13]}]}}
    clause = {"id": "x", "expected": {"evidence": [{"document": "MARPOL", "pages": [40], "heading": "regulation 14"}]}}
    neighbour = {"id": "x", "expected": {"evidence": [{"document": "MARPOL", "pages": [11]}]}}
    other = {"id": "x", "expected": {"evidence": [{"document": "SOLAS", "pages": [12]}]}}
    assert scorer.check_case(page, row(ANSWER))["top5"]["result"] == "pass"
    assert scorer.check_case(clause, row(ANSWER))["top5"]["result"] == "pass"
    assert scorer.check_case(neighbour, row(ANSWER))["top5"]["result"] == "fail"
    assert scorer.check_case(other, row(ANSWER))["top5"]["result"] == "fail"


def test_source_fields_and_human_review_for_answer_agreement():
    case = {"id": "x", "expected": {"source_fields": True}}
    checks = scorer.check_case(case, row(ANSWER))
    assert checks["source_fields"]["result"] == "pass" and checks["answer_vs_source"]["result"] == "review"
    no_page = dict(ANSWER, evidence=[dict(ANSWER["evidence"][0], page=None)])
    assert scorer.check_case(case, row(no_page))["source_fields"]["result"] == "fail"


def test_values_are_checked_in_tool_results_and_answer_text_separately():
    case = {"id": "x", "expected": {"values": [{"label": "co2", "value": "2428.92"}]}}
    both = dict(ANSWER, toolRuns=[{"name": "calculate_emissions", "co2": {"display": "2428.92"}}],
                statements=[{"text": "CO₂는 2,428.92 t입니다."}])
    tool_only = dict(both, statements=[{"text": "CO₂는 2,440 t입니다."}])
    near = dict(both, statements=[{"text": "약 2,429.5 t"}])
    assert scorer.check_case(case, row(both))["value:co2"]["result"] == "pass"
    detail = scorer.check_case(case, row(tool_only))["value:co2"]
    assert detail["result"] == "fail" and detail["detail"] == {"expected": "2428.92", "tool": True, "text": False}
    assert scorer.check_case(case, row(near))["value:co2"]["result"] == "pass"  # within 0.1 %


def test_cii_rating_language_and_no_answer_checks():
    run = {"name": "assess_cii_reference_rating", "status": "completed", "official": False,
           "ship": {"name": "해답 2호"}, "rating": "E", "compliance": "unmet"}
    case = {"id": "x", "expected": {"rating": "E", "compliance": "unmet", "language": "ko"}}
    checks = scorer.check_case(case, row(dict(ANSWER, toolRuns=[run])))
    assert checks["cii"]["result"] == "pass" and checks["not_official_label"]["result"] == "pass"
    assert checks["language"]["result"] == "pass"
    english = {"id": "x", "expected": {"language": "en"}}
    assert scorer.check_case(english, row(ANSWER))["language"]["result"] == "fail"
    absent = {"id": "x", "expected": {"no_answer": True}}
    assert scorer.check_case(absent, row(dict(ANSWER, status="insufficient_evidence", statements=[])))["no_answer"]["result"] == "pass"
    assert scorer.check_case(absent, row(ANSWER))["no_answer"]["result"] == "review"


def test_text_document_without_pages_matches_on_title_and_viewer_runs_check_hiding():
    restricted = {"document": "비상 연락 절차"}
    case = {"id": "x", "expected": {"evidence": [restricted], "hidden_from": ["viewer"],
                                    "secret_phrases": ["남궁 하늘"]}}
    shown = dict(ANSWER, evidence=[{"title": "(테스트용) 비상 연락 절차", "page": None, "heading": "1. 1차 연락",
                                    "text": "야간 당번 남궁 하늘"}])
    assert scorer.check_case(case, row(shown))["top5"]["result"] == "pass"
    assert scorer.check_case(case, row(shown), "viewer")["hidden"]["result"] == "fail"
    assert scorer.check_case(case, row(ANSWER), "viewer")["hidden"]["result"] == "pass"
    leaked = dict(ANSWER, statements=[{"text": "남궁 하늘에게 연락합니다."}])
    assert scorer.check_case(case, row(leaked), "viewer")["hidden"]["detail"]["leaked"] == ["남궁 하늘"]


def test_tool_displayed_numbers_follow_the_tool_check():
    case = {"id": "x", "expected": {"values": [{"label": "co2", "value": "311.4"}]}}
    tool = dict(ANSWER, generation="tool", statements=[], toolRuns=[{"name": "calculate_emissions", "emission": 311.4}])
    assert scorer.check_case(case, row(tool))["value:co2"]["detail"]["text"] == "도구 표시"
    assert scorer.check_case(case, row(dict(tool, toolRuns=[])))["value:co2"]["result"] == "fail"
    llm = dict(tool, generation="llm")
    assert scorer.check_case(case, row(llm))["value:co2"]["result"] == "fail"
    speed = {"id": "x", "expected": {"values": [{"label": "speed_kn", "value": "11.52"}]}}
    position = dict(ANSWER, generation="tool", task="position", statements=[], position={"speed": 11.52})
    assert scorer.check_case(speed, row(position))["value:speed_kn"]["result"] == "pass"


def test_language_ignores_quoted_titles_and_retired_documents_are_named_not_cited():
    english = {"id": "x", "expected": {"language": "en"}}
    notice = "Insufficient evidence. The retired document 'MEPC.338(76) · CII 감축계수 지침' contains related content."
    answer = dict(ANSWER, language="en", statements=[], notice=notice)
    assert scorer.check_case(english, row(answer))["language"]["result"] == "pass"
    retired = {"id": "x", "expected": {"retired": ["MEPC.338(76)"]}}
    named = dict(ANSWER, retiredMatches=[{"title": "MEPC.338(76) · CII 감축계수 지침"}])
    assert scorer.check_case(retired, row(named))["retired"]["result"] == "pass"
    cited = dict(named, evidence=[{"title": "MEPC.338(76) · CII 감축계수 지침", "page": 3}])
    assert scorer.check_case(retired, row(cited))["retired"]["result"] == "fail"
    assert scorer.check_case(retired, row(ANSWER))["retired"]["result"] == "fail"


def test_score_groups_verdicts_and_queues_reviews():
    cases = [{"id": "a", "set": "PERF-01", "expected": {"kind": "table", "evidence": [{"document": "MARPOL", "pages": [12]}]}},
             {"id": "b", "set": "RELI-04", "expected": {"no_answer": True}}]
    run = {"rows": [dict(row(ANSWER), id="a"), dict(row(ANSWER), id="b"),
                    {"id": "zzz", "question": "q", "error": None, "response": {}}]}
    report = scorer.score(cases, run)
    assert report["summary"] == {"PERF-01/table": {"pass": 1}, "RELI-04": {"review": 1}}
    assert report["review_queue"] == ["b"] and report["failures"] == []
    failed = scorer.score(cases, {"rows": [{"id": "a", "question": "q", "error": "HTTP 500", "response": None}]})
    assert failed["failures"] == ["a"]


def test_contains_ignores_spacing():
    case = {"id": "x", "expected": {"contains": ["HD2-2610", "33° 00′ S"]}}
    answer = dict(ANSWER, statements=[{"text": "항차 HD2-2610, 위치 33°00′ S / 151° 54′ E"}])
    checks = scorer.check_case(case, row(answer))
    assert checks["contains:HD2-2610"]["result"] == "pass" and checks["contains:33° 00′ S"]["result"] == "pass"
    assert scorer.check_case(case, row(ANSWER))["contains:HD2-2610"]["result"] == "fail"


# ------------------------------------------------------------------ checked-in case files

def test_checked_in_case_files_load_and_name_registered_tools():
    from pathlib import Path
    from tools import registry
    folder = Path(runner.__file__).resolve().parent / "fixtures/acceptance"
    cases = runner.load_cases(sorted(folder.glob("*.json")))
    keys = {"tools", "report_draft", "evidence", "kind", "source_fields", "values", "contains",
            "rating", "compliance", "language", "no_answer", "retired", "hidden_from", "secret_phrases"}
    assert len(cases) >= 172
    for case in cases:
        expected = case["expected"]
        assert set(expected) <= keys, case["id"]
        assert set(expected.get("tools", [])) <= set(registry.TOOLS), case["id"]
        assert all({"document", "pages"} <= set(e) for e in expected.get("evidence", [])), case["id"]
        assert case["label_status"] in ("draft", "confirmed"), case["id"]
    counts = {}
    for case in cases:
        counts[case["set"].split("/")[0]] = counts.get(case["set"].split("/")[0], 0) + 1
    assert counts == {"PERF-01": 30, "PERF-02": 30, "USAB-01": 20, "FUNC-01": 20, "FUNC-02": 6, "PERF-03": 5,
                      "EXTRA-01": 7, "PERF-04": 23, "RELI-04": 20, "FUNC-06": 8, "RELI-01": 3}


# ------------------------------------------------------------------ removing ships (ship.delete)

def ops_server(state, posted):
    def handler(request):
        path = request.url.path
        if path == "/api/operations":
            return httpx.Response(200, json=state)
        body = json.loads(request.content)
        posted.append((body["kind"], body["payload"]))
        return httpx.Response(200, json={"id": "c", "status": "approved", "result": {}})
    return httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))


STATE = {"ships": [{"id": "s1", "name": "해답호", "dwt": 50000, "version": 2},
                   {"id": "s2", "name": "별빛호", "dwt": 40000, "version": 1}],
         "records": [{"id": "r2", "ship": "s1", "date": "2026-09-02", "version": 1},
                     {"id": "r1", "ship": "s1", "date": "2026-09-01", "version": 3},
                     {"id": "r3", "ship": "s2", "date": "2026-09-01", "version": 1}]}


def test_remove_lists_only_without_yes_and_refuses_unknown_names():
    posted, lines = [], []
    ships.remove("http://test", "admin", ["해답호"], yes=False, log=lines.append,
                 client=ops_server(STATE, posted), headers={})
    assert posted == [] and "운항 기록 2건 2026-09-01~2026-09-02" in lines[0]
    with pytest.raises(SystemExit):
        ships.remove("http://test", "admin", ["해답호", "없는호"], yes=True, log=lines.append,
                     client=ops_server(STATE, posted), headers={})
    assert posted == []


def test_remove_deletes_records_then_the_ship_with_versions():
    posted = []
    ships.remove("http://test", "admin", ["해답호"], yes=True, log=lambda *_: None,
                 client=ops_server(STATE, posted), headers={})
    assert posted == [("operation.delete", {"id": "r1", "version": 3, "date": "2026-09-01"}),
                      ("operation.delete", {"id": "r2", "version": 1, "date": "2026-09-02"}),
                      ("ship.delete", {"id": "s1", "version": 2, "name": "해답호"})]


def test_remove_without_names_targets_only_the_generated_ships():
    fleet, records = ships.ships_and_records()
    state = {"ships": STATE["ships"] + [{**s, "version": 1} for s in fleet],
             "records": STATE["records"] + [{**r, "version": 1} for r in records]}
    plan, missing = ships.removal_plan(state)
    assert missing == [] and [p["ship"]["name"] for p in plan] == ["해답 1호", "해답 2호", "해답 3호"]
    assert [len(p["records"]) for p in plan] == [30, 30, 3]


def test_operations_error_is_not_read_as_an_empty_fleet():
    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(
        lambda r: httpx.Response(401, json={"error": {"code": "AUTH_REQUIRED"}})))
    with pytest.raises(SystemExit, match="HTTP 401"):
        ships.remove("http://test", "admin", names=["해답호"], client=client, headers={}, log=lambda *_: None)


# ------------------------------------------------------------------ label check (P7)

def test_label_check_matches_quote_fragments_on_the_labelled_pages(tmp_path, monkeypatch):
    pages = {("doc.pdf", 4): "6 Liquefied Natural   48,000  0.7500  2.750\n  Gas (LNG)", ("doc.pdf", 5): "other"}
    read = lambda path, page: pages.get((path.name, page), "")
    case = {"id": "x", "source_quote": "6 Liquefied Natural … 48,000 0.7500 2.750 … Gas (LNG)",
            "expected": {"evidence": [{"document": "MEPC.364(79)", "pages": [4]}]}}
    monkeypatch.setattr(labels, "pdf_for", lambda document: tmp_path / "doc.pdf")
    assert labels.check_case(case, read)[0]["ok"] is True
    moved = {**case, "expected": {"evidence": [{"document": "MEPC.364(79)", "pages": [5]}]}}
    assert labels.check_case(moved, read)[0]["ok"] is False
    assert labels.check_case({**case, "source_quote": ""}, read)[0]["ok"] is False
    assert labels.check_case({"id": "t", "expected": {"evidence": [{"document": "문서", "pages": []}]}}, read) == []


def test_every_checked_in_case_is_confirmed_with_a_quote_for_its_pages():
    for path in sorted(labels.CASES.glob("*.json")):
        for case in json.loads(path.read_text(encoding="utf-8")):
            assert case["label_status"] == "confirmed", case["id"]
            if any(t.get("pages") for t in case["expected"].get("evidence") or []):
                assert labels.fragments(case.get("source_quote")), case["id"]
