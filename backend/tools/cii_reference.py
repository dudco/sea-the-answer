"""Period reference CII rating for bulk carriers (ADR 0026).

Pure Decimal arithmetic over app daily operation records. Every parameter below was
checked against the registered IMO documents in ``backend/knowledge/documents`` and is
returned with its document title and physical PDF page. The result is a reference
rating for the requested period, never the official annual CII of regulation 28:
G5 correction factors and voyage exclusions are not applied and the period need not
be a calendar year.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

NAME = 'assess_cii_reference_rating'
VERSION = 'CII-PERIOD-REFERENCE-1.0'
LABEL = '기간 참고 등급 · 공식 연간 CII 아님'
LABEL_EN = 'Period reference rating · not an official annual CII'
UNIT = 'gCO2/(dwt·nm)'
PRECISION = 50
DISPLAY = Decimal('0.0001')
MAX_LISTED_DATES = 31

TITLES = {
    'MEPC.352(78)': 'MEPC.352(78) · CII 지표와 계산 방법 지침 (G1)',
    'MEPC.412(84)': 'MEPC.412(84) · CII 계산 방법 지침 G1 개정',
    'MEPC.353(78)': 'MEPC.353(78) · CII 기준선 지침 (G2)',
    'MEPC.400(83)': 'MEPC.400(83) · CII 감축계수 지침 G3 개정',
    'MEPC.354(78)': 'MEPC.354(78) · CII 등급 평가 지침 (G4)',
    'MEPC.355(78)': 'MEPC.355(78) · CII 보정계수·항해 조정 잠정 지침 (G5)',
}
FILES = {
    'MEPC.352(78)': 'MEPC.352(78).pdf', 'MEPC.412(84)': 'MEPC.412(84).pdf', 'MEPC.353(78)': 'MEPC.353(78).pdf',
    'MEPC.400(83)': 'MEPC 83-17-Add.1 - Annex 4.pdf', 'MEPC.354(78)': 'MEPC.354(78).pdf',
    'MEPC.355(78)': 'MEPC.355(78).pdf',
}

# MEPC.353(78) (G2), physical page 4, Table 1, row "Bulk carrier":
#   279,000 DWT and above -> Capacity 279,000, a 4745, c 0.622
#   less than 279,000 DWT -> Capacity DWT,     a 4745, c 0.622
BULK_A = Decimal('4745')
BULK_C = Decimal('0.622')
CAPACITY_CAP = Decimal('279000')
# MEPC.354(78) (G4), physical page 6, Table 1, row "Bulk carrier" (after exponential transformation).
BULK_DD = (Decimal('0.86'), Decimal('0.94'), Decimal('1.06'), Decimal('1.18'))
BOUNDARY_NAMES = ('superior', 'lower', 'upper', 'inferior')
# MEPC.400(83) ("MEPC 83-17-Add.1 - Annex 4.pdf"), physical page 2, replacement Table 1:
# "Reduction factor (Z%) for the CII relative to the 2019 reference line".
Z_PERCENT = {2023: Decimal('5'), 2024: Decimal('7'), 2025: Decimal('9'), 2026: Decimal('11'),
             2027: Decimal('13.625'), 2028: Decimal('16.250'), 2029: Decimal('18.875'), 2030: Decimal('21.500')}
RATINGS = ('A', 'B', 'C', 'D', 'E')
# MEPC.354(78) defines the four boundaries (p.5 eq. (3)) and the five grades (p.3 para 2.4) and rates
# by comparing the attained CII with them (p.6), but does not say which grade a value exactly on a
# boundary gets. This implementation puts it in the worse grade (bands are [boundary, next boundary)).
RATING_RULE = ('달성 CII < 우수 경계(superior) → A, < 하한 경계(lower) → B, < 상한 경계(upper) → C, '
               '< 열등 경계(inferior) → D, 그 이상 → E. 경계값과 같으면 아래(나쁜) 등급. '
               'MEPC.354(78)은 경계값과 같은 경우를 정하지 않아 보수적으로 처리함(ADR 0026).')

REASONS = {
    'UNSUPPORTED_SHIP_TYPE': ('벌크선만 지원합니다.', 'Only bulk carriers are supported.'),
    'DWT_MISSING': ('선박 DWT가 등록되어 있지 않습니다.', 'The vessel has no registered DWT.'),
    'PERIOD_SPANS_YEARS': ('기간이 두 해에 걸쳐 있습니다. 한 해 안의 기간으로 나눠 질문해 주세요.',
                           'The period spans two years. Ask for a period within one year.'),
    'YEAR_NOT_IN_Z_TABLE': ('등록 문서의 감축계수(Z) 표는 2023~2030년만 있습니다.',
                            'The registered reduction factor (Z) table covers 2023-2030 only.'),
    'NO_OPERATION_RECORDS': ('기간 안의 운항 기록이 없습니다.', 'No operation records in the period.'),
    'ZERO_DISTANCE': ('기간 안의 항해거리 합계가 0입니다.', 'The total distance in the period is zero.'),
    'INVALID_RECORD': ('운항 기록의 연료·배출계수·거리 값이 비어 있거나 음수입니다.',
                       'An operation record has a missing or negative fuel, factor or distance.'),
}
WARNINGS = {
    'PERIOD_INTENSITY_NOT_ANNUAL_CII': ('요청 기간의 집약도로 계산한 참고 등급이며 공식 연간 CII가 아닙니다.',
                                        'A reference rating from the requested period, not the official annual CII.'),
    'INCOMPLETE_REQUESTED_DATES': ('기간 중 운항 기록이 없는 날짜가 있습니다.', 'Some dates in the period have no records.'),
    'NO_CORRECTION_FACTORS': ('G5 보정계수·항해 조정(항차 제외)을 적용하지 않았습니다.',
                              'G5 correction factors and voyage adjustments are not applied.'),
    'SAMPLE_DATA': ('가상 예시 데이터가 포함되어 있습니다.', 'Includes synthetic sample data.'),
}


def source(reference, page, item):
    return {'reference': reference, 'title': TITLES[reference], 'file': FILES[reference], 'page': page, 'item': item}


def sources(year=None, z=None):
    z_item = (f'Table 1 감축계수 Z: {year}년 {fmt(z)}% (2019 기준선 대비). 요구 CII = (1 − Z/100) × 기준선 식은 '
              '등록 문서에 없음(MARPOL 부속서 VI 제28규칙·G3 원 지침 MEPC.338(76), 미등록)') if year else 'Table 1 감축계수 Z(2023~2030)'
    return [
        source('MEPC.352(78)', 4, '4절 식 (1) attained CII = M / W, 4.1절 식 (2) M = Σ FCj × CFj'),
        source('MEPC.412(84)', 2, '4.2절(개정) 식 (3) Ws = C × Dt, 벌크선 용량 C는 DWT'),
        source('MEPC.353(78)', 3, '3.2절 식 (1) CIIref = a × Capacity^(−c)'),
        source('MEPC.353(78)', 4, 'Table 1 Bulk carrier: a 4745, c 0.622, 279,000 DWT 이상은 Capacity 279,000'),
        source('MEPC.400(83)', 2, z_item),
        source('MEPC.354(78)', 3, '2.4절 등급 A·B·C·D·E 5단계'),
        source('MEPC.354(78)', 5, '4.6절 식 (3) 경계 = exp(di) × 요구 CII'),
        source('MEPC.354(78)', 6, 'Table 1 Bulk carrier exp(d1..d4) = 0.86, 0.94, 1.06, 1.18 및 등급 부여 예시'),
    ]


def fmt(value):
    """Full-precision plain decimal string, without exponent and trailing zeros."""
    text = format(value, 'f')
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return text or '0'


def number(value, places=DISPLAY):
    return {'value': fmt(value), 'display': format(value.quantize(places, rounding=ROUND_HALF_UP), 'f')}


def quantity(value):
    """Inputs keep their own scale for display (e.g. 2428.92), rounded to 4 places at most."""
    return {'value': fmt(value), 'display': fmt(value.quantize(DISPLAY, rounding=ROUND_HALF_UP))}


def is_bulk_carrier(ship_type):
    text = str(ship_type or '').casefold()
    return 'bulk' in text or '벌크' in text


def decimal(value):
    if value is None or isinstance(value, bool):
        raise InvalidOperation
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise InvalidOperation
    return result


def iso(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def rate(attained, boundaries):
    """Grade by the four ascending boundaries (superior, lower, upper, inferior); see RATING_RULE."""
    index = next((i for i, boundary in enumerate(boundaries) if attained < boundary), len(boundaries))
    return RATINGS[index]


def warning_details(codes, en=False):
    return [{'code': code, 'message': WARNINGS[code][1 if en else 0]} for code in codes]


def assess(ship, start, end, records):
    """Return the period reference rating, or ``status: blocked`` with a reason code instead of values.

    ``ship``: ``{name, type, dwt, sample?, id?, imo?}``; ``records``: daily rows with ``date``, ``fuel`` (t),
    ``factor`` (tCO2/t fuel) and ``distance`` (nm). Arithmetic uses ``Decimal(str(x))``.
    """
    start, end = iso(start), iso(end)
    if start > end:
        raise ValueError('start must not be after end')
    records = [r for r in records if start <= iso(r['date']) <= end]
    days = (end - start).days + 1
    sample = bool(ship.get('sample') or any(r.get('sample') for r in records))
    base = {
        'name': NAME, 'version': VERSION, 'label': LABEL, 'labelEn': LABEL_EN, 'official': False,
        'ship': {k: ship.get(k) for k in ('id', 'name', 'imo', 'type', 'sample') if k in ship},
        'period': {'from': start.isoformat(), 'to': end.isoformat(), 'year': start.year if start.year == end.year else None,
                   'days': days},
        'ratingRule': RATING_RULE, 'unit': UNIT,
    }

    def blocked(code, **extra):
        warnings = ['PERIOD_INTENSITY_NOT_ANNUAL_CII'] + (['SAMPLE_DATA'] if sample else [])
        return {**base, 'status': 'blocked', 'reason': code, 'reasonText': REASONS[code][0], 'reasonTextEn': REASONS[code][1],
                'rating': None, 'compliance': None, 'attainedCii': None, 'warnings': warnings,
                'warningDetails': warning_details(warnings), 'sources': sources(), **extra}

    if not is_bulk_carrier(ship.get('type')):
        return blocked('UNSUPPORTED_SHIP_TYPE')
    try:
        dwt = decimal(ship.get('dwt'))
    except (InvalidOperation, ValueError, TypeError):
        dwt = Decimal(0)
    if dwt <= 0:
        return blocked('DWT_MISSING')
    if start.year != end.year:
        return blocked('PERIOD_SPANS_YEARS')
    year = start.year
    if year not in Z_PERCENT:
        return blocked('YEAR_NOT_IN_Z_TABLE')
    if not records:
        return blocked('NO_OPERATION_RECORDS')
    with localcontext() as context:
        context.prec = PRECISION
        try:
            rows = [(decimal(r['fuel']), decimal(r['factor']), decimal(r['distance'])) for r in records]
        except (InvalidOperation, ValueError, TypeError, KeyError):
            return blocked('INVALID_RECORD')
        fuel = sum((f for f, _, _ in rows), Decimal(0))
        # MEPC.352(78) 4.1 eq. (2): M = sum of fuel mass x conversion factor, per record's own factor.
        co2 = sum((f * cf for f, cf, _ in rows), Decimal(0))
        distance = sum((d for _, _, d in rows), Decimal(0))
        if distance == 0:
            return blocked('ZERO_DISTANCE')
        capacity = min(dwt, CAPACITY_CAP)
        # MEPC.352(78) 4 eq. (1) and MEPC.412(84) 4.2 eq. (3): CII = M / (C x Dt); tonnes -> grams.
        attained = co2 * Decimal(10) ** 6 / (capacity * distance)
        # MEPC.353(78) 3.2 eq. (1): CIIref = a x Capacity^-c, as exp(-c x ln Capacity) at full precision.
        reference = BULK_A * (-BULK_C * capacity.ln()).exp()
        z = Z_PERCENT[year]
        required = (1 - z / 100) * reference
        boundaries = [dd * required for dd in BULK_DD]
    rating = rate(attained, boundaries)
    recorded = {iso(r['date']) for r in records}
    missing = [(start + timedelta(days=i)).isoformat() for i in range(days) if start + timedelta(days=i) not in recorded]
    warnings = ['PERIOD_INTENSITY_NOT_ANNUAL_CII'] + (['INCOMPLETE_REQUESTED_DATES'] if missing else []) + \
        ['NO_CORRECTION_FACTORS'] + (['SAMPLE_DATA'] if sample else [])
    return {
        **base, 'status': 'completed', 'reason': None,
        'inputs': {'recordCount': len(records), 'recordDays': len(recorded), 'missingDateCount': len(missing),
                   'missingDates': missing[:MAX_LISTED_DATES], 'fuel_t': quantity(fuel), 'co2_t': quantity(co2),
                   'distance_nm': quantity(distance), 'dwt': quantity(dwt), 'capacity': quantity(capacity),
                   'capacityCapped': dwt > CAPACITY_CAP, 'sample': sample},
        'parameters': {'shipType': 'Bulk carrier', 'a': fmt(BULK_A), 'c': fmt(BULK_C), 'capacityCap': fmt(CAPACITY_CAP),
                       'zPercent': fmt(z), 'dd': [fmt(v) for v in BULK_DD]},
        'referenceCii': number(reference), 'requiredCii': number(required),
        'boundaries': {name: number(value) for name, value in zip(BOUNDARY_NAMES, boundaries)},
        'attainedCii': number(attained), 'rating': rating,
        'compliance': 'met' if rating in ('A', 'B', 'C') else 'unmet',
        'warnings': warnings, 'warningDetails': warning_details(warnings), 'sources': sources(year, z),
    }
