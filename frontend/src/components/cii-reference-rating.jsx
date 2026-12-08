import React from 'react';
import {UiControl, UiText} from './ui-language';

// Period reference CII rating card (ADR 0026). Values come from the server as strings; nothing is recomputed here.
const unit = 'gCO₂/(dwt·nm)';
const tone = {A: 'good', B: 'good', C: 'good', D: 'bad', E: 'bad'};
const boundaryLabels = [
  ['superior', '우수 경계 (A|B)', 'Superior (A|B)'],
  ['lower', '하한 경계 (B|C)', 'Lower (B|C)'],
  ['upper', '상한 경계 (C|D)', 'Upper (C|D)'],
  ['inferior', '열등 경계 (D|E)', 'Inferior (D|E)'],
];
const shown = value => value?.display ?? '—';

function Warnings({run, en}) {
  const details = run.warningDetails?.length ? run.warningDetails : (run.warnings || []).map(code => ({code, message: code}));
  if (!details.length) return null;
  return <ul className="small muted" data-testid="cii-warnings">
    {details.map(item => <li key={item.code}><UiText>{item.message}</UiText> <code>{item.code}</code></li>)}
    {run.inputs?.missingDateCount > 0 && <li><UiText>{en ? 'Dates without records: ' : '기록 없는 날짜: '}</UiText>
      {run.inputs.missingDateCount}{run.inputs.missingDates?.length ? ` (${run.inputs.missingDates.slice(0, 5).join(', ')}${run.inputs.missingDateCount > 5 ? ' …' : ''})` : ''}</li>}
  </ul>;
}

function Sources({run}) {
  if (!run.sources?.length) return null;
  return <details className="mt">
    <summary><UiText>출처 (등록 IMO 문서·물리 페이지)</UiText></summary>
    <ul className="small">{run.sources.map((s, i) => <li key={i}><strong>{s.title}</strong> p.{s.page} — {s.item}</li>)}</ul>
  </details>;
}

export default function CiiReferenceRating({run, en = false}) {
  const ship = run.ship || {};
  const period = run.period || {};
  const label = en ? run.labelEn || 'Period reference rating · not an official annual CII' : run.label || '기간 참고 등급 · 공식 연간 CII 아님';
  const head = <p className="small muted">
    <strong>{ship.name || '—'}</strong>{ship.type ? ` · ${ship.type}` : ''}{' · '}{period.from} ~ {period.to}
  </p>;
  if (run.status !== 'completed') {
    return <UiControl as="section" data-testid="cii-reference" data-status="blocked" aria-label="CII 기간 참고 등급">
      {head}
      <p className="notice warning"><UiText>{en ? 'Not assessed: ' : '산정하지 않음: '}</UiText>
        {en ? run.reasonTextEn || run.reason : run.reasonText || run.reason} <code>{run.reason}</code></p>
      <p className="small muted"><UiText>{label}</UiText></p>
      <Warnings run={run} en={en} />
    </UiControl>;
  }
  const inputs = run.inputs || {};
  const met = run.compliance === 'met';
  return <UiControl as="section" data-testid="cii-reference" data-status="completed" aria-label="CII 기간 참고 등급">
    {head}
    <p>
      <span className={`badge ${tone[run.rating] || 'outline'}`} data-testid="cii-rating"><UiText>{en ? 'Rating ' : '참고 등급 '}</UiText>{run.rating}</span>{' '}
      <span className={`badge ${met ? 'good' : 'bad'}`}><UiText>{met ? (en ? 'Meets required CII' : '요구 CII 부합') : (en ? 'Below required CII' : '요구 CII 미달')}</UiText></span>{' '}
      <span className="badge warn"><UiText>{label}</UiText></span>
    </p>
    <p className="mt">
      <UiText>{en ? 'Attained CII ' : '달성 CII '}</UiText><strong>{shown(run.attainedCii)}</strong>
      {' · '}<UiText>{en ? 'Required CII ' : '요구 CII '}</UiText><strong>{shown(run.requiredCii)}</strong>
      {' '}<small className="muted">{unit}</small>
    </p>
    <div className="tablewrap mt"><table>
      <thead><tr>{boundaryLabels.map(([key, ko, english]) => <th key={key} scope="col"><UiText>{en ? english : ko}</UiText></th>)}</tr></thead>
      <tbody><tr>{boundaryLabels.map(([key]) => <td key={key}>{shown(run.boundaries?.[key])}</td>)}</tr></tbody>
    </table></div>
    <p className="small muted mt">
      <UiText>{en ? 'Inputs: ' : '입력: '}</UiText>
      <UiText>{en ? 'records ' : '기록 '}</UiText>{inputs.recordCount}
      {' · '}<UiText>{en ? 'fuel ' : '연료 '}</UiText>{shown(inputs.fuel_t)} t
      {' · CO₂ '}{shown(inputs.co2_t)} t
      {' · '}<UiText>{en ? 'distance ' : '거리 '}</UiText>{shown(inputs.distance_nm)} nm
      {' · DWT '}{shown(inputs.dwt)}
      {' · '}<UiText>{en ? 'capacity ' : '용량 '}</UiText>{shown(inputs.capacity)}{inputs.capacityCapped ? (en ? ' (capped)' : ' (상한 적용)') : ''}
      {' · '}<UiText>{en ? 'reference line ' : '기준선 '}</UiText>{shown(run.referenceCii)}
      {' · Z '}{run.parameters?.zPercent}%
    </p>
    <Warnings run={run} en={en} />
    <Sources run={run} />
  </UiControl>;
}
