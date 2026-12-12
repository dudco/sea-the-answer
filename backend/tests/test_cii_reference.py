"""Period reference CII rating for bulk carriers (ADR 0026): arithmetic, blocking reasons and tool execution."""
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from tools import cii_reference as cii, execution, registry
from tools.report_calculations import calculation_excerpt
from test_question_workflows import DB

BULK_1 = {'id': 's1', 'name': '해답 1호', 'version': 1, 'imo': '7422881', 'type': 'Bulk carrier', 'dwt': 81000, 'sample': True}
BULK_2 = {'id': 's2', 'name': '해답 2호', 'version': 1, 'imo': '9074729', 'type': 'Bulk carrier', 'dwt': 63500, 'sample': True}
TANKER = {'id': 's3', 'name': '바다호', 'version': 1, 'imo': '9176187', 'type': 'Oil tanker', 'dwt': 50000}


def days(start, count, fuel, distance, factor=3.114, **extra):
    first = date.fromisoformat(start)
    return [{'id': f'r{i}', 'version': 1, 'date': (first + timedelta(days=i)).isoformat(), 'fuel': fuel,
             'factor': factor, 'distance': distance, **extra} for i in range(count)]


# Test ships of the acceptance plan: 30 daily records each, November 2026.
RECORDS_1 = days('2026-11-01', 30, 26.0, 300)      # 780.0 t, 9,000 nm
RECORDS_2 = days('2026-11-01', 30, 30.5, 280)      # 915.0 t, 8,400 nm
BOUNDS = ('superior', 'lower', 'upper', 'inferior')


def test_ship_1_matches_the_plan_values_rating_b():
    result = cii.assess(BULK_1, '2026-11-01', '2026-11-30', RECORDS_1)
    assert result['status'] == 'completed' and result['version'] == 'CII-PERIOD-REFERENCE-1.0'
    assert result['inputs']['co2_t']['display'] == '2428.92' and result['inputs']['recordCount'] == 30
    assert result['inputs']['fuel_t']['value'] == '780' and result['inputs']['distance_nm']['value'] == '9000'
    assert result['attainedCii']['display'] == '3.3319'
    assert result['referenceCii']['display'] == '4.1991'
    assert result['requiredCii']['display'] == '3.7372' and result['parameters']['zPercent'] == '11'
    assert [result['boundaries'][k]['display'] for k in BOUNDS] == ['3.2140', '3.5130', '3.9615', '4.4099']
    assert (result['rating'], result['compliance']) == ('B', 'met')
    assert result['label'] == '기간 참고 등급 · 공식 연간 CII 아님' and result['official'] is False
    # Full precision is kept separately from the 4-place display value.
    assert result['attainedCii']['value'].startswith('3.33185185185185185')


def test_ship_2_matches_the_plan_values_rating_e():
    result = cii.assess(BULK_2, '2026-11-01', '2026-11-30', RECORDS_2)
    assert result['attainedCii']['display'] == '5.3418' and result['requiredCii']['display'] == '4.3481'
    assert [result['boundaries'][k]['display'] for k in BOUNDS] == ['3.7394', '4.0872', '4.6090', '5.1308']
    assert (result['rating'], result['compliance']) == ('E', 'unmet')


def test_daily_split_equals_one_period_total():
    whole = cii.assess(BULK_1, '2026-11-01', '2026-11-30',
                       [{'date': '2026-11-15', 'fuel': 780.0, 'factor': 3.114, 'distance': 9000}])
    split = cii.assess(BULK_1, '2026-11-01', '2026-11-30', RECORDS_1)
    assert whole['attainedCii'] == split['attainedCii'] and whole['rating'] == split['rating'] == 'B'
    assert 'INCOMPLETE_REQUESTED_DATES' in whole['warnings'] and 'INCOMPLETE_REQUESTED_DATES' not in split['warnings']
    assert whole['inputs']['missingDateCount'] == 29


def test_each_record_uses_its_own_emission_factor():
    rows = [{'date': '2026-11-01', 'fuel': 10, 'factor': 3.114, 'distance': 100},
            {'date': '2026-11-02', 'fuel': 10, 'factor': 3.206, 'distance': 100}]
    result = cii.assess(BULK_1, '2026-11-01', '2026-11-02', rows)
    assert result['inputs']['co2_t']['value'] == '63.2'


