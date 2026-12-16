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

const {SkillResult} = load('../src/components/skill-result.jsx', {
  react: React,
  './ui-language': {UiText:({children})=>children, UiControl:({as='div', ...props})=>React.createElement(as, props)},
});
const html = result => renderToStaticMarkup(React.createElement(SkillResult, {answer:{result}}));
const base = {ship:{name:'해답 1호'}, from:'2026-10-01', to:'2026-10-10', fuel_t:'260.72', calculated_co2_t:'811.88208',
  distance_nm:'3000.0', reported_days:10, calendar_days:10};

test('operations summary shows the period carbon intensity and average speed it computed', () => {
  const out = html({...base, period_dwt_intensity:'3.3411', mean_record_speed_kn:'12.5'});
  assert.match(out, /data-testid="period-intensity"/);
  assert.match(out, /기간 탄소집약도\(참고\).*3\.3411 gCO₂\/\(DWT·nm\)/);
  assert.match(out, /평균 속력.*12\.5 kn/);
});

test('missing intensity or speed adds no empty row', () => {
  const out = html(base);
  assert.doesNotMatch(out, /period-intensity|mean-speed/);
});
