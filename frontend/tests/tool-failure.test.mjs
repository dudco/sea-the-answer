import test from 'node:test';
import assert from 'node:assert/strict';
import { displayToolRuns, isToolFailure, toolFailureNotice } from '../src/lib/tool-failure.js';

const failed = {
  status: 'tool_failed', task: 'tool', warnings: ['TOOL_EXECUTION_FAILED'], toolRuns: [],
  notice: '요청한 계산·조회 도구를 실행하지 못해 결과를 만들지 않았습니다. (오류 코드: FAULT_INJECTED_TOOL_EXECUTION)',
  toolFailure: { tool: 'calculate_emissions', errorCode: 'FAULT_INJECTED_TOOL_EXECUTION' },
};

test('a tool_failed answer is detected and shows no calculation cards', () => {
  assert.equal(isToolFailure(failed), true);
  assert.deepEqual(displayToolRuns(failed), []);
  // Even if a stale run slipped in, a failed answer never renders a card.
  assert.deepEqual(displayToolRuns({ ...failed, toolRuns: [{ name: 'calculate_emissions', emission: 1, intensity: 2 }] }), []);
  assert.equal(isToolFailure({ status: 'completed' }), false);
  assert.equal(isToolFailure(null), false);
});

test('calculation cards need their numbers, so no "CO₂ undefined" card is drawn', () => {
  const runs = [
    { name: 'calculate_emissions', emission: 15.57, intensity: 31.14 },
    { name: 'calculate_emissions' },
    { name: 'calculate_emissions', emission: null, intensity: 2 },
    { name: 'voyage_time', elapsedHours: 24, clockHours: 23 },
    { name: 'voyage_time', elapsedHours: 'x', clockHours: 1 },
    null,
  ];
  assert.deepEqual(displayToolRuns({ status: 'completed', toolRuns: runs }), [runs[0], runs[3]]);
  assert.deepEqual(displayToolRuns({ status: 'completed' }), []);
});

test('the failure notice uses the server text and falls back to a fixed message with the code', () => {
  assert.equal(toolFailureNotice(failed), failed.notice);
  const bare = { ...failed, notice: '' };
  assert.match(toolFailureNotice(bare), /도구를 실행하지 못해.*FAULT_INJECTED_TOOL_EXECUTION/);
  assert.match(toolFailureNotice(bare, true), /could not run.*error code: FAULT_INJECTED_TOOL_EXECUTION/);
});
