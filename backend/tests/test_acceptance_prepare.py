"""Server preparation for the acceptance evaluation: plan building only, no server, no database."""
from scripts import acceptance_prepare as prep


def doc(title, *, scope="all", status="active", current=True, logical="d"):
    return {"id": logical + "-rev", "logical_id": logical, "title": title, "currentRevision": current,
            "meta": {"scope": scope, "status": status, "revision": 1}, "hasPdf": True}


def test_classify_follows_the_plan_table():
    assert prep.classify(doc("MEPC.338(76) · CII 감축계수 지침 (G3, 2021)"))[0] == "retire"
    assert prep.classify(doc("MEPC.346(78) · SEEMP 개발 지침 (2022)", status="retired")) == ("keep", "이미 폐기")
    assert prep.classify(doc("(테스트용) IMO 2020 황 함유량 안내 요약"))[0] == "delete"
    assert prep.classify(doc("(시연용) HAE 선단 저유황유 전환 절차"))[0] == "delete"
    # Titles as registered on the team server (2026-12-16 inventory).
    for title in ("(테스트용) HAE-01 · 연료 전환 점검표", "(테스트용) HAE-01 · 배출량 계산 범위",
                  "(테스트용) IMO · CII 적용 대상과 개선 계획 요약", "(테스트용) 해사 기본 용어집 (한·영)",
                  "(테스트용) IMO 2020 · 연료 황 함유량 안내 요약"):
        assert prep.classify(doc(title))[0] == "delete", title
    for title in ("(테스트용) 해양환경관리법 시행령 (대통령령 제36478호)", "MEPC.354(78) · CII 등급 평가 지침 (G4)",
                  "(테스트용) USCG Navigation Rules and Regulations Handbook (COLREGS · Inland Rules)"):
        assert prep.classify(doc(title))[0] == "keep", title
    assert prep.classify(doc("내부 점검 문서", scope="admin"))[0] == "delete"
    assert prep.classify(doc("MEPC.395(82) · SEEMP 개발 지침 (2024)"))[0] == "keep"
    restricted = doc("(테스트용) 해답 선단 비상 연락 절차", scope="operator", logical=prep.RESTRICTED_ID)
    assert prep.classify(restricted)[0] == "keep"


def test_plan_uses_current_revisions_and_lists_ships_accounts_and_jobs():
    documents = [doc("MEPC.338(76) 구", current=False, logical="a"), doc("MEPC.338(76) 신", logical="a"),
                 doc("지운 문서", status="deleted", logical="b"), doc("해사 기본 용어집", logical="c")]
    operations = {"ships": [{"id": "keep-id", "name": "해답 1호", "version": 1},
                            {"id": "old", "name": "별빛호", "version": 2}],
                  "records": [{"ship": "old"}, {"ship": "old"}, {"ship": "keep-id"}]}
    users = [{"username": "admin", "role": "admin", "active": True},
             {"username": "test-viewer", "role": "viewer", "active": True}]
    jobs = [{"title": "MEPC.400", "state": "done"}, {"title": "MEPC.395", "state": "partial"},
            {"title": "MEPC.364", "state": "indexing"}]
    plan = prep.build_plan(documents, operations, users, [], jobs, {"keep-id"})
    assert [(d["title"], d["action"]) for d in plan["documents"]] == [("MEPC.338(76) 신", "retire"),
                                                                    ("해사 기본 용어집", "delete")]
    assert [(s["name"], s["action"], s["records"]) for s in plan["ships"]] == [("해답 1호", "keep", 1),
                                                                             ("별빛호", "remove", 2)]
    assert plan["accountsToCreate"] == ["test-admin", "test-operator"]
    assert plan["pdfJobs"]["notFinished"] == [{"title": "MEPC.364", "state": "indexing", "indexes": None}]
    assert "MEPC.400" in plan["missingRequired"] and not plan["restrictedPresent"]


def test_restricted_document_becomes_three_sections_under_the_case_title():
    source = prep.RESTRICTED_MD.read_text(encoding="utf-8")
    assert prep.markdown_title(source) == "(테스트용) 해답 선단 비상 연락 절차 (운항 담당자 전용)"
    sections = prep.markdown_sections(source)
    assert [s["heading"] for s in sections] == ["1. 1차 연락", "2. 선박 화재", "3. 확인 문구"]
    assert "청색 등대" in sections[2]["text"]