def test_z_table_and_bulk_parameters_are_the_document_values():
    assert {y: cii.fmt(z) for y, z in cii.Z_PERCENT.items()} == {
        2023: '5', 2024: '7', 2025: '9', 2026: '11', 2027: '13.625', 2028: '16.25', 2029: '18.875', 2030: '21.5'}
    assert (cii.BULK_A, cii.BULK_C, cii.CAPACITY_CAP) == (Decimal('4745'), Decimal('0.622'), Decimal('279000'))
    assert cii.BULK_DD == (Decimal('0.86'), Decimal('0.94'), Decimal('1.06'), Decimal('1.18'))
    pages = {(s['reference'], s['page']) for s in cii.sources(2026, Decimal('11'))}
    assert {('MEPC.352(78)', 4), ('MEPC.412(84)', 2), ('MEPC.353(78)', 4), ('MEPC.400(83)', 2),
            ('MEPC.354(78)', 5), ('MEPC.354(78)', 6)} <= pages


def test_document_example_and_values_exactly_on_a_boundary_take_the_worse_grade():
    # MEPC.354(78) p.6: required CII 10 -> boundaries 8.6, 9.4, 10.6, 11.8; attained 9 -> "B".
    bounds = [Decimal('10') * dd for dd in cii.BULK_DD]
    assert bounds == [Decimal('8.60'), Decimal('9.40'), Decimal('10.60'), Decimal('11.80')]
    assert cii.rate(Decimal('9'), bounds) == 'B'
    assert [cii.rate(Decimal(v), bounds) for v in ('8.5999', '8.6', '9.4', '10.6', '11.8', '11.7999', '20')] == \
        ['A', 'B', 'C', 'D', 'E', 'D', 'E']


@pytest.mark.parametrize('name,expected', [('superior', 'B'), ('lower', 'C'), ('upper', 'D'), ('inferior', 'E')])
def test_assessment_uses_the_same_rule_at_full_precision(monkeypatch, name, expected):
    base = cii.assess(BULK_1, '2026-11-01', '2026-11-30', RECORDS_1)
    seen = []
    real = cii.rate
    def spy(attained, boundaries):
        seen.append(boundaries)
        return real(attained, boundaries)
    monkeypatch.setattr(cii, 'rate', spy)
    cii.assess(BULK_1, '2026-11-01', '2026-11-30', RECORDS_1)
    boundaries = seen[0]
    assert cii.fmt(boundaries[BOUNDS.index(name)]) == base['boundaries'][name]['value']
    assert real(boundaries[BOUNDS.index(name)], boundaries) == expected


def test_capacity_is_capped_at_279000_dwt():
    capped = cii.assess({**BULK_1, 'dwt': 300000}, '2026-11-01', '2026-11-30', RECORDS_1)
    at_cap = cii.assess({**BULK_1, 'dwt': 279000}, '2026-11-01', '2026-11-30', RECORDS_1)
    assert capped['inputs']['capacity']['value'] == '279000' and capped['inputs']['capacityCapped'] is True
    assert capped['inputs']['dwt']['value'] == '300000'
    assert capped['attainedCii'] == at_cap['attainedCii'] and capped['requiredCii'] == at_cap['requiredCii']
    assert at_cap['inputs']['capacityCapped'] is False


@pytest.mark.parametrize('ship,start,end,rows,code', [
    (TANKER, '2026-11-01', '2026-11-30', RECORDS_1, 'UNSUPPORTED_SHIP_TYPE'),
    ({**BULK_1, 'type': 'Container ship'}, '2026-11-01', '2026-11-30', RECORDS_1, 'UNSUPPORTED_SHIP_TYPE'),
    ({**BULK_1, 'dwt': None}, '2026-11-01', '2026-11-30', RECORDS_1, 'DWT_MISSING'),
    ({**BULK_1, 'dwt': 0}, '2026-11-01', '2026-11-30', RECORDS_1, 'DWT_MISSING'),
    (BULK_1, '2025-12-15', '2026-01-15', days('2025-12-15', 32, 26.0, 300), 'PERIOD_SPANS_YEARS'),
    (BULK_1, '2022-11-01', '2022-11-30', days('2022-11-01', 30, 26.0, 300), 'YEAR_NOT_IN_Z_TABLE'),
    (BULK_1, '2031-01-01', '2031-01-31', days('2031-01-01', 31, 26.0, 300), 'YEAR_NOT_IN_Z_TABLE'),
    (BULK_1, '2026-11-01', '2026-11-30', [], 'NO_OPERATION_RECORDS'),
    (BULK_1, '2026-11-01', '2026-11-30', days('2026-12-01', 3, 26.0, 300), 'NO_OPERATION_RECORDS'),
    (BULK_1, '2026-11-01', '2026-11-30', days('2026-11-01', 3, 26.0, 0), 'ZERO_DISTANCE'),
    (BULK_1, '2026-11-01', '2026-11-30', days('2026-11-01', 3, None, 300), 'INVALID_RECORD'),
])
def test_blocked_results_return_a_reason_instead_of_values(ship, start, end, rows, code):
    result = cii.assess(ship, start, end, rows)
    assert result['status'] == 'blocked' and result['reason'] == code and result['reasonText']
    assert result['rating'] is None and result['compliance'] is None and result['attainedCii'] is None
    assert 'requiredCii' not in result and 'boundaries' not in result
    assert 'PERIOD_INTENSITY_NOT_ANNUAL_CII' in result['warnings'] and result['label']


