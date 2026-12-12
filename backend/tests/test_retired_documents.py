"""Retired-document notices (FUNC-06): named or keyword-matched, never evidence.

Model replies are fixtures; this does not measure real model tool choice.
"""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from api import retired_documents as retired
from api.question_router import answer_document_request
from api.store.answers import AnswerStore
from api.store.conversations import ConversationStore
from api.store.documents import DocumentStore
from tools import registry
from test_tool_selection import EVIDENCE, SETTINGS, Store, router

ACTIVE = {'id': 'doc-a', 'title': 'MRV 규정', 'version': 'v3', 'active': True, 'currentRevision': True,
          'meta': {'scope': 'all', 'status': 'active'}}
OLD = {'id': 'doc-old', 'title': 'MEPC.338(76) 2021 Reference Line Guidelines', 'version': 'v1', 'active': False,
       'currentRevision': True, 'meta': {'scope': 'all', 'status': 'retired', 'issuedAt': '2021-06-17'}}
EARLIER = {'id': 'doc-a-r1', 'title': '해사 점검 절차', 'version': 'v0', 'active': False, 'currentRevision': False,
           'meta': {'scope': 'all', 'status': 'active'}}
ROWS = [
    {'id': 'old-1', 'document_id': 'doc-old', 'title': OLD['title'], 'version': 'v1', 'meta': OLD['meta'],
     'heading': '기준선 계산', 'text': '벌크선 기준선은 a·Capacity^-c 식으로 계산한다.'},
    {'id': 'other-1', 'document_id': 'doc-x', 'title': '폐기 화물 지침', 'version': '2', 'meta': {'status': 'retired'},
     'heading': '적재', 'text': '화물 고박 절차'},
]


class Answers(Store):
    """Router fixture: records what the document answer received."""
    def __init__(self, documents):
        super().__init__()
        self.docs = documents
        self.scoped = []
        self.retired_seen = []
    def documents(self, user):
        return deepcopy(self.docs)
    def search(self, user, question, kind='all', document_ids=None):
        self.scoped.append(document_ids)
        return super().search(user, question, kind, document_ids)
    def answer(self, user, body, *, evidence=None, retired_mentions=None):
        self.retired_seen.append(deepcopy(retired_mentions))
        answer = super().answer(user, body, evidence=evidence)
        answer.update(language='ko', statements=[{'text': e['text'], 'chunkId': e['id']} for e in evidence or []],
                      notice='', warnings=[])
        return retired.annotate(answer, retired_mentions or [])


def ask(question, documents, monkeypatch, calls=()):
    db = Answers(documents)
    monkeypatch.setattr(router.config, 'llm_settings', lambda: SETTINGS)
    monkeypatch.setattr(router.tool_planner, 'plan', lambda q, **_: [
        registry.Call(*registry.parse_call(name, json.dumps(args, ensure_ascii=False))) for name, args in calls])
    ctx = SimpleNamespace(db=db, user={'id': 'crew-1', 'role': 'operator'},
                          body={'question': question, 'task': 'auto', 'context': {}})
    return router.answer(ctx), db


class Memory(AnswerStore):
    """Real answer orchestration with in-memory search and retired chunks."""
    def __init__(self, evidence, rows):
        self.evidence, self.rows, self.saved = evidence, rows, []
    def search(self, *_args):
        return deepcopy(self.evidence)
    def retired_candidates(self, _user):
        return deepcopy(self.rows)
    def run(self, sql, args=()):
        if sql.startswith('INSERT INTO queries'):
            self.saved.append(args[2].obj)
    def audit(self, *_args):
        pass


def test_tokens_keep_identifiers_words_and_numbers_but_drop_common_words():
    assert retired.tokens('MEPC.338(76) 기준선 계산 방식을 알려줘') == {'mepc338(76)', '기준선', '계산', '방식'}
    assert retired.tokens('What is the reference line in MEPC 338(76) for 2023?') == {
        'mepc338(76)', 'reference', 'line', '2023'}
    assert retired.tokens('관련 내용 알려줘') == set()


