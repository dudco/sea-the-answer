// Display rules for answers whose calculation/lookup tool failed (status "tool_failed", RELI-02).
// A failed tool answer carries no numbers; never render an empty calculation card for it.

export function isToolFailure(answer) {
  return answer?.status === 'tool_failed';
}

const finite = (value) => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));

// Calculation cards to show: none for a failed tool, and only runs that carry their headline numbers.
export function displayToolRuns(answer) {
  if (isToolFailure(answer) || !Array.isArray(answer?.toolRuns)) return [];
  return answer.toolRuns.filter((run) => run && typeof run === 'object'
    && (run.name === 'voyage_time' ? finite(run.elapsedHours) && finite(run.clockHours)
      : finite(run.emission) && finite(run.intensity)));
}

export function toolFailureNotice(answer, en = false) {
  const code = answer?.toolFailure?.errorCode;
  if (typeof answer?.notice === 'string' && answer.notice) return answer.notice;
  return (en
    ? 'The requested calculation or lookup tool could not run, so no result was produced. Try again later or contact an administrator.'
    : '요청한 계산·조회 도구를 실행하지 못해 결과를 만들지 않았습니다. 잠시 후 다시 시도하거나 관리자에게 문의해 주세요.')
    + (code ? (en ? ` (error code: ${code})` : ` (오류 코드: ${code})`) : '');
}
