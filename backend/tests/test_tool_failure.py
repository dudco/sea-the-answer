"""Tool execution failures and the test-only fault switch (RELI-02, plan P4).

Model replies are fixtures; these tests check the server's handling, not model accuracy.
"""
import json
import logging
from contextlib import contextmanager
from types import SimpleNamespace

import psycopg
import pytest

from api import fault_injection, question_router as router
from api.errors import ApiError
from tools import registry
from test_tool_selection import EVIDENCE, SETTINGS, Store

QUESTION = '연료 5톤, 배출계수 3.114, DWT 1000, 거리 500해리로 배출량 계산해줘'
EMISSIONS = ('calculate_emissions', {'fuel_t': 5, 'factor': 3.114, 'dwt': 1000, 'distance_nm': 500})


class ToolStore(Store):
    def __init__(self):
        super().__init__()
        self.audits = []
        self.savepoints = []
        self.calculations = 0

    def audit(self, user, category, action, target, detail=None):
        self.audits.append((category, action, target, detail or {}))

    @contextmanager
    def savepoint(self):
        self.savepoints.append('open')
        try:
            yield
        except BaseException:
            self.savepoints.append('rolled_back')
            raise
        self.savepoints.append('released')

    def calculate_emissions(self, inputs):
        self.calculations += 1
        return {'id': 'run-1', 'name': 'calculate_emissions', 'version': 1, 'emission': 15.57, 'intensity': 31.14}


def ask(monkeypatch, calls=(EMISSIONS,), *, db=None, question=QUESTION, body=None):
    db = db or ToolStore()
    monkeypatch.setattr(router.config, 'llm_settings', lambda: SETTINGS)

    def fake_plan(q, *, today, summary=None, documents=None, settings=None, client=None):
        return [registry.Call(*registry.parse_call(name, json.dumps(args, ensure_ascii=False))) for name, args in calls]

    monkeypatch.setattr(router.tool_planner, 'plan', fake_plan)
    ctx = SimpleNamespace(db=db, user={'id': 'crew-1', 'name': '항해사', 'role': 'operator'},
                          body={'question': question, 'task': 'auto', 'context': {}, **(body or {})})
    return router.answer(ctx), db


def inject(monkeypatch, env='test', points='tool_execution'):
    monkeypatch.setenv('HAEDAP_ENV', env)
    monkeypatch.setenv('HAEDAP_FAULT_INJECTION', points)


@pytest.fixture(autouse=True)
def clean_switch(monkeypatch):
    monkeypatch.delenv('HAEDAP_ENV', raising=False)
    monkeypatch.delenv('HAEDAP_FAULT_INJECTION', raising=False)


# Switch -------------------------------------------------------------------

@pytest.mark.parametrize('env', ['', 'production', 'dev', 'TEST', ' test', 'testing'])
def test_switch_is_inert_outside_the_exact_test_environment(monkeypatch, env):
    inject(monkeypatch, env=env)
    assert fault_injection.active_points() == frozenset()
    fault_injection.fail_if_enabled('tool_execution')


def test_switch_reads_a_comma_list_on_every_call(monkeypatch):
    assert not fault_injection.enabled('tool_execution')
    inject(monkeypatch, points=' unknown_point , TOOL_EXECUTION ')
    assert fault_injection.active_points() == {'tool_execution'}
    with pytest.raises(fault_injection.InjectedFault) as error:
        fault_injection.fail_if_enabled('tool_execution')
    assert error.value.code == 'FAULT_INJECTED_TOOL_EXECUTION'
    monkeypatch.setenv('HAEDAP_FAULT_INJECTION', '')
    assert not fault_injection.enabled('tool_execution')


def test_startup_warns_when_enabled_and_when_ignored(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger='api.fault_injection')
    assert fault_injection.log_startup() == []
    inject(monkeypatch, env='production')
    assert 'ignored' in fault_injection.log_startup()[0]
    inject(monkeypatch, points='tool_execution,bogus')
    messages = fault_injection.log_startup()
    assert 'ENABLED' in messages[0] and 'tool_execution' in messages[0]
    assert 'bogus' in messages[1]
    assert [r.levelno for r in caplog.records] == [logging.WARNING] * 3


# Router -------------------------------------------------------------------

def test_disabled_switch_keeps_the_normal_tool_answer(monkeypatch):
    inject(monkeypatch, env='production')
    answer, db = ask(monkeypatch)
    assert answer['status'] == 'completed' and answer['toolRuns'][0]['emission'] == 15.57
    entry = answer['routing']['toolCalls'][-1]
    assert entry['name'] == 'calculate_emissions' and entry['status'] == 'completed' and 'errorCode' not in entry
    assert db.savepoints == ['open', 'released']
    assert not [a for a in db.audits if a[0] == 'error']


def test_direct_numeric_calculation_uses_the_same_failure_boundary(monkeypatch):
    inject(monkeypatch)
    answer, db = ask(monkeypatch, question='연료 2.5t, 배출계수 3.2, 20000 DWT, 400nm. 수치만 줘.')
    assert answer['routing']['method'] == 'explicit_calculation'
    assert answer['routing']['toolCalls'][-1]['status'] == 'failed'
    assert answer['status'] == 'tool_failed' and answer['toolRuns'] == []
    assert db.calculations == 0 and db.savepoints == ['open', 'rolled_back']