def test_score_needs_two_shared_tokens_and_a_share_of_the_question():
    words = retired.tokens('벌크선 기준선 계산')
    assert retired.score(words, '벌크선 기준선은 식으로 계산한다') == 3
    assert retired.score(words, '벌크선 운항') == 0
    many = retired.tokens('벌크선 기준선 연료 항해 거리 속력 배출 보고')
    assert retired.score(many, '벌크선 기준선') == 0


def test_keyword_matches_rank_limit_and_skip_named_documents():
    rows = [{**ROWS[0], 'document_id': f'd{i}', 'title': f'문서 {i}'} for i in range(5)]
    found = retired.keyword_matches('벌크선 기준선 계산', rows)
    assert [m['document_id'] for m in found] == ['d0', 'd1', 'd2']
    assert found[0] == {'document_id': 'd0', 'title': '문서 0', 'version': 'v1', 'issuedAt': '2021-06-17',
                        'reason': 'keyword'}
    assert retired.keyword_matches('벌크선 기준선 계산', rows, {'d0', 'd1'})[0]['document_id'] == 'd2'
    assert retired.keyword_matches('화물 고박 절차는?', ROWS) == [
        {'document_id': 'doc-x', 'title': '폐기 화물 지침', 'version': '2', 'reason': 'keyword'}]


def test_mentions_use_title_aliases_and_identifiers_of_current_retired_revisions_only():
    docs = [ACTIVE, OLD, EARLIER]
    assert retired.mentioned('MEPC.338(76) 기준선 알려줘', docs) == [
        {'document_id': 'doc-old', 'title': OLD['title'], 'version': 'v1', 'issuedAt': '2021-06-17',
         'reason': 'mentioned'}]
    assert retired.mentioned('mepc 338 (76) 기준선', docs)[0]['document_id'] == 'doc-old'
    assert retired.mentioned('MEPC.338(76)은 제외하고 알려줘', docs) == []
    assert retired.mentioned('MEPC 338(76) 빼고 알려줘', docs) == []
    assert retired.mentioned('해사 점검 절차 알려줘', docs) == []
    deleted = {**OLD, 'meta': {**OLD['meta'], 'status': 'deleted'}}
    assert retired.mentioned('MEPC.338(76) 기준선', [ACTIVE, deleted]) == []
    # A current document with the same identifier wins; the retired one is not named.
    current = {**ACTIVE, 'id': 'doc-new', 'title': 'MEPC.338(76) 2021 Reference Line Guidelines (개정)'}
    assert retired.mentioned('MEPC.338(76) 2021 Reference Line Guidelines (개정) 요약', [current, OLD]) == []
    assert retired.mentioned('MEPC.338(76) 요약', [current, OLD]) == []


def test_annotate_adds_one_warning_and_notice_per_document():
    answer = {'language': 'ko', 'notice': '기존 안내.', 'warnings': ['X'], 'statements': [{'text': 's'}]}
    item = retired.mentioned('MEPC.338(76)', [OLD])
    retired.annotate(answer, item)
    retired.annotate(answer, item)
    assert answer['warnings'] == ['X', 'RETIRED_DOCUMENT_MATCH'] and len(answer['retiredMatches']) == 1
    assert answer['notice'] == ('기존 안내. 질문에서 지정한 문서 「MEPC.338(76) 2021 Reference Line Guidelines」(v1, 2021-06-17)는 '
                                '폐기 상태라 근거로 사용하지 않았습니다. 현재 사용 중인 문서를 기준으로 답했습니다.')
    english = retired.annotate({'language': 'en', 'notice': '', 'statements': []},
                               retired.keyword_matches('벌크선 기준선 계산', ROWS))
    assert english['notice'].startswith("The retired document 'MEPC.338(76) 2021 Reference Line Guidelines' (v1, 2021-06-17)")


