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

const RetiredMatches = load('../src/components/retired-matches.jsx', {
  react: React,
  './ui-language': {UiText:({children})=>children, UiControl:({as='div', ...props})=>React.createElement(as, props)},
}).default;
const html = props => renderToStaticMarkup(React.createElement(RetiredMatches, props));
const item = {document_id:'doc-old', title:'MEPC.338(76) 기준선 지침', version:'v1', issuedAt:'2021-06-17', reason:'mentioned'};

test('retired matches show title, version, issue date and a retired badge', () => {
  const out = html({items:[item, {document_id:'doc-x', title:'폐기 화물 지침', version:'', reason:'keyword'}]});
  assert.match(out, /data-testid="retired-matches"/);
  assert.match(out, /<span class="badge warn">폐기<\/span>/);
  assert.match(out, /MEPC\.338\(76\) 기준선 지침/);
  assert.match(out, /버전 v1/);
  assert.match(out, /발행일 2021-06-17/);
  assert.match(out, /질문에서 지정한 문서/);
  assert.match(out, /관련 내용 있음/);
  assert.match(out, /답변 근거로 쓰지 않습니다/);
  assert.equal((out.match(/발행일/g) || []).length, 1);
});

test('English answers use English labels', () => {
  const out = html({items:[item], en:true});
  assert.match(out, />Retired</);
  assert.match(out, /Named in the question/);
  assert.match(out, /Issued 2021-06-17/);
});

test('nothing renders without retired matches', () => {
  assert.equal(html({items:undefined}), '');
  assert.equal(html({items:[]}), '');
});

test('the answer view renders the retired notice from the response field', () => {
  const views = readFileSync(new URL('../src/views/views.jsx', import.meta.url), 'utf8');
  assert.match(views, /<RetiredMatches items=\{a\.retiredMatches\} en=\{en\} \/>/);
});