def test_injected_fault_returns_a_saved_tool_failed_answer_without_numbers(monkeypatch, caplog):
    inject(monkeypatch)
    caplog.set_level(logging.WARNING, logger='api.question_router')
    answer, db = ask(monkeypatch)
    assert db.calculations == 0
    assert answer['status'] == 'tool_failed' and answer['warnings'] == ['TOOL_EXECUTION_FAILED']
    assert answer['toolRuns'] == [] and answer['statements'] == []
    assert not {'operations', 'workflow', 'compliance', 'dataStatus'} & set(answer)
    assert 'FAULT_INJECTED_TOOL_EXECUTION' in answer['notice'] and '도구를 실행하지 못해' in answer['notice']
    assert answer['toolFailure'] == {'tool': 'calculate_emissions', 'errorCode': 'FAULT_INJECTED_TOOL_EXECUTION'}
    assert answer['relatedEvidence'] == EVIDENCE
    entry = answer['routing']['toolCalls'][-1]
    assert entry['status'] == 'failed' and entry['errorCode'] == 'FAULT_INJECTED_TOOL_EXECUTION'
    assert entry['durationMs'] >= 0 and entry['arguments']['fuel_t'] == 5
    # Saved to the query history with routing, so the conversation continues from it.
    assert db.answers[answer['id']] == answer and db.owners[answer['id']] == 'crew-1'
    failure = [a for a in db.audits if a[0] == 'error']
    assert failure == [('error', '도구 실행 실패', answer['id'],
                        {'tool': 'calculate_emissions', 'errorCode': 'FAULT_INJECTED_TOOL_EXECUTION',
                         'queryId': answer['id']})]
    assert db.savepoints == ['open', 'rolled_back']
    assert any('FAULT_INJECTED_TOOL_EXECUTION' in r.getMessage() for r in caplog.records)


def test_injection_applies_only_to_data_tools(monkeypatch):
    inject(monkeypatch)
    answer, _ = ask(monkeypatch, [('decline_request', {'reason': 'weather'})], question='내일 날씨 알려줘')
    assert answer['status'] == 'unsupported'
    answer, db = ask(monkeypatch, [], question='CII가 뭐야?')
    assert db.document_calls and answer['task'] == 'documents'


def test_english_question_gets_an_english_failure_notice(monkeypatch):
    inject(monkeypatch)
    answer, _ = ask(monkeypatch, question='Calculate emissions for 5 t fuel, factor 3.114, DWT 1000, 500 nm')
    assert answer['language'] == 'en' and answer['notice'].startswith('The requested calculation')


class Broken(ToolStore):
    error = RuntimeError('secret dsn postgres://user:pw@db')

    def calculate_emissions(self, inputs):
        raise self.error


def test_unexpected_exception_becomes_tool_failed_without_leaking_its_message(monkeypatch, caplog):
    caplog.set_level(logging.ERROR, logger='api.question_router')
    answer, db = ask(monkeypatch, db=Broken())
    assert answer['status'] == 'tool_failed' and answer['toolFailure']['errorCode'] == 'TOOL_INTERNAL_ERROR'
    assert 'secret' not in json.dumps(answer, ensure_ascii=False)
    assert answer['routing']['toolCalls'][-1]['errorCode'] == 'TOOL_INTERNAL_ERROR'
    assert caplog.records and caplog.records[0].exc_info


def test_database_error_inside_the_tool_is_reported_by_code(monkeypatch):
    db = Broken()
    db.error = psycopg.OperationalError('connection detail')
    answer, db = ask(monkeypatch, db=db)
    assert answer['toolFailure']['errorCode'] == 'DATA_SOURCE_UNAVAILABLE'
    assert db.savepoints == ['open', 'rolled_back'] and db.answers[answer['id']]['status'] == 'tool_failed'


def test_server_side_api_error_becomes_tool_failed(monkeypatch):
    db = Broken()
    db.error = ApiError(503, 'DATA_SOURCE_UNAVAILABLE', '내부 연결 정보')
    answer, _ = ask(monkeypatch, db=db)
    assert answer['status'] == 'tool_failed' and '내부 연결 정보' not in answer['notice']
    assert answer['routing']['toolCalls'][-1]['errorCode'] == 'DATA_SOURCE_UNAVAILABLE'


@pytest.mark.parametrize('status, code', [(403, 'FORBIDDEN'), (409, 'VERSION_CONFLICT'), (400, 'INVALID_INPUT')])
def test_intended_client_errors_still_propagate(monkeypatch, status, code):
    db = Broken()
    db.error = ApiError(status, code, '의도된 응답')
    with pytest.raises(ApiError) as error:
        ask(monkeypatch, db=db)
    assert error.value.status == status and error.value.code == code
    assert not [a for a in db.audits if a[0] == 'error']
    assert all(answer.get('status') != 'tool_failed' for answer in db.answers.values())


def test_database_savepoint_wraps_a_psycopg_transaction():
    from api.store.base import Database
    entered = []

    class Connection:
        @contextmanager
        def transaction(self):
            entered.append('savepoint')
            yield

    db = Database.__new__(Database)
    db.db = Connection()
    with db.savepoint():
        pass
    assert entered == ['savepoint']