def test_retired_only_mention_answers_from_current_documents_with_notice(monkeypatch):
    q = 'MEPC.338(76)의 기준선 계산 방식 알려줘'
    assert answer_document_request(SimpleNamespace(db=Answers([ACTIVE, OLD]), user={}, body={'question': q}),
                                   q, [ACTIVE, OLD]) is None
    answer, db = ask(q, [ACTIVE, OLD], monkeypatch)
    assert db.scoped == [None]  # general search, not a retired scope
    assert answer['evidence'] == EVIDENCE and all(e['document_id'] != 'doc-old' for e in answer['evidence'])
    assert [m['reason'] for m in answer['retiredMatches']] == ['mentioned']
    assert 'RETIRED_DOCUMENT_MATCH' in answer['warnings'] and '현재 사용 중인 문서를 기준으로' in answer['notice']
    assert db.retired_seen == [answer['retiredMatches']]
    assert db.answers['doc-answer']['retiredMatches'] == answer['retiredMatches']


def test_current_and_retired_mentions_scope_only_the_current_document(monkeypatch):
    answer, db = ask('MRV 규정과 MEPC.338(76) 기준을 비교해줘', [ACTIVE, OLD], monkeypatch)
    assert db.scoped == [['doc-a']] and answer['routing']['documentIds'] == ['doc-a']
    assert [m['document_id'] for m in answer['retiredMatches']] == ['doc-old']


def test_named_retired_notice_survives_the_sulfur_reference_route(monkeypatch):
    answer, db = ask('MEPC.338(76) 문서의 연료 황 함유량 기준 표를 보여줘.', [ACTIVE, OLD], monkeypatch)
    assert [m['document_id'] for m in answer['retiredMatches']] == ['doc-old']
    assert db.retired_seen == [answer['retiredMatches']]
    assert all(e['document_id'] != 'doc-old' for e in answer['evidence'])


def test_model_selected_retired_document_falls_back_to_current_documents(monkeypatch):
    q = 'MEPC.338(76) 2021 Reference Line Guidelines 문서로 답해줘'
    answer, db = ask(q, [ACTIVE, OLD], monkeypatch, calls=[
        ('ask_selected_documents', {'document_mentions': ['MEPC.338(76) 2021 Reference Line Guidelines']})])
    assert 'workflow' not in answer and answer['evidence'] == EVIDENCE
    assert answer['routing']['retiredMentionsSkipped'] == 1
    assert answer['routing']['requested'] == ['ask_selected_documents']
    assert [m['reason'] for m in answer['retiredMatches']] == ['mentioned']


def test_unreadable_retired_document_is_never_named(monkeypatch):
    # documents(user) already excludes out-of-scope revisions; nothing else is consulted for mentions.
    answer, db = ask('MEPC.338(76) 기준선 계산 방식 알려줘', [ACTIVE], monkeypatch)
    assert 'retiredMatches' not in answer and 'RETIRED_DOCUMENT_MATCH' not in answer.get('warnings', [])
    assert 'MEPC.338(76) 2021' not in json.dumps(answer, ensure_ascii=False)


def test_no_evidence_points_to_keyword_matched_retired_document_without_citing_it():
    db = Memory([], ROWS)
    answer = db.answer({'id': 'u', 'role': 'operator'}, {'question': '벌크선 기준선 계산 방식', 'task': 'documents'})
    assert answer['status'] == 'insufficient_evidence'
    assert answer['evidence'] == [] and answer['statements'] == []
    assert answer['retiredMatches'] == [{'document_id': 'doc-old', 'title': OLD['title'], 'version': 'v1',
                                         'issuedAt': '2021-06-17', 'reason': 'keyword'}]
    assert answer['notice'].startswith('근거 또는 운항 데이터가 부족합니다.')
    assert '폐기 문서는 답변 근거로 쓰지 않으니' in answer['notice']
    assert '벌크선 기준선은' not in json.dumps(answer, ensure_ascii=False)
    assert db.saved[0]['retiredMatches'] == answer['retiredMatches']


