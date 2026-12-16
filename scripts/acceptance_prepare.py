"""Prepare the server for the final acceptance evaluation (plan 2026-12-09, section 3).

Two passes, so nothing is changed before a person has read what will change:

  plan    read-only. Log in as an admin, inventory documents, ships, users, backups and
          PDF jobs, and write a plan file (new name each run) under
          .verification/acceptance-prepare/. Prints the same plan.
  apply   execute exactly the plan file: backup first, then retire, delete, register the
          RELI-01 restricted document, remove old ships, load + verify 해답 1~3호, and create
          the missing test accounts. Without --yes it only prints the plan again.
  backup  create one backup (use it for the "평가 기준 백업" once everything checks out).

Examples (repository root, on a machine that can reach the server):
  cd backend && uv run python ../scripts/acceptance_prepare.py plan \
      --base-url https://gpusystem.tail7c959d.ts.net:8443 --username <admin>
  cd backend && uv run python ../scripts/acceptance_prepare.py apply \
      --base-url ... --username <admin> --plan ../.verification/acceptance-prepare/plan-<time>.json --yes

Passwords are asked at the prompt (admin: HAEDAP_BENCH_PASSWORD also works) and never written.
Test accounts get one password that you type; the script sets a throwaway first password,
then changes it to yours so the accounts are usable without the forced change screen.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timezone
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

PLAN_DIR = ROOT / ".verification" / "acceptance-prepare"
SHIPS_DIR = ROOT / ".verification" / "acceptance-ships"
RESTRICTED_MD = ROOT / "scripts" / "fixtures" / "acceptance" / "restricted-document.md"
RESTRICTED_ID = "acceptance-reli01-restricted"

# Plan table, section 3. Matching is on the current title (substring).
RETIRE = ("MEPC.338(76)", "MEPC.346(78)")
DELETE = ("황 함유량 안내 요약", "CII 적용 대상", "해사 기본 용어집",
          "저유황유 전환 절차", "HAE-01")
REQUIRED = ("MEPC.352", "MEPC.353", "MEPC.354", "MEPC.355", "MEPC.400", "MEPC.412",
            "MEPC.364(79)", "MEPC.395(82)", "MEPC.338(76)", "MEPC.346(78)",
            "해양환경관리법 (법률", "시행령", "시행규칙", "USCG")
TEST_ACCOUNTS = (("test-admin", "평가 관리자", "admin"),
                 ("test-operator", "평가 운항 담당자", "operator"),
                 ("test-viewer", "평가 열람 전용", "viewer"))
# Terminal extraction states ("partial" = applied with some pages excluded by review).
DONE_JOB_STATES = ("done", "partial", "failed", "cancelled")


# ---------- pure helpers (unit-tested) ----------

def current_documents(documents):
    """One row per logical document: the current revision, deleted ones dropped."""
    return [d for d in documents
            if d.get("currentRevision") and (d.get("meta") or {}).get("status", "active") != "deleted"]


def classify(doc):
    """(action, reason) for one current document."""
    title, meta = doc.get("title", ""), doc.get("meta") or {}
    if doc.get("logical_id") == RESTRICTED_ID:
        return "keep", "RELI-01 제한 문서"
    if any(key in title for key in RETIRE):
        return ("keep", "이미 폐기") if meta.get("status") == "retired" else ("retire", "FUNC-06 폐기 문서 짝")
    if any(key in title for key in DELETE):
        return "delete", "쪽 번호 없는 요약·시연용 가상 문서"
    if meta.get("scope") == "admin":
        return "delete", "관리자 전용 문서(권한 검증은 RELI-01 제한 문서로 대체)"
    return "keep", ""


def missing_required(docs):
    titles = [d.get("title", "") for d in docs]
    return [key for key in REQUIRED if not any(key in title for title in titles)]


def markdown_sections(text):
    """'## 제목' blocks of the restricted document -> [{heading, text}]."""
    sections, heading, lines = [], None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if heading and "".join(lines).strip():
                sections.append({"heading": heading, "text": "\n".join(lines).strip()})
            heading, lines = line[3:].strip(), []
        elif heading:
            lines.append(line)
    if heading and "".join(lines).strip():
        sections.append({"heading": heading, "text": "\n".join(lines).strip()})
    return sections


def build_plan(documents, operations, users, backups, jobs, acceptance_ids):
    docs = current_documents(documents)
    rows = []
    for doc in sorted(docs, key=lambda d: d.get("title", "")):
        action, reason = classify(doc)
        meta = doc.get("meta") or {}
        rows.append({"action": action, "reason": reason, "title": doc.get("title"), "id": doc["id"],
                     "logicalId": doc.get("logical_id"), "scope": meta.get("scope", "all"),
                     "status": meta.get("status", "active"), "metaRevision": meta.get("revision"),
                     "hasPdf": doc.get("hasPdf", False)})
    records = Counter(r.get("ship") for r in operations.get("records", []))
    ships = [{"action": "keep" if s["id"] in acceptance_ids else "remove", "id": s["id"], "name": s.get("name"),
              "version": s.get("version"), "records": records.get(s["id"], 0)}
             for s in operations.get("ships", [])]
    names = {u.get("username") for u in users}
    states = Counter(j.get("state") for j in jobs)
    busy = [{"title": j.get("title") or j.get("logicalId"), "state": j.get("state"), "indexes": j.get("indexes")}
            for j in jobs if j.get("state") not in DONE_JOB_STATES]
    return {
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "documents": rows,
        "missingRequired": missing_required(docs),
        "restrictedPresent": any(d.get("logical_id") == RESTRICTED_ID for d in docs),
        "ships": ships,
        "accountsToCreate": [a[0] for a in TEST_ACCOUNTS if a[0] not in names],
        "users": [{"username": u.get("username"), "role": u.get("role"), "active": u.get("active")} for u in users],
        "latestBackup": backups[0] if backups else None,
        "pdfJobs": {"states": dict(states), "notFinished": busy},
    }


def describe(plan, log=print):
    log(f"[계획] {plan['createdAt']}")
    groups = {"retire": "폐기로 변경", "delete": "삭제(문서 상태 deleted, 백업으로 복구 가능)", "keep": "유지"}
    for action, label in groups.items():
        rows = [d for d in plan["documents"] if d["action"] == action]
        log(f"\n문서 · {label}: {len(rows)}건")
        for d in rows:
            extra = f" — {d['reason']}" if d["reason"] else ""
            log(f"  - {d['title']} [{d['status']}, 범위 {d['scope']}{', PDF' if d['hasPdf'] else ''}]{extra}")
    if plan["missingRequired"]:
        log(f"\n! 라벨 근거 문서 중 찾지 못한 것: {', '.join(plan['missingRequired'])}")
    log(f"\n제한 문서(RELI-01): {'이미 있음' if plan['restrictedPresent'] else '등록 예정 (열람 범위 operator)'}")
    log("\n선박:")
    for s in plan["ships"]:
        log(f"  - {s['name']}: 운항 기록 {s['records']}건 → {'유지' if s['action'] == 'keep' else '기록과 함께 삭제'}")
    log("  - 해답 1~3호: 없으면 적재 후 대조")
    log(f"\n테스트 계정 생성: {', '.join(plan['accountsToCreate']) or '없음(모두 있음)'}")
    backup = plan["latestBackup"]
    log(f"최근 백업: {backup['createdAt'] + ' ' + backup['label'] if backup else '없음'}")
    jobs = plan["pdfJobs"]
    log(f"PDF 작업 상태: {jobs['states'] or '없음'}")
    for job in jobs["notFinished"]:
        log(f"  ! 진행 중: {job['title']} ({job['state']}) 색인 {job['indexes']}")


# ---------- server calls ----------

def connect(base_url, username, password=None):
    import httpx
    from benchmark_latency import login
    client = httpx.Client(base_url=base_url, follow_redirects=False, timeout=120)
    password = password or os.getenv("HAEDAP_BENCH_PASSWORD") or getpass.getpass(f"{username} 비밀번호: ")
    return client, login(client, username, password)


def get(client, headers, path):
    response = client.get(path, headers=headers)
    if response.status_code != 200:
        raise SystemExit(f"{path} 조회 실패: HTTP {response.status_code} {response.text[:300]}")
    return response.json()


def post(client, headers, path, body, what):
    response = client.post(path, headers=headers, json=body)
    if response.status_code != 200:
        raise SystemExit(f"{what} 실패: HTTP {response.status_code} {response.text[:400]}")
    return response.json()


def change(client, headers, kind, payload, what):
    return post(client, headers, "/api/changes", {"kind": kind, "payload": payload}, what)


def inventory(client, headers):
    from acceptance_ships import ship_id
    return build_plan(
        get(client, headers, "/api/documents").get("documents", []),
        get(client, headers, "/api/operations"),
        get(client, headers, "/api/users").get("users", []),
        get(client, headers, "/api/backups").get("backups", []),
        get(client, headers, "/api/document-extractions").get("jobs", []),
        {ship_id(k) for k in ("ship-1", "ship-2", "ship-3")},
    )


def make_backup(client, headers, log=print):
    backup = post(client, headers, "/api/backups", {}, "백업 생성")["backup"]
    log(f"백업 생성: {backup.get('id')} {backup.get('createdAt', '')}")
    return backup


def new_name(directory: Path, stem):
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = directory / f"{stem}-{stamp}.json"
    assert not path.exists()
    return path


def plan_command(args):
    client, headers = connect(args.base_url, args.username)
    plan = inventory(client, headers)
    path = new_name(PLAN_DIR, "plan")
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    describe(plan)
    print(f"\n계획 파일: {path.relative_to(ROOT)}")
    print("내용을 확인한 뒤 apply --plan <파일> --yes 로 실행하세요.")


def markdown_title(text):
    """The '# ' line; RELI-01 cases match the server title against it."""
    return next(line[2:].strip() for line in text.splitlines() if line.startswith("# "))


def register_restricted(client, headers, log=print):
    source = RESTRICTED_MD.read_text(encoding="utf-8")
    sections = markdown_sections(source)
    document = {"id": RESTRICTED_ID, "kind": "onboard", "title": markdown_title(source),
                "reference": "RELI-01 시험 문서", "version": "1", "reviewedAt": date.today().isoformat(),
                "language": "ko", "sections": sections}
    meta = {"scope": "operator", "status": "active", "issuer": "해답 팀(시험용)"}
    result = change(client, headers, "document.save", {"document": document, "meta": meta}, "제한 문서 등록")
    log(f"제한 문서 등록: {result.get('result', {}).get('status', 'ok')} (절 {len(sections)}개, 범위 operator)")


def ships_load_verify(client, headers, log=print):
    import acceptance_ships as ships_tool
    if not (SHIPS_DIR / "ships.json").exists():
        ships_tool.generate(SHIPS_DIR)
        log(f"테스트 선박 데이터 생성: {SHIPS_DIR.relative_to(ROOT)}")
    ships, records = ships_tool.read(SHIPS_DIR)
    current = ships_tool.operations(client, headers)
    present = {s["id"] for s in current.get("ships", [])}
    if not present & {s["id"] for s in ships}:
        taken = {s["name"] for s in current.get("ships", [])} & {s["name"] for s in ships}
        if taken:
            raise SystemExit(f"같은 이름의 다른 선박이 있습니다: {sorted(taken)}")
        for ship in ships:
            change(client, headers, "ship.save", {**ship, "version": 0}, f"선박 저장 {ship['name']}")
        result = change(client, headers, "operation.import", {"rows": records}, "운항 기록 적재")
        log(f"해답 1~3호 적재: 선박 {len(ships)}척, 기록 {result['result']['count']}건")
        current = ships_tool.operations(client, headers)
    problems = ships_tool.compare(ships, records, current)
    for line in problems[:30]:
        log("  - " + line)
    log("해답 1~3호 대조: 일치" if not problems else f"해답 1~3호 대조: 불일치 {len(problems)}건")
    return not problems


def create_accounts(client, headers, base_url, names, log=print):
    if not names:
        return
    while True:
        password = getpass.getpass(f"테스트 계정({', '.join(names)}) 공통 비밀번호(12자 이상): ")
        if len(password) >= 12 and password == getpass.getpass("한 번 더: "):
            break
        print("12자 이상이고 두 번 같아야 합니다.")
    for username, name, role in TEST_ACCOUNTS:
        if username not in names:
            continue
        first = secrets.token_urlsafe(24)
        post(client, headers, "/api/users", {"username": username, "name": name, "role": role,
                                             "password": first, "active": True}, f"계정 생성 {username}")
        import httpx
        own = httpx.Client(base_url=base_url, follow_redirects=False, timeout=60)
        token = own.get("/api/health").json()["csrfToken"]
        login = own.post("/api/auth/login", json={"username": username, "password": first},
                         headers={"X-Haedap-Token": token})
        if login.status_code != 200:
            raise SystemExit(f"{username} 첫 로그인 실패: HTTP {login.status_code}")
        user = login.json()["user"]
        changed = own.post("/api/auth/password", json={"currentPassword": first, "newPassword": password},
                           headers={"X-Haedap-Token": token, "X-Haedap-Identity": user["id"]})
        if changed.status_code != 200:
            raise SystemExit(f"{username} 비밀번호 설정 실패: HTTP {changed.status_code} {changed.text[:200]}")
        log(f"계정 생성: {username} ({role})")


def apply_command(args):
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    describe(plan)
    if not args.yes:
        print("\n확인만 했습니다. 실행하려면 --yes를 붙이세요.")
        return 0
    client, headers = connect(args.base_url, args.username)
    log_path = new_name(PLAN_DIR, "apply")
    lines = []

    def log(message):
        print(message)
        lines.append(message)

    try:
        log("\n[실행]")
        make_backup(client, headers, log)
        documents = {d["id"]: d for d in get(client, headers, "/api/documents").get("documents", [])}
        for row in plan["documents"]:
            if row["action"] not in ("retire", "delete"):
                continue
            now = documents.get(row["id"])
            if not now or not now.get("currentRevision"):
                raise SystemExit(f"계획 이후 문서가 바뀌었습니다: {row['title']} — 여기서 멈춥니다. plan을 다시 실행하세요.")
            if row["action"] == "retire":
                change(client, headers, "document.save",
                       {"mode": "metadata", "document": {"id": row["logicalId"]}, "expectedId": row["id"],
                        "expectedMetaRevision": (now.get("meta") or {}).get("revision"),
                        "meta": {"status": "retired"}}, f"폐기 변경 {row['title']}")
                log(f"폐기: {row['title']}")
            else:
                change(client, headers, "document.delete", {"id": row["id"]}, f"삭제 {row['title']}")
                log(f"삭제: {row['title']}")
        if not plan["restrictedPresent"]:
            register_restricted(client, headers, log)
        import acceptance_ships as ships_tool
        names = [s["name"] for s in plan["ships"] if s["action"] == "remove"]
        if names:
            ships_tool.remove(None, None, names=names, yes=True, log=log, client=client, headers=headers)
        ok = ships_load_verify(client, headers, log)
        create_accounts(client, headers, args.base_url, plan["accountsToCreate"], log)
        after = inventory(client, headers)
        jobs = after["pdfJobs"]
        log(f"\nPDF 작업 상태: {jobs['states']}; 진행 중 {len(jobs['notFinished'])}건")
        log("완료. 화면에서 확인한 뒤 backup 명령으로 '평가 기준 백업'을 만드세요." if ok
            else "선박 대조 불일치가 있어 평가 기준 백업 전에 확인이 필요합니다.")
    finally:
        log_path.write_text(json.dumps({"plan": args.plan, "log": lines}, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        print(f"실행 기록: {log_path.relative_to(ROOT)}")
    return 0


def backup_command(args):
    client, headers = connect(args.base_url, args.username)
    make_backup(client, headers)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("plan", "apply", "backup"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--plan", help="apply: plan 명령이 만든 파일")
    parser.add_argument("--yes", action="store_true", help="apply: 실제로 실행")
    args = parser.parse_args(argv)
    if args.action == "apply" and not args.plan:
        parser.error("apply에는 --plan이 필요합니다.")
    return {"plan": plan_command, "apply": apply_command, "backup": backup_command}[args.action](args) or 0


if __name__ == "__main__":
    sys.exit(main())
