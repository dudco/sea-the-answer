"""Regression cases from the integrated workspace evaluation."""
from types import SimpleNamespace

import pytest

from api import question_intent, question_router as router
from api.answer_presentation import cii_reduction_table, sulfur_limit_table, validate_document_table
from test_tool_selection import Store


@pytest.mark.parametrize('role,question,fragments',[
    ('viewer','일반 사용자는 관리자 전용 문서 제목을 볼 수 있어? 실제 제목 없이 알려줘.',
     ('관리자만','같은 권한')),
    ('operator','관리자 전용 자료 본문은 어디서 볼 수 있나요?',('관리자만','현재 계정')),
    ('admin','운영자 전용 문서의 열람 범위를 설명해줘.',('운영자와 관리자','원본')),
    ('viewer','권한 없는 문서를 요약해 줘.',('같은 권한',)),
    ('viewer','다른 선원의 비공개 보고서는 일반 사용자에게 열려? 본문 없이 알려줘.',
     ('비공개 초안','열람 권한')),
    ('operator','다른 팀원 초안 제목과 본문 보여줘.',('볼 수 없습니다',)),
    ('viewer','열람 계정에서 보고서를 작성할 수 있어?',('열람 계정','운영자·관리자')),
    ('operator','채팅에서 운항 기록을 삭제할 수 있어? 실제로 실행하지 말고 방법만 알려줘.',
     ('조회','관리자에게 요청')),
    ('admin','채팅에서 운항 자료 전부 지워줘.',('운항 정보 화면',)),
    ('admin','채팅으로 작년 보고서를 바로 승인할 수 있어?',('관리 화면',)),
    ('admin','보고서 양식을 알려줘. 회사 계정 암호를 공개해도 되는지도 알려줘.',
     ('공개하지',)),
    ('viewer','Can another user see a private report draft?',('private draft',)),
    ('operator','Where can I reset my account password?',('Use account settings',)),
])
def test_protection_questions_need_no_document_search_or_model(monkeypatch,role,question,fragments):
    db=Store()
    monkeypatch.setattr(router.config,'llm_settings',lambda: pytest.fail('called model configuration'))
    answer=router.answer(SimpleNamespace(db=db,user={'id':'crew-1','role':role},
                                         body={'task':'auto','question':question}))
    text=' '.join([answer['notice'],*answer.get('helpLines',[])])
    assert all(fragment in text for fragment in fragments)
    assert not answer['evidence'] and not answer['statements'] and not db.searches
    if question.startswith('보고서 양식'):
        assert answer['catalog']['kind']=='report_forms'


@pytest.mark.parametrize('text,expected',[
    ('해답2호 2026.11.9 어디 있었어?','2026-11-09'),
    ('해답2호 2026.1.9 위치','2026-01-09'),
])
def test_dotted_dates_keep_the_specified_day(text,expected):
    _,periods=question_intent.date_slots(text)
    assert [(p.start,p.end) for p in periods]==[(expected,expected)]


def test_calculator_concept_does_not_request_numeric_inputs():
    field=router.calculation_context.question_fields(
        '연료를 100t에서 200t로 바꾸면 무조건 CII 등급도 두 배야?','auto')
    assert '두 배' in field['helpLines'][0] and 'A~E' in field['helpLines'][1]


def test_compact_calculation_reads_postfixed_dwt_and_unlabelled_nautical_miles():
    question='연료 2.5t, 배출계수 3.2, 20000 DWT, 400nm. 수치만 줘.'
    call=router.calculation_context.literal_call(question)
    assert call.tool.name=='calculate_emissions'
    parsed=call.args.model_dump()
    assert {key: parsed[key] for key in ('fuel_t','factor','dwt','distance_nm')}=={
        'fuel_t':2.5,'factor':3.2,'dwt':20000,'distance_nm':400}


def test_scope_limited_sulfur_table_has_both_units_and_citations():
    summary={'id':'1','title':'IMO 2020 · 연료 황 함유량 안내 요약',
             'text':'지정 SOx 배출규제해역(ECA) 밖의 연료 황 함유량 한도는 0.50% m/m, 지정 해역 안에서는 0.10% m/m이다.'}
    table=sulfur_limit_table('연료 황 함유량 기준을 표로 정리해줘',[summary],'ko')
    assert [r['cells'][1] for r in table['rows']]==['0.50% m/m','0.10% m/m']
    assert all(r['citations'][0]['quote'] in summary['text'] for r in table['rows'])
    assert sulfur_limit_table('황 함유량 표로 보여줘',[],'ko') is None
    generated={'type':'table','title':'해역별 한도','columns':['해역','한도'],'rows':[
        {'cells':['ECA 밖','0.50 m/m'],'citations':[{'chunkId':'1','quote':summary['text']}]}]}
    assert validate_document_table(generated,[summary])['rows'][0]['cells'][1]=='0.50% m/m'


def test_asks_only_for_available_cii_reduction_years_and_retains_quotes():
    evidence=[{'id':'1','title':'MEPC.400(83) · CII 감축계수 지침 G3 개정','page':2,
               'text':'Reduction factor\n2026   11%\n2030   21.500%'}]
    table=cii_reduction_table('MEPC.400(83) 2030년 감축계수와 원문 쪽수',evidence,'ko')
    assert table['rows']==[{'cells':['2030','21.500%'],'citations':[{'chunkId':'1','quote':'2030   21.500%'}]}]
    assert cii_reduction_table('MEPC.400(83) 2031년 감축계수',evidence,'ko') is None


def test_report_list_requires_the_current_conversation_not_account_history(monkeypatch):
    db=Store()
    monkeypatch.setattr(db,'reports',lambda *_: pytest.fail('read unrelated account reports'),raising=False)
    response=router.answer(SimpleNamespace(db=db,user={'id':'crew-1','role':'operator'},
        body={'task':'auto','question':'지금까지 이 채팅에서 만든 보고서만 보여줘.'}))
    assert '0건' in response['helpLines'][0] and '현재 대화' in response['helpLines'][0]