class Drafted(Memory):
    """Memory store whose model reply is fixed; records what the model was told."""
    def __init__(self, evidence, rows, statements):
        super().__init__(evidence, rows)
        self.statements, self.model_calls = statements, []
    def grounded_response(self, question, evidence, language, **options):
        self.model_calls.append(options)
        return {'statements': deepcopy(self.statements)}


def llm_on(monkeypatch):
    from api import config
    monkeypatch.setattr(config, 'llm_configured', lambda: True)
    monkeypatch.setattr(config, 'llm_settings', lambda: SETTINGS)


def test_uncited_search_candidates_still_point_to_keyword_matched_retired_document(monkeypatch):
    # Server check 2026-12-09: hybrid search returned 5 current chunks, the model cited none,
    # and the old "no candidates" condition skipped the retired lookup entirely.
    llm_on(monkeypatch)
    db = Drafted(EVIDENCE, ROWS, [])
    answer = db.answer({'id': 'u', 'role': 'operator'},
                       {'question': '벌크선 기준선 계산 방식', 'task': 'documents', 'mode': 'llm'})
    assert answer['status'] == 'insufficient_evidence' and answer['statements'] == []
    assert answer['evidence'] == EVIDENCE  # current candidates stay; the retired document is not added
    assert [(m['document_id'], m['reason']) for m in answer['retiredMatches']] == [('doc-old', 'keyword')]
    assert '폐기 문서는 답변 근거로 쓰지 않으니' in answer['notice']
    assert '벌크선 기준선은' not in json.dumps(answer, ensure_ascii=False)


def test_supported_model_answer_gets_no_keyword_notice(monkeypatch):
    llm_on(monkeypatch)
    cited = [{'text': 'MRV는 보고 제도입니다.', 'chunkId': 'chunk-1', 'quote': 'MRV는 보고 제도이다.'}]
    answer = Drafted(EVIDENCE, ROWS, cited).answer(
        {'id': 'u', 'role': 'operator'}, {'question': '벌크선 기준선 계산 방식', 'task': 'documents', 'mode': 'llm'})
    assert answer['status'] == 'evidence_found' and 'retiredMatches' not in answer


def test_model_is_told_which_named_documents_are_retired(monkeypatch):
    llm_on(monkeypatch)
    named = retired.mentioned('MEPC.338(76) 기준선 계산', [OLD])
    db = Drafted(EVIDENCE, ROWS, [])
    db.answer({'id': 'u', 'role': 'operator'},
              {'question': 'MEPC.338(76) 기준선 계산', 'task': 'documents', 'mode': 'llm'}, retired_mentions=named)
    assert db.model_calls[-1]['retired_titles'] == [OLD['title']]
    plain = Drafted(EVIDENCE, ROWS, [])
    plain.answer({'id': 'u', 'role': 'operator'},
                 {'question': '벌크선 기준선 계산', 'task': 'documents', 'mode': 'llm'})
    assert 'retired_titles' not in plain.model_calls[-1]


def test_unmatched_or_answered_questions_keep_existing_behaviour():
    plain = Memory([], ROWS).answer({'id': 'u', 'role': 'crew'}, {'question': '평형수 교환 시기', 'task': 'documents'})
    baseline = Memory([], []).answer({'id': 'u', 'role': 'crew'}, {'question': '평형수 교환 시기', 'task': 'documents'})
    assert 'retiredMatches' not in plain and plain['notice'] == baseline['notice']
    assert plain['warnings'] == baseline['warnings']
    found = Memory(EVIDENCE, ROWS).answer({'id': 'u', 'role': 'crew'}, {'question': '벌크선 기준선 계산', 'task': 'documents'})
    assert found['status'] == 'evidence_found' and 'retiredMatches' not in found