@pytest.mark.parametrize('text', ['Bulk carrier', 'BULK CARRIER', 'bulk', 'Self-unloading bulk carrier', '벌크선'])
def test_bulk_carrier_wording_is_matched_case_insensitively(text):
    assert cii.is_bulk_carrier(text)
    assert not cii.is_bulk_carrier('Oil tanker') and not cii.is_bulk_carrier(None)


def test_warning_codes():
    real = cii.assess({**BULK_1, 'sample': False}, '2026-11-01', '2026-11-30', RECORDS_1)
    assert real['warnings'] == ['PERIOD_INTENSITY_NOT_ANNUAL_CII', 'NO_CORRECTION_FACTORS']
    sample = cii.assess(BULK_1, '2026-11-01', '2026-11-30', RECORDS_1[:20])
    assert sample['warnings'] == ['PERIOD_INTENSITY_NOT_ANNUAL_CII', 'INCOMPLETE_REQUESTED_DATES',
                                  'NO_CORRECTION_FACTORS', 'SAMPLE_DATA']
    assert sample['inputs']['missingDates'][0] == '2026-11-21' and sample['inputs']['missingDateCount'] == 10
    flagged = cii.assess({**BULK_1, 'sample': False}, '2026-11-01', '2026-11-30',
                         days('2026-11-01', 30, 26.0, 300, sample=True))
    assert 'SAMPLE_DATA' in flagged['warnings']
    assert {w['code'] for w in sample['warningDetails']} == set(sample['warnings'])


def test_result_is_json_and_report_excerpt_is_traceable():
    result = cii.assess(BULK_1, '2026-11-01', '2026-11-30', RECORDS_1)
    json.dumps(result)
    text = calculation_excerpt({**result, 'id': 'run-1'})
    assert '등급 B' in text and '달성 CII 3.3319' in text and '요구 CII 3.7372' in text
    assert 'MEPC.353(78) p.4' in text and '공식 연간 CII 아님' in text and 'run-1' in text
    blocked = calculation_excerpt(cii.assess(TANKER, '2026-11-01', '2026-11-30', RECORDS_1))
    assert '산정하지 않음' in blocked and '벌크선만' in blocked


# Tool registration and execution ------------------------------------------------------

def test_tool_is_registered_with_bounded_arguments():
    tool, args = registry.parse_call('assess_cii_reference_rating',
                                     '{"ship_mentions":["해답 1호","해답 2호"],"period_text":"2026년 11월"}')
    assert tool.kind == 'data' and args.ship_mentions == ['해답 1호', '해답 2호']
    with pytest.raises(registry.ToolCallError):
        registry.parse_call('assess_cii_reference_rating', '{"ship_mentions":["a","b","c"]}')
    with pytest.raises(registry.ToolCallError):
        registry.parse_call('assess_cii_reference_rating', '{"ship_mentions":["a"],"rating":"A"}')
    assert 'assess_cii_reference_rating' in registry.TOOLS['calculate_mrv_reference'].description


class CiiDB(DB):
    def __init__(self, records=None):
        super().__init__()
        self.fleet = deepcopy([BULK_1, BULK_2, TANKER])
        self.records = records or {'s1': RECORDS_1, 's2': RECORDS_2, 's3': RECORDS_1}
        self.tool_runs = []

    def operation_summary(self, scope):
        self.calls.append(deepcopy(scope))
        ship = next(s for s in self.fleet if s['id'] == scope['ship'])
        rows = [r for r in self.records.get(ship['id'], []) if scope['from'] <= r['date'] <= scope['to']]
        return {**scope, 'ship': deepcopy(ship), 'rows': deepcopy(rows), 'count': len(rows),
                'cii': {'status': 'unavailable'}}

    def record_tool_run(self, name, payload, output):
        self.tool_runs.append((name, deepcopy(payload)))
        return {'id': f'run-{len(self.tool_runs)}', 'name': name, **output}


def run(question, arguments, db=None):
    db = db or CiiDB()
    call = registry.Call(*registry.parse_call('assess_cii_reference_rating', json.dumps(arguments, ensure_ascii=False)))
    ctx = SimpleNamespace(db=db, user={'id': 'crew-1'}, body={'question': question, 'context': {}})
    execution.check_mentions(call, question)
    text, origin = execution.period_source(call, question)
    return execution.run(ctx, call, text if origin != 'none' else None), db


