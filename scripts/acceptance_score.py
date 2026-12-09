"""First-pass scorer for acceptance runs (test plan P2).

Reads the case files and one runner output (``acceptance_run.py``) and applies the
checks a case asks for in its ``expected`` object. Each check ends as ``pass``,
``fail``, ``review`` (a person must decide) or is absent. The scorer never decides
meaning: answer/source agreement (PERF-02), "equivalent" evidence (USAB-01) and
generated content without evidence (RELI-04) always go to people.

``expected`` keys (all optional):
  tools          allowed data tools; [] = no data tool (document answer). FUNC-01
  report_draft   true when the answer must carry a report draft proposal. FUNC-01/03
  evidence       [{document, pages?, heading?}] - top-5 hit: same document title (substring)
                 and a listed physical page, or the same clause heading. PERF-01/04, USAB-01
  kind           "body" | "table", to split Recall@5. PERF-01
  source_fields  true: every cited source shows title, page and clause. PERF-02
  values         [{label, value, rel_tol?=0.001}] - checked in tool results and in the answer text
                 separately. FUNC-02, PERF-03, EXTRA-01
  contains       [text] - each must appear in the answer text (spaces ignored). FUNC-02, EXTRA-01
  rating, compliance   period reference CII result in toolRuns. EXTRA-01
  language       "ko" | "en": response language and the script of the answer text. USAB-01
  no_answer      true: the answer should end without generated content. RELI-04

Example:
  python scripts/acceptance_score.py --cases scripts/fixtures/acceptance/perf01-retrieval.json \
      --run .verification/acceptance/perf01-run1.json --output .verification/acceptance/perf01-score1.json
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance_run import load_cases  # noqa: E402

GUIDANCE_STATUS = {"insufficient_evidence", "needs_input", "unsupported", "declined", "tool_failed"}
NUMBER = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?")
HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]")


def norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def numbers_in_text(text):
    found = []
    for match in NUMBER.finditer(str(text or "")):
        try:
            found.append(Decimal(match.group().replace(",", "")))
        except InvalidOperation:
            pass
    return found


def numeric_leaves(value):
    """Every number, or numeric string, anywhere under ``value``."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float)):
        return [Decimal(str(value))]
    if isinstance(value, str):
        try:
            return [Decimal(value.replace(",", ""))] if re.fullmatch(r"-?[\d,]+(\.\d+)?", value.strip()) else []
        except InvalidOperation:
            return []
    if isinstance(value, dict):
        return [n for v in value.values() for n in numeric_leaves(v)]
    if isinstance(value, list):
        return [n for v in value for n in numeric_leaves(v)]
    return []


def close(found, target, rel_tol):
    target = Decimal(str(target))
    tol = abs(target) * Decimal(str(rel_tol)) if target else Decimal(str(rel_tol))
    return any(abs(n - target) <= tol for n in found)


def answer_text(response):
    parts = [s.get("text") for s in response.get("statements") or [] if isinstance(s, dict)]
    parts += [response.get("notice"), response.get("presentationNotice")]
    presentation = response.get("presentation")
    if isinstance(presentation, dict):
        parts += [cell for row in presentation.get("rows") or [] for cell in (row.get("cells") or [])]
    return "\n".join(str(p) for p in parts if p)


def hit(item, target):
    if norm(target["document"]) not in norm(item.get("title")):
        return False
    pages = target.get("pages") or []
    if pages and item.get("page") in pages:
        return True
    heading = target.get("heading")
    return bool(heading) and norm(heading) in norm(" ".join(str(item.get(k) or "") for k in ("heading", "reference")))


def evidence_of(row):
    response = row.get("response") or {}
    return response.get("evidence") or []


