import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
const React = require('react');
const {renderToStaticMarkup} = require('react-dom/server');
const babel = require('next/dist/compiled/babel/bundle');

function load(file, imports) {
  const source = readFileSync(new URL(file, import.meta.url), 'utf8');
  const {code} = babel.core().transformSync(source, {babelrc:false, configFile:false,
    presets:[[babel.presetReact().default, {runtime:'classic'}]], plugins:[babel.pluginTransformModulesCommonjs().default]});
  const module = {exports:{}};
  new Function('require','module','exports', code)(id=>imports[id] || {}, module, module.exports);
  return module.exports;
}

const CiiReferenceRating = load('../src/components/cii-reference-rating.jsx', {
  react: React,
  './ui-language': {UiText:({children})=>children, UiControl:({as='div', ...props})=>React.createElement(as, props)},
}).default;
const html = props => renderToStaticMarkup(React.createElement(CiiReferenceRating, props));
const v = display => ({value: display + '0000001', display});

const completed = {name:'assess_cii_reference_rating', status:'completed', rating:'B', compliance:'met',
  label:'기간 참고 등급 · 공식 연간 CII 아님', labelEn:'Period reference rating · not an official annual CII',
  ship:{name:'해답 1호', type:'Bulk carrier'}, period:{from:'2026-11-01', to:'2026-11-30'},
  attainedCii:v('3.3319'), requiredCii:v('3.7372'), referenceCii:v('4.1991'),
  boundaries:{superior:v('3.2140'), lower:v('3.5130'), upper:v('3.9615'), inferior:v('4.4099')},
  inputs:{recordCount:30, fuel_t:v('780'), co2_t:v('2428.92'), distance_nm:v('9000'), dwt:v('81000'), capacity:v('81000'), capacityCapped:false, missingDateCount:0},
  parameters:{zPercent:'11'}, warnings:['PERIOD_INTENSITY_NOT_ANNUAL_CII','NO_CORRECTION_FACTORS'],
  warningDetails:[{code:'PERIOD_INTENSITY_NOT_ANNUAL_CII', message:'요청 기간의 집약도로 계산한 참고 등급이며 공식 연간 CII가 아닙니다.'}],
  sources:[{reference:'MEPC.353(78)', title:'MEPC.353(78) · CII 기준선 지침 (G2)', page:4, item:'Table 1'}]};

test('completed run shows rating, compliance, CII values, boundaries, inputs, sources and the not-official label', () => {
  const out = html({run: completed});
  assert.match(out, /data-status="completed"/);
  assert.match(out, /참고 등급 B/);
  assert.match(out, /요구 CII 부합/);
  assert.match(out, /달성 CII <strong>3\.3319<\/strong>/);
  assert.match(out, /요구 CII <strong>3\.7372<\/strong>/);
  for (const value of ['3.2140', '3.5130', '3.9615', '4.4099', '2428.92', '9000', '81000']) assert.ok(out.includes(value), value);
  assert.match(out, /기간 참고 등급 · 공식 연간 CII 아님/);
  assert.match(out, /MEPC\.353\(78\) · CII 기준선 지침 \(G2\)<\/strong> p\.4/);
  assert.match(out, /PERIOD_INTENSITY_NOT_ANNUAL_CII/);
  assert.doesNotMatch(out, /0000001/);
});

test('unmet rating and English labels', () => {
  const out = html({run: {...completed, rating:'E', compliance:'unmet'}, en: true});
  assert.match(out, /Rating E/);
  assert.match(out, /Below required CII/);
  assert.match(out, /not an official annual CII/);
  assert.match(out, /badge bad/);
});

test('blocked run shows the reason instead of values', () => {
  const out = html({run: {name:'assess_cii_reference_rating', status:'blocked', reason:'UNSUPPORTED_SHIP_TYPE',
    reasonText:'벌크선만 지원합니다.', ship:{name:'바다호', type:'Oil tanker'}, period:{from:'2026-11-01', to:'2026-11-30'},
    label:'기간 참고 등급 · 공식 연간 CII 아님', warnings:['PERIOD_INTENSITY_NOT_ANNUAL_CII']}});
  assert.match(out, /data-status="blocked"/);
  assert.match(out, /산정하지 않음: 벌크선만 지원합니다\./);
  assert.match(out, /UNSUPPORTED_SHIP_TYPE/);
  assert.doesNotMatch(out, /달성 CII/);
});

test('views route the CII tool run to its own card instead of the CO2/intensity card', () => {
  const views = readFileSync(new URL('../src/views/views.jsx', import.meta.url), 'utf8');
  assert.match(views, /t\.name === 'assess_cii_reference_rating' \? \(\s*<CiiReferenceRating run=\{t\} en=\{en\} \/>/);
});