def test_execution_rates_two_ships_and_stores_tool_runs():
    answer, db = run('해답 1호와 해답 2호의 2026년 11월 CII 등급과 기준 부합 여부 알려줘',
                     {'ship_mentions': ['해답 1호', '해답 2호'], 'period_text': '2026년 11월'})
    assert answer['status'] == 'completed' and answer['task'] == 'tool'
    assert [c['from'] for c in db.calls] == ['2026-11-01', '2026-11-01'] and db.calls[0]['to'] == '2026-11-30'
    runs = answer['toolRuns']
    assert [(r['ship']['name'], r['rating'], r['compliance']) for r in runs] == \
        [('해답 1호', 'B', 'met'), ('해답 2호', 'E', 'unmet')]
    assert all(r['name'] == 'assess_cii_reference_rating' and r['id'] and '공식 연간 CII 아님' in r['reportText'] for r in runs)
    assert '해답 1호: 참고 등급 B (요구 CII 부합)' in answer['notice']
    assert '해답 2호: 참고 등급 E (요구 CII 미달)' in answer['notice'] and '공식 연간 CII 아님' in answer['notice']
    assert {'PERIOD_INTENSITY_NOT_ANNUAL_CII', 'NO_CORRECTION_FACTORS', 'SAMPLE_DATA'} <= set(answer['warnings'])
    assert db.tool_runs[0][1]['ship'] == 's1' and len(db.tool_runs[0][1]['records']) == 30
    assert db.answers[answer['id']]['toolRuns'][0]['rating'] == 'B'


def test_execution_keeps_blocked_ships_with_reasons():
    answer, _ = run('해답 1호와 바다호 2026년 11월 CII 등급', {'ship_mentions': ['해답 1호', '바다호'], 'period_text': '2026년 11월'})
    assert answer['status'] == 'partial'
    blocked = answer['toolRuns'][1]
    assert blocked['status'] == 'blocked' and blocked['reason'] == 'UNSUPPORTED_SHIP_TYPE' and blocked['rating'] is None
    assert 'UNSUPPORTED_SHIP_TYPE' in answer['warnings'] and '바다호: 산정하지 않음' in answer['notice']
    only, _ = run('바다호 2026년 11월 CII 등급', {'ship_mentions': ['바다호'], 'period_text': '2026년 11월'})
    assert only['status'] == 'insufficient_evidence'


def test_execution_whole_year_and_cross_year_period():
    answer, _ = run('해답 1호 2026년 CII 등급', {'ship_mentions': ['해답 1호'], 'period_text': '2026년'})
    assert answer['toolRuns'][0]['period'] == {'from': '2026-01-01', 'to': '2026-12-31', 'year': 2026, 'days': 365}
    assert 'INCOMPLETE_REQUESTED_DATES' in answer['toolRuns'][0]['warnings']
    crossing, _ = run('해답 1호 2025년 12월 15일부터 2026년 1월 15일까지 CII 등급',
                      {'ship_mentions': ['해답 1호'], 'period_text': '2025년 12월 15일부터 2026년 1월 15일까지'})
    assert crossing['toolRuns'][0]['reason'] == 'PERIOD_SPANS_YEARS'


@pytest.mark.parametrize('question,arguments,missing', [
    ('2026년 11월 CII 등급 알려줘', {'period_text': '2026년 11월'}, ['ships']),
    ('해답 1호 CII 등급 알려줘', {'ship_mentions': ['해답 1호']}, ['periods']),
    ('CII 등급 알려줘', {}, ['ships', 'periods']),
    ('해답 1호 2026년 10월과 11월 CII 등급', {'ship_mentions': ['해답 1호'], 'period_text': '2026년 10월과 11월'}, ['periods']),
])
def test_missing_ship_or_period_asks_back(question, arguments, missing):
    answer, db = run(question, arguments)
    assert answer['status'] == 'needs_input' and answer['task'] == 'clarification' and not db.calls
    assert answer['continuation'] == {'question': question, 'tool': 'assess_cii_reference_rating', 'missing': missing}


def test_unknown_ship_is_not_replaced_by_another_ship():
    answer, db = run('없는호 2026년 11월 CII 등급', {'period_text': '2026년 11월'})
    assert answer['status'] == 'needs_input' and not db.calls


def test_tool_selection_cases_for_this_tool_have_valid_arguments():
    from scripts import evaluate_tool_selection as evaluation
    cases = [c for c in evaluation.load_cases() if c['expected']['tools'] == ['assess_cii_reference_rating']]
    assert len(cases) >= 2
    for case in cases:
        tool, args = registry.parse_call('assess_cii_reference_rating', case['expected']['args'])
        call = registry.Call(tool, args)
        execution.check_mentions(call, case['question'])