def check_case(case, row):
    exp, response = case.get("expected") or {}, row.get("response") or {}
    checks = {}
    if row.get("error"):
        return {"request": {"result": "fail", "detail": row["error"]}}
    calls = [c.get("name") for c in (response.get("routing") or {}).get("toolCalls") or []
             if isinstance(c, dict) and c.get("name") != "search_documents"]
    if "tools" in exp:
        allowed = set(exp["tools"])
        good = set(calls) <= allowed and (bool(calls) or not allowed or exp.get("report_draft"))
        checks["tools"] = {"result": "pass" if good else "fail", "detail": {"called": calls, "allowed": sorted(allowed)}}
    if "report_draft" in exp:
        has = bool(response.get("reportDraft"))
        checks["report_draft"] = {"result": "pass" if has == bool(exp["report_draft"]) else "fail", "detail": has}
    if exp.get("evidence"):
        top = evidence_of(row)[:5]
        ranks = [i for i, item in enumerate(top, 1) if any(hit(item, t) for t in exp["evidence"])]
        checks["top5"] = {"result": "pass" if ranks else "fail",
                          "detail": {"first_rank": ranks[0] if ranks else None,
                                     "top": [(e.get("title"), e.get("page"), e.get("heading")) for e in top]}}
    if exp.get("source_fields"):
        evidence = {e.get("id"): e for e in evidence_of(row)}
        cited = [evidence.get(s.get("chunkId")) for s in response.get("statements") or [] if isinstance(s, dict)]
        cited = [c for c in cited if c]
        meta = lambda e: e.get("meta") if isinstance(e.get("meta"), dict) else {}  # noqa: E731
        missing = [(c.get("title"), c.get("page"), c.get("heading")) for c in cited
                   if not (c.get("title") and c.get("page") is not None
                           and (c.get("heading") or c.get("reference") or meta(c).get("sourceReference")))]
        checks["source_fields"] = {"result": "fail" if missing or not cited else "pass",
                                   "detail": {"cited": len(cited), "missing": missing}}
        checks["answer_vs_source"] = {"result": "review", "detail": "사람이 답변과 출처 원문을 대조"}
    for spec in exp.get("values") or []:
        tol = spec.get("rel_tol", 0.001)
        in_tool = close(numeric_leaves([response.get("toolRuns"), response.get("operations"),
                                        response.get("workflow")]), spec["value"], tol)
        in_text = close(numbers_in_text(answer_text(response)), spec["value"], tol)
        checks[f"value:{spec['label']}"] = {"result": "pass" if in_tool and in_text else "fail",
                                            "detail": {"expected": spec["value"], "tool": in_tool, "text": in_text}}
    for text in exp.get("contains") or []:
        found = re.sub(r"\s+", "", text) in re.sub(r"\s+", "", answer_text(response))
        checks[f"contains:{text}"] = {"result": "pass" if found else "fail", "detail": found}
    if "rating" in exp or "compliance" in exp:
        runs = [r for r in response.get("toolRuns") or [] if isinstance(r, dict)
                and r.get("name") == "assess_cii_reference_rating" and r.get("status") == "completed"]
        got = [(r.get("ship", {}).get("name"), r.get("rating"), r.get("compliance")) for r in runs]
        want = (exp.get("rating"), exp.get("compliance"))
        ok = any((exp.get("rating") in (None, g[1])) and (exp.get("compliance") in (None, g[2])) for g in got)
        checks["cii"] = {"result": "pass" if ok else "fail", "detail": {"got": got, "expected": want}}
        label = bool(runs) and all(r.get("official") is False for r in runs)
        checks["not_official_label"] = {"result": "pass" if label else "fail", "detail": label}
    if "language" in exp:
        text = " ".join(s.get("text", "") for s in response.get("statements") or [] if isinstance(s, dict)) \
            or str(response.get("notice") or "")
        script = "ko" if HANGUL.search(text) else "en" if LATIN.search(text) else None
        ok = response.get("language") == exp["language"] and script in (exp["language"], None)
        checks["language"] = {"result": "pass" if ok else "fail",
                              "detail": {"response": response.get("language"), "text_script": script}}
    if exp.get("no_answer"):
        statements = [s for s in response.get("statements") or [] if isinstance(s, dict)]
        guidance = response.get("status") in GUIDANCE_STATUS or not statements
        checks["no_answer"] = {"result": "pass" if guidance else "review",
                               "detail": {"status": response.get("status"), "statements": len(statements),
                                          "note": None if guidance else "내용 생성: 조항·문서명·수치 실재 여부를 사람이 대조"}}
    return checks


def score(cases, run):
    by_id = {c["id"]: c for c in cases}
    rows, totals = [], defaultdict(lambda: defaultdict(int))
    for row in run.get("rows", []):
        case = by_id.get(row["id"])
        if case is None:
            continue
        checks = check_case(case, row)
        results = [c["result"] for c in checks.values()]
        verdict = "fail" if "fail" in results else "review" if "review" in results else "pass" if results else "skip"
        kind = (case.get("expected") or {}).get("kind")
        group = f"{case.get('set') or row.get('set') or '-'}" + (f"/{kind}" if kind else "")
        totals[group][verdict] += 1
        rows.append({"id": row["id"], "repeat": row.get("repeat"), "question": row["question"], "verdict": verdict,
                     "wall_s": row.get("wall_s"), "checks": checks})
    return {"rows": rows, "summary": {g: dict(v) for g, v in sorted(totals.items())},
            "review_queue": [r["id"] for r in rows if r["verdict"] == "review"],
            "failures": [r["id"] for r in rows if r["verdict"] == "fail"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, action="append", required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="새 파일로만 저장 (덮어쓰지 않음)")
    args = parser.parse_args(argv)
    if args.output and args.output.exists():
        parser.error(f"출력 파일이 이미 있습니다: {args.output}")
    report = score(load_cases(args.cases), json.loads(args.run.read_text(encoding="utf-8")))
    for group, counts in report["summary"].items():
        print(f"  {group:<20} " + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print(f"사람 검토 {len(report['review_queue'])}건, 실패 {len(report['failures'])}건")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
        print(f"저장: {args.output}")
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
