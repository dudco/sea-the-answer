"""A traceable text excerpt for inserting a completed calculation into a draft."""
def cii_reference_excerpt(run):
    ship = run.get('ship') or {}
    period = run.get('period') or {}
    head = f"CII 기간 참고 등급 / CII period reference rating · {ship.get('name') or ''} · {period.get('from')}~{period.get('to')}"
    lines = [head]
    if run.get('status') == 'completed':
        inputs, b = run['inputs'], run['boundaries']
        lines.append(f"등급 {run['rating']} · {'부합 / met' if run['compliance'] == 'met' else '미달 / unmet'} · "
                     f"달성 CII {run['attainedCii']['display']} · 요구 CII {run['requiredCii']['display']} {run['unit']}")
        lines.append('등급 경계(우수·하한·상한·열등): ' + ' / '.join(b[k]['display'] for k in ('superior', 'lower', 'upper', 'inferior')) +
                     f" · 기준선 {run['referenceCii']['display']} · Z {run['parameters']['zPercent']}%")
        lines.append(f"기록 {inputs['recordCount']}건 · 연료 {inputs['fuel_t']['display']} t · CO₂ {inputs['co2_t']['display']} t · "
                     f"거리 {inputs['distance_nm']['display']} nm · DWT {inputs['dwt']['display']} · 용량 {inputs['capacity']['display']}")
    else:
        lines.append(f"산정하지 않음 / Not assessed: {run.get('reasonText') or run.get('reason')}")
    if run.get('warnings'):
        lines.append('경고: ' + ', '.join(run['warnings']))
    lines.append('출처: ' + '; '.join(f"{s['reference']} p.{s['page']}" for s in run.get('sources') or []))
    lines.append(f"{run.get('label')} / {run.get('labelEn')}")
    lines.append(' · '.join(str(v) for v in (run.get('name'), run.get('version'), run.get('id')) if v))
    return '\n'.join(lines)


def calculation_excerpt(run):
    if run.get('name') == 'assess_cii_reference_rating':
        return cii_reference_excerpt(run)
    groups = {
        'calculate_emissions': (
            [('fuel','Fuel','t'),('factor','Factor','tCO₂/t'),('dwt','DWT','t'),('distance','Distance','nm')],
            [('emission','CO₂','tCO₂'),('intensity','Intensity','gCO₂/(DWT·nm)')]),
        'voyage_time': (
            [('start','Start','UTC'),('end','End','UTC'),('before','Start offset','min'),('after','End offset','min')],
            [('elapsedHours','Elapsed','h'),('clockHours','Ship clock','h')]),
    }
    spec=groups.get(run.get('name'))
    if not spec:
        return ''
    lines=[]
    for data,fields in ((run.get('inputs') or {},spec[0]),(run,spec[1])):
        terms=[f'{label} {data[key]} {unit}' for key,label,unit in fields if data.get(key) is not None]
        if terms:
            lines.append(' · '.join(terms))
    if lines:
        if run.get('name')=='calculate_emissions':
            lines.append('공식 CII 등급 미산정 / No official CII rating')
        lines.append(' · '.join(str(v) for v in (run.get('name'),run.get('version'),run.get('id')) if v))
    return '\n'.join(lines)