def test_named_retired_document_is_not_repeated_as_keyword_match():
    named = retired.mentioned('MEPC.338(76) 벌크선 기준선 계산', [OLD])
    answer = Memory([], ROWS).answer({'id': 'u', 'role': 'crew'}, {'question': 'MEPC.338(76) 벌크선 기준선 계산',
                                                               'task': 'documents'}, retired_mentions=named)
    assert [(m['document_id'], m['reason']) for m in answer['retiredMatches']] == [('doc-old', 'mentioned')]


@pytest.mark.parametrize('role,scopes', [('viewer', ['all']), ('operator', ['all', 'operator']),
                                         ('admin', ['all', 'operator', 'admin'])])
def test_retired_chunk_read_filters_scope_and_bounds_rows(role, scopes):
    seen = {}
    rows = [{**ROWS[0], 'meta': {'scope': 'admin', 'status': 'retired'}}, ROWS[1]]
    def query(sql, params):
        seen.update(sql=sql, params=params)
        return deepcopy(rows)
    found = DocumentStore.retired_candidates(SimpleNamespace(all=query), {'role': role})
    assert seen['params'] == (scopes, retired.CHUNK_LIMIT)
    assert "status'='retired'" in seen['sql'] and 'd.active' in seen['sql'] and 'LIMIT' in seen['sql']
    assert [r['document_id'] for r in found] == (['doc-old', 'doc-x'] if role == 'admin' else ['doc-x'])


def test_conversation_hides_answer_when_named_retired_document_is_unreadable():
    answer = {'evidence': [], 'retiredMatches': [{'document_id': 'doc-old'}]}
    readable = SimpleNamespace(can_read_document=lambda user, doc: doc == 'doc-old')
    hidden = SimpleNamespace(can_read_document=lambda user, doc: False)
    assert ConversationStore.can_read_answer(readable, {}, answer)
    assert not ConversationStore.can_read_answer(hidden, {}, answer)


def test_model_scope_keeps_current_documents_and_drops_retired_ones():
    call = registry.Call(*registry.parse_call('ask_selected_documents', json.dumps(
        {'document_mentions': ['MRV 규정', 'MEPC.338(76) 2021 Reference Line Guidelines']})))
    routing = {}
    kept, notes = router.retired_scope(call, [ACTIVE, OLD], [], routing)
    assert kept.args.document_mentions == ['MRV 규정'] and kept.tool.name == 'ask_selected_documents'
    assert [m['document_id'] for m in notes] == ['doc-old'] and routing == {'retiredMentionsSkipped': 1}
    same, none = router.retired_scope(kept, [ACTIVE, OLD], [], {})
    assert same is kept and none == []


def test_tokens_keep_alphanumeric_codes_and_strip_copula():
    assert retired.tokens('G1 지침의 CO2 계산이야?') == {'g1', '지침', 'co2', '계산'}
    assert retired.shared({'g1'}, 'CII 계산 방법 지침 (G1)') == {'g1'}
    assert retired.shared({'g1'}, 'G12 개정') == set()


def test_grounded_request_lists_retired_titles_and_forbids_using_them_as_source():
    import httpx
    from api import llm
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {
            'role': 'assistant', 'content': json.dumps({'insufficient': True, 'statements': []})}}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        llm.grounded_response('HAE-01 점검표에서 무엇을 기록해?', EVIDENCE, 'ko', SETTINGS, client=client,
                              retired_titles=['(테스트용) HAE-01 · 연료 전환 점검표', '', None])
        llm.grounded_response('HAE-01 점검표에서 무엇을 기록해?', EVIDENCE, 'ko', SETTINGS, client=client)
    named, plain = sent
    system, user = named['messages'][0]['content'], json.loads(named['messages'][1]['content'])
    assert user['retiredDocuments'] == ['(테스트용) HAE-01 · 연료 전환 점검표']
    assert 'retiredDocuments' in system and '주어나 출처로 쓰지 말고' in system
    assert [e['chunkId'] for e in user['evidence']] == ['chunk-1']
    assert 'retiredDocuments' not in json.loads(plain['messages'][1]['content'])
    assert 'retiredDocuments' not in plain['messages'][0]['content']
