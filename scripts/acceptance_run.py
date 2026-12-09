"""Common runner for the acceptance evaluation (test plan P1).

Logs in once, then sends every case of one or more case files to a running server
in order: ``/api/ask`` (each question is a new conversation) or ``/api/search``.
For every request it keeps the full response, the client wall time and a short
summary (routing, data tools, evidence locations, status) in one new JSON file.
Scoring is a separate step (``acceptance_score.py``); this script judges nothing.

Case file: a JSON list of objects with at least ``id`` and ``question``; optional
``endpoint`` ("ask" default, or "search"), ``repeat`` (default 1), ``context`` (sent as is),
``language`` (default "auto") and ``expected`` (ignored here, read by the scorer).

Example (repository root, or inside the backend container with scripts mounted):
  python scripts/acceptance_run.py --base-url https://gpusystem.tail7c959d.ts.net:8443 \
      --username test-operator --cases scripts/fixtures/acceptance/func01-routing.json \
      --output .verification/acceptance/func01-run1.json --warmup 1
The password is read from HAEDAP_BENCH_PASSWORD or asked at the prompt; it is never written.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_latency import ask_breakdown, login, percentile  # noqa: E402

ENDPOINTS = {"ask": "/api/ask", "search": "/api/search"}
WARMUP_QUESTION = "MARPOL 부속서 VI의 황 함유량 기준 알려줘"


def load_cases(paths):
    cases, seen = [], set()
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        items = data["cases"] if isinstance(data, dict) else data
        if not isinstance(items, list) or not items:
            raise ValueError(f"{path}: 케이스 목록이 비어 있습니다.")
        for case in items:
            if not isinstance(case, dict) or not case.get("id") or not str(case.get("question") or "").strip():
                raise ValueError(f"{path}: id와 question이 필요합니다: {case!r}"[:300])
            if case["id"] in seen:
                raise ValueError(f"케이스 id 중복: {case['id']}")
            if case.get("endpoint", "ask") not in ENDPOINTS:
                raise ValueError(f"{case['id']}: endpoint는 ask 또는 search")
            seen.add(case["id"])
            cases.append({**case, "_file": Path(path).name})
    return cases


def evidence_brief(items):
    """Where each evidence item points (no chunk text): the fields PERF-01/02 score on."""
    out = []
    for rank, item in enumerate(items or [], 1):
        if not isinstance(item, dict):
            continue
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        out.append({"rank": rank, "chunk": item.get("id"), "document_id": item.get("document_id"),
                    "title": item.get("title"), "page": item.get("page"), "heading": item.get("heading"),
                    "reference": item.get("reference") or meta.get("sourceReference") or meta.get("reference"),
                    "version": item.get("version"), "status": meta.get("status")})
    return out


def summarize(endpoint, body, wall):
    if endpoint == "search":
        return {"wall_s": round(wall, 3), "evidence": evidence_brief(body.get("evidence"))}
    row = ask_breakdown(body, wall)
    calls = (body.get("routing") or {}).get("toolCalls") or []
    row.update(
        data_tools=[c.get("name") for c in calls if isinstance(c, dict) and c.get("name") != "search_documents"],
        tool_status=[c.get("status") for c in calls if isinstance(c, dict) and c.get("name") != "search_documents"],
        task=body.get("task"), language=body.get("language"), notice=body.get("notice"),
        report_draft=bool(body.get("reportDraft")), retired=[m.get("title") for m in body.get("retiredMatches") or []],
        statements=[s.get("text") for s in body.get("statements") or [] if isinstance(s, dict)],
        evidence=evidence_brief(body.get("evidence")),
        tool_runs=[r.get("name") for r in body.get("toolRuns") or [] if isinstance(r, dict)])
    return row


def send(client, headers, case, timeout):
    endpoint = case.get("endpoint", "ask")
    payload = {"question": case["question"]}
    if endpoint == "ask":
        payload.update(language=case.get("language", "auto"), **({"context": case["context"]} if case.get("context") else {}))
    started = perf_counter()
    try:
        response = client.post(ENDPOINTS[endpoint], json=payload, headers=headers, timeout=timeout)
        wall = perf_counter() - started
        try:
            body = response.json()
        except ValueError:
            body = {"raw": response.text[:2000]}
    except httpx.HTTPError as exc:
        return {"status_code": None, "wall_s": round(perf_counter() - started, 3), "error": type(exc).__name__,
                "response": None, "summary": None}
    ok = response.status_code == 200
    return {"status_code": response.status_code, "wall_s": round(wall, 3),
            "error": None if ok else f"HTTP {response.status_code} {body.get('code', '') if isinstance(body, dict) else ''}".strip(),
            "response": body, "summary": summarize(endpoint, body, wall) if ok and isinstance(body, dict) else None}


def run(base_url, username, password, cases, *, timeout=180, warmup=0, client=None, log=print):
    client = client or httpx.Client(base_url=base_url, follow_redirects=False)
    headers = login(client, username, password)
    me = client.get("/api/health", headers=headers)
    role = (me.json().get("user") or {}).get("role") if me.status_code == 200 else None
    for index in range(warmup):
        result = send(client, headers, {"id": "warmup", "question": WARMUP_QUESTION}, timeout)
        log(f"  워밍업 {index + 1}: {result['wall_s']}s {result['error'] or ''}")
    rows = []
    for case in cases:
        for repeat in range(1, int(case.get("repeat", 1)) + 1):
            result = send(client, headers, case, timeout)
            rows.append({"id": case["id"], "set": case.get("set"), "file": case["_file"], "repeat": repeat,
                         "endpoint": case.get("endpoint", "ask"), "question": case["question"], **result})
            brief = result["summary"] or {}
            log(f"  {case['id']:<24} #{repeat} {result['wall_s']:>7}s "
                f"{result['error'] or ','.join(brief.get('data_tools') or []) or brief.get('status') or ''}")
    walls = [r["wall_s"] for r in rows if not r["error"] and r["endpoint"] == "ask"]
    return {"base_url_host": httpx.URL(base_url).host, "username": username, "role": role, "rows": rows,
            "summary": {"requests": len(rows), "errors": sum(bool(r["error"]) for r in rows),
                        "ask_p50_s": percentile(walls, 50), "ask_p95_s": percentile(walls, 95),
                        "warmup": warmup}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--cases", type=Path, action="append", required=True, help="여러 번 지정 가능")
    parser.add_argument("--case", action="append", dest="only", default=[], help="이 id만 실행 (여러 번)")
    parser.add_argument("--output", type=Path, required=True, help="새 파일로만 저장 (덮어쓰지 않음)")
    parser.add_argument("--warmup", type=int, default=0, help="측정 전 버리는 요청 수")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--commit", default="", help="서버 기준 커밋(기록용)")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error(f"출력 파일이 이미 있습니다: {args.output}")
    cases = load_cases(args.cases)
    if args.only:
        cases = [c for c in cases if c["id"] in set(args.only)]
        missing = set(args.only) - {c["id"] for c in cases}
        if missing:
            parser.error(f"없는 케이스 id: {sorted(missing)}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:  # claim the name before the long run
        password = os.getenv("HAEDAP_BENCH_PASSWORD") or getpass.getpass("비밀번호: ")
        started = datetime.now(timezone.utc).isoformat()
        print(f"{args.base_url} — 케이스 {len(cases)}개 ({args.username})")
        report = run(args.base_url, args.username, password, cases, timeout=args.timeout, warmup=args.warmup)
        report.update(started_at=started, finished_at=datetime.now(timezone.utc).isoformat(), commit=args.commit,
                      case_files={p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in args.cases})
        stream.write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    s = report["summary"]
    print(f"요청 {s['requests']}건 · 오류 {s['errors']}건 · ask P50 {s['ask_p50_s']} · P95 {s['ask_p95_s']}")
    print(f"저장: {args.output}")
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
