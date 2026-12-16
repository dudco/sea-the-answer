"""Check acceptance labels against the repository PDFs (test plan P7, label confirmation).

For every case with evidence pages, the case's ``source_quote`` must appear on the labelled
page(s) of the original PDF in backend/knowledge/documents/. Quotes elided with "…" or "/" are
checked fragment by fragment. Text documents without pages (RELI-01) are skipped. Needs
poppler's ``pdftotext``. Reports only; it never edits the case files.

  python scripts/acceptance_label_check.py            # all case files
  python scripts/acceptance_label_check.py --json out.json
"""

from __future__ import annotations

import argparse
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "scripts" / "fixtures" / "acceptance"
DOCUMENTS = ROOT / "backend" / "knowledge" / "documents"
# Server title fragment (as written in ``evidence[].document``) -> repository file.
FILES = (("해양환경관리법 시행령", "해양환경관리법 시행령(대통령령)(제36478호)(20260828).pdf"),
         ("해양환경관리법 시행규칙", "해양환경관리법 시행규칙(해양수산부령)(제00829호)(20261006).pdf"),
         ("해양환경관리법 (법률", "kr-marine-environment-management-act.pdf"),
         ("선박안전법", "kr-ship-safety-act.pdf"), ("선박직원법", "kr-ship-officers-act.pdf"),
         ("해상교통안전법", "kr-maritime-traffic-safety-act.pdf"), ("USCG", "uscg-navigation-rules-handbook-2024.pdf"),
         ("MEPC.400(83)", "MEPC 83-17-Add.1 - Annex 4.pdf"),
         ("MEPC 84/16/Add.2", "MEPC 84-16-Add.2 - Report Of The Marine Environment Protection Committee On Its "
                              "Eighty-Fourth Session (Secretariat).pdf"))
STRIP = re.compile(r"[\s ·•“”\"'‘’()（）\-–—,.:;]")


def norm(text):
    return STRIP.sub("", text or "").lower()


def fragments(quote):
    """Comparable pieces of a quote; '…' and '/' mark omitted text."""
    return [piece for piece in (norm(part)[:40] for part in re.split(r"…|/", quote or "")) if len(piece) >= 4]


def pdf_for(document):
    for key, name in FILES:
        if key in document:
            return DOCUMENTS / name
    match = re.match(r"MEPC\.\d+\(\d+\)", document)
    if match:
        return DOCUMENTS / f"{match[0]}.pdf"
    raise KeyError(f"원본 PDF를 모르는 문서: {document}")


@lru_cache(maxsize=None)
def page_text(path: Path, page: int) -> str:
    result = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-layout", str(path), "-"],
                            capture_output=True, text=True, check=True)
    return result.stdout


def check_case(case, read=page_text):
    """One row per labelled document: which quote fragments its pages contain."""
    rows = []
    for target in (case.get("expected") or {}).get("evidence") or []:
        if not target.get("pages"):
            continue
        path = pdf_for(target["document"])
        text = norm("".join(read(path, page) for page in target["pages"]))
        found = {piece: piece in text for piece in fragments(case.get("source_quote"))}
        rows.append({"document": target["document"], "pages": target["pages"], "fragments": found,
                     "ok": bool(found) and all(found.values())})
    return rows


def run(case_dir=CASES, read=page_text):
    report = []
    for path in sorted(case_dir.glob("*.json")):
        for case in json.loads(path.read_text(encoding="utf-8")):
            rows = check_case(case, read)
            if rows:
                # Alternative evidence (e.g. MEPC.395(82) for the missing MEPC.364(79) CF table) is laid
                # out differently; the case passes when one labelled document carries the whole quote.
                report.append({"file": path.name, "id": case["id"], "ok": any(r["ok"] for r in rows), "targets": rows})
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", type=Path, help="결과를 새 JSON 파일로 저장")
    args = parser.parse_args(argv)
    report = run()
    bad = [r for r in report if not r["ok"]]
    for row in bad:
        missing = {t["document"]: [k for k, v in t["fragments"].items() if not v] for t in row["targets"]}
        print(f"  - {row['file']} {row['id']}: {missing}")
    print(f"쪽 번호가 있는 정답 {len(report)}건 중 원문 일치 {len(report) - len(bad)}건, 불일치 {len(bad)}건")
    if args.json:
        if args.json.exists():
            raise SystemExit(f"이미 있는 파일입니다: {args.json}")
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
