"""Read stored app and MRV vessel particulars for the chat list tool."""
from itertools import islice
import os
import random
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from api import config
from api.ship_context import previous_answer
from .api import create_engine_for
from .port_reference import valid_imo
from .reference_intensity import capacity_problem, positive
from .schemas import VesselListArgs


SOURCE_LABELS = {'app': '앱 등록 선박', 'mrv': '실제 MRV 연간 보고'}
IMO_WORD = r'(?<![A-Za-z])(?:IMO|아이엠오)(?![A-Za-z])'
IMO_PROFILE = re.compile(
    rf'{IMO_WORD}\s*(?:번호(?:가|는)?\s*)?[:#]?\s*(\d{{7}})(?!\d)'
    r'|(?<!\d)(\d{7})(?!\d)(?=.{0,20}(?:선박|제원|무슨\s*배|어떤\s*배))', re.I)
ORDINAL = re.compile(r'(첫|두|세|네|다섯|[1-9]\d?)\s*(?:번\s*째|번째|번\s*선박)')
WORD_ORDER = {'첫':1,'두':2,'세':3,'네':4,'다섯':5}
WORD_COUNT = {'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10}
KOREAN_COUNT = re.compile(r'(?<![가-힣])('+'|'.join(WORD_COUNT)+r')\s*(?:척|개|건)')
RANDOM = re.compile(r'무작위|아무거나|\brandom\b',re.I)


def requested_scope(ctx, args):
    question = ctx.body['question']
    count = re.search(r'(?<![0-9.])(-?[0-9]+)\s*(?:척|개|건|ships\b|vessels\b|examples\b)', question, re.I)
    one = re.search(r'하나|한\s*(?:척|개)|\bone\b',question,re.I)
    word_count = KOREAN_COUNT.search(question)
    limit = int(count[1]) if count else WORD_COUNT[word_count[1]] if word_count else 1 if one else args.limit
    if not 1 <= limit <= 50:
        raise ValueError('선박 목록은 한 번에 1~50척을 요청할 수 있습니다.')

    imo_only = bool(re.search(rf'{IMO_WORD}\s*(?:번호(?:를|만)?\s*)?(?:[0-9]+\s*개|하나|한\s*개|목록|예시|numbers\b)|'
                              rf'{IMO_WORD}\s*번호', question, re.I))
    app = bool(re.search(r'앱\s*(?:에\s*|의\s*|에서\s*)?(?:등록|선박|목록)|운항\s*정보\s*(?:에|화면)|\bapp\b', question, re.I))
    mrv = bool(re.search(r'(?<![A-Za-z0-9_])MRV(?![A-Za-z0-9_])|엠알브이', question, re.I))
    if app and mrv:
        raise ValueError('앱 등록 목록과 MRV 목록 중 하나를 지정해 주세요.')
    if app or mrv:
        return ('app' if app else 'mrv'), limit, imo_only
    if imo_only:
        return 'mrv',limit,True
    if args.source != 'auto':
        return args.source, limit, imo_only

    prior = previous_answer(ctx) or {}
    previous_list = (prior.get('vesselList') or {}).get('source')
    if previous_list in SOURCE_LABELS:
        return previous_list, limit, imo_only
    action = ((prior.get('workflow') or {}).get('scope') or {}).get('action')
    datasets = {item.get('dataset') for item in (prior.get('dataStatus') or {}).get('datasets', [])}
    mrv_context = action == 'mrv_reference' or bool(datasets and datasets <= {'mrv', 'dwt'})
    source = 'mrv' if imo_only or mrv_context else 'app'
    return source, limit, imo_only


def app_vessels(db, imo_only):
    seen = set()
    for ship in db.ships():
        imo = re.sub(r'^IMO\s*[:#]?\s*', '', str(ship.get('imo') or '').strip(), flags=re.I)
        imo = imo if valid_imo(imo) else None
        if imo_only:
            if imo is None or imo in seen:
                continue
            seen.add(imo)
        dwt = positive(ship.get('dwt'))
        yield {'name': ship.get('name'), 'imo': imo, 'ship_type': ship.get('type'), 'sample': bool(ship.get('sample')),
               'reporting_year': None, 'dwt_t': str(dwt) if dwt is not None else None,
               'dwt_source': 'app' if dwt is not None else None}


def mrv_vessels(engine, limit, *, imo=None, random_order=False):
    shortlist = '''WITH sampled_vessels AS MATERIALIZED (
        SELECT vessel_id,imo_number,data_origin FROM maritime_data.vessels
        WHERE data_origin='REAL' AND vessel_id='REAL:IMO:' || imo_number
        ORDER BY random() LIMIT :candidate_limit
    )''' if random_order else ''
    # Sample identities before the annual-report joins, not after ranking the full fleet.
    vessels = 'sampled_vessels' if random_order else 'maritime_data.vessels'
    query = text(f'''{shortlist}
        SELECT v.imo_number, r.vessel_name, r.ship_type, r.reporting_year, r.dwt_t,
                           c.candidate_dwt_t, c.capacity_status, c.source_json
        FROM {vessels} v
        JOIN LATERAL (
            SELECT vessel_name, ship_type, reporting_year, dwt_t
            FROM maritime_data.annual_reports
            WHERE vessel_id = v.vessel_id AND quality_status = 'VALID' AND report_type <> 'PARTIAL'
            ORDER BY reporting_year DESC, aggregate_eligible DESC, record_id LIMIT 1
        ) r ON true
        LEFT JOIN maritime_data.capacity_candidates c ON c.vessel_id = v.vessel_id AND c.imo_number = v.imo_number
        WHERE v.data_origin = 'REAL' AND v.vessel_id = 'REAL:IMO:' || v.imo_number
          AND (CAST(:imo AS text) IS NULL OR v.imo_number = :imo)
        ORDER BY CASE WHEN :random_order THEN random() END,
                 (r.dwt_t > 0 OR (c.candidate_dwt_t > 0 AND c.capacity_status <> 'CONFLICT_OVER_5_PERCENT')) IS TRUE DESC,
                 v.vessel_id''')
    items = []
    with engine.connect() as connection, connection.begin():
        connection.execute(text('SET TRANSACTION READ ONLY'))
        connection.execute(text("SET LOCAL statement_timeout='5s'"))
        # Some legacy imports only verified the number format. Stream until the requested
        # number of checksum-valid identities is collected, without materializing the fleet.
        with connection.execution_options(yield_per=limit).execute(
            query,{'imo':imo,'random_order':random_order,'candidate_limit':max(40,limit*4)}
        ) as result:
            for row in result.mappings():
                if not valid_imo(row['imo_number']):
                    continue
                dwt = positive(row['dwt_t'])
                source = 'mrv_report' if dwt is not None else None
                if dwt is None and row['capacity_status'] is not None and capacity_problem(row) is None:
                    dwt, source = row['candidate_dwt_t'], 'public_candidate'
                items.append({'name': row['vessel_name'], 'imo': row['imo_number'], 'ship_type': row['ship_type'],
                              'reporting_year': row['reporting_year'], 'dwt_t': str(dwt) if dwt is not None else None,
                              'dwt_source': source, 'sample': False})
                if len(items) == limit:
                    break
    return items


def explicit_request(ctx):
    q=ctx.body['question']
    if re.search(r'운항\s*기록|배출량|집약도|참고값|등급|항만|입항|보고서|자료.{0,10}(?:있|등록|현황)|CO[₂2]|intensity|emissions?|report|\brating\b',q,re.I):
        return None
    match=IMO_PROFILE.search(q)
    if match and (match[2] or re.search(r'정보|제원|선박|선종|DWT|어떤\s*배|무슨\s*배|which|details|profile',q,re.I)):
        imo=match[1] or match[2]
        if not valid_imo(imo):
            return {'task':'clarification','status':'needs_input','notice':'IMO 번호의 7자리와 검증 숫자를 확인해 주세요.'}
        mentions=re.findall(r'(?<!\d)\d{7}(?!\d)',q)
        if len(set(mentions))>1:
            return {'task':'clarification','status':'needs_input','notice':'상세 정보를 조회할 IMO 번호를 한 개 지정해 주세요.'}
        return answer(ctx,VesselListArgs(source='mrv',limit=1),imo=imo)
    positions=ORDINAL.findall(q)
    if positions and re.search(r'배|선박|DWT|재화중량',q,re.I):
        prior=previous_answer(ctx) or {}
        context=prior.get('vesselListContext') or prior.get('vesselList')
        if not isinstance(context,dict):
            return None
        items=context.get('items',[])
        indexes=[WORD_ORDER[v] if v in WORD_ORDER else int(v) for v in positions]
        if len(indexes)==1 and re.search(r'첫\s*번째|비교|차이',q) and isinstance(prior.get('vesselIndex'),int):
            indexes.insert(0,prior['vesselIndex'])
        indexes=list(dict.fromkeys(indexes))
        if any(not 1<=i<=len(items) for i in indexes):
            return {'task':'clarification','status':'needs_input','notice':'앞 목록에 표시된 선박 순번을 알려 주세요.'}
        selected=[items[i-1] for i in indexes]
        sources={'app':'앱에 등록된 선박 제원','mrv_report':'MRV 연간 보고','public_candidate':'공개 DWT 후보값'}
        lines=[f"{i}번째 {row['name']} · DWT "
               +(f"{row['dwt_t']} t · 출처: {sources.get(row.get('dwt_source'),'기록')}" if row.get('dwt_t') else '자료 없음')
               for i,row in zip(indexes,selected)]
        if len(selected)==2 and re.search(r'비교|차이',q) and all(positive(row.get('dwt_t')) is not None for row in selected):
            difference=abs(positive(selected[0]['dwt_t'])-positive(selected[1]['dwt_t']))
            lines.append(f'DWT 차이 {difference:g} t')
        return {'task':'workspace_help','status':'completed','helpLines':lines,'vesselListContext':context,
                'vesselIndex':indexes[0]}
    if re.search(IMO_WORD,q,re.I) and (KOREAN_COUNT.search(q) or
            re.search(r'하나|\d+\s*개|무작위|예시|목록|번호.{0,8}알려',q,re.I)):
        return answer(ctx,VesselListArgs())
    if (re.search(r'(?:등록된|등록한|앱\s*등록)\s*선박',q)
            and re.search(r'\d+\s*척|목록',q)
            and not re.search(r'비교|연료|거리|흘수|위치|어디|속력|계산|추이',q)):
        return answer(ctx,VesselListArgs())
    return None


def answer(ctx, args, *, imo=None):
    try:
        source, limit, imo_only = ('mrv',1,True) if imo else requested_scope(ctx, args)
    except ValueError as exc:
        return {'task': 'clarification', 'status': 'needs_input', 'notice': str(exc)}

    items = []
    status = 'completed'
    notice = ''
    sample = bool(not imo and RANDOM.search(ctx.body['question']))
    if source == 'app':
        if sample:
            candidates=list(app_vessels(ctx.db,imo_only))
            items=random.sample(candidates,min(len(candidates),limit+1))
        else:
            items = list(islice(app_vessels(ctx.db, imo_only), limit + 1))
    else:
        engine = None
        try:
            engine = create_engine_for(os.getenv('MARITIME_DATA_DATABASE_URL') or config.database_url())
            items = (mrv_vessels(engine,limit+1,imo=imo,random_order=sample) if imo or sample
                     else mrv_vessels(engine,limit+1))
        except (SQLAlchemyError, ValueError):
            status = 'unavailable'
            notice = '현재 MRV 선박 자료에 연결할 수 없습니다.'
        finally:
            if engine is not None:
                engine.dispose()

    if status == 'completed' and not items:
        status = 'empty'
        notice = (f'실제 MRV 연간 자료에서 IMO {imo} 선박을 찾지 못했습니다.' if imo else
                  '선택한 자료에서 IMO 번호가 확인된 선박을 찾지 못했습니다.' if imo_only else
                  '선택한 자료에서 표시할 선박을 찾지 못했습니다.')
    return {'task': 'vessel_list', 'status': status, 'notice': notice, 'vesselList': {
        'source': source, 'source_label': SOURCE_LABELS[source], 'limit': limit,
        'has_more': len(items) > limit, 'items': items[:limit]}}
