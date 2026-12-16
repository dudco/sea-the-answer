"""Test ships for the final acceptance evaluation (test plan P3).

Three bulk carriers in the app's own ships/operations tables:
- 해답 1호 (DWT 81,000): 2026-10-01..10-30, 9,000 nm, 780.0 t HFO -> period reference CII B (met)
- 해답 2호 (DWT 63,500): same days, 8,400 nm, 915.0 t HFO -> E (unmet)
- 해답 3호 (DWT 50,000): three September rows only, for RELI-02 error scenarios; never scored

Daily values vary within +/-5 % around the mean but the period totals are exact.
Expected values (totals, sub-periods, CII) come from the same tool the app runs
(tools/cii_reference.assess), so they are the answer key for PERF-03 and EXTRA-01.

  generate  write ships/operations and expected values (deterministic, no network)
  load      POST them to a running server as an admin (/api/changes)
  verify    read /api/operations back and compare with the generated files
  remove    delete ships and all their operation records through the API (admin; ship.delete).
            Without --name: the three ships above. With --name: those ships by exact name.
            It only lists what it would delete unless --yes is given.

Examples (repository root):
  python scripts/acceptance_ships.py generate --out .verification/acceptance-ships
  python scripts/acceptance_ships.py load --out .verification/acceptance-ships \
      --base-url https://gpusystem.tail7c959d.ts.net:8443 --username admin
  python scripts/acceptance_ships.py verify --out .verification/acceptance-ships --base-url ... --username admin
  python scripts/acceptance_ships.py remove --base-url ... --username admin --name 해답호 --name 별빛호 [--yes]
The password is read from HAEDAP_BENCH_PASSWORD or asked at the prompt; it is never written.
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import getpass
import json
import os
from pathlib import Path
import random
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend" if (ROOT / "backend/api").is_dir() else ROOT
sys.path.insert(0, str(BACKEND))

from tools import cii_reference  # noqa: E402

SEED = 20261009
FACTOR = Decimal("3.114")
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/dudco/sea-the-answer/acceptance")
START, DAYS = date(2026, 10, 1), 30
SPREAD = 0.04  # keeps every day inside +/-5 % after rounding and the residual fix

# (key, name, dwt, from, to, fuel_t, distance_nm, start (lat, lon), end (lat, lon), draft_m)
SCORED = (
    ("ship-1", "해답 1호", 81000, "부산", "뉴캐슬(호주)", "780.0", "9000", (35.0, 129.2), (-33.0, 151.9), 13.4),
    ("ship-2", "해답 2호", 63500, "광양", "포트헤들랜드", "915.0", "8400", (34.8, 127.8), (-20.2, 118.6), 12.6),
)
WEATHER = ("맑음, 북동풍 3", "구름 조금, 동풍 4", "흐림, 남동풍 4", "맑음, 남풍 2", "비, 북풍 5", "구름 많음, 서풍 3")


def ship_id(key):
    return str(uuid.uuid5(NAMESPACE, key))


def dms(value, positive, negative):
    degrees = abs(value)
    whole = int(degrees)
    minutes = round((degrees - whole) * 60)
    if minutes == 60:
        whole, minutes = whole + 1, 0
    return f"{whole}° {minutes:02d}′ {positive if value >= 0 else negative}"


def split(total, rng, places):
    """30 values within +/-5 % of the mean whose sum is exactly ``total``."""
    total, step = Decimal(total), Decimal(1).scaleb(-places)
    noise = [rng.uniform(-SPREAD, SPREAD) for _ in range(DAYS)]
    mean = sum(noise) / DAYS
    mean_value = total / DAYS
    values = [(mean_value * Decimal(str(1 + n - mean))).quantize(step, ROUND_HALF_UP) for n in noise]
    residual = total - sum(values)
    centre = min(range(DAYS), key=lambda i: abs(noise[i] - mean))
    values[centre] += residual
    assert sum(values) == total
    assert all(abs(v / mean_value - 1) <= Decimal("0.05") for v in values), "daily value outside +/-5 %"
    return values


def ships_and_records(seed=SEED):
    rng = random.Random(seed)
    ships, records = [], []
    for index, (key, name, dwt, origin, dest, fuel, distance, a, b, draft) in enumerate(SCORED, 1):
        sid = ship_id(key)
        ships.append({"id": sid, "name": name, "type": "Bulk carrier", "dwt": dwt, "imo": "",
                      "from": origin, "to": dest})
        fuels, distances = split(fuel, rng, 2), split(distance, rng, 1)
        run = Decimal(0)
        for day in range(DAYS):
            run += distances[day]
            share = float(run / Decimal(distance))
            lat, lon = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
            records.append({
                "id": str(uuid.uuid5(NAMESPACE, f"{key}/{day + 1:02d}")), "ship": sid,
                "date": (START + timedelta(days=day)).isoformat(), "fuel": float(fuels[day]),
                "factor": float(FACTOR), "distance": float(distances[day]),
                "speed": float((distances[day] / 24).quantize(Decimal("0.01"), ROUND_HALF_UP)),
                "position": f"{dms(lat, 'N', 'S')} / {dms(lon, 'E', 'W')}",
                "voyage": f"HD{index}-2610", "fuelType": "HFO", "weather": rng.choice(WEATHER),
                "draft": round(draft + rng.uniform(-0.2, 0.2), 1), "engineHours": 24, "note": ""})
    spare = ship_id("ship-3")
    ships.append({"id": spare, "name": "해답 3호", "type": "Bulk carrier", "dwt": 50000, "imo": "",
                  "from": "인천", "to": "싱가포르"})
    for day, (fuel, distance) in enumerate(((24.6, 288.0), (25.1, 291.5), (24.8, 289.2)), 28):
        records.append({"id": str(uuid.uuid5(NAMESPACE, f"ship-3/{day}")), "ship": spare,
                        "date": f"2026-09-{day}", "fuel": fuel, "factor": float(FACTOR), "distance": distance,
                        "speed": round(distance / 24, 2), "position": "", "voyage": "HD3-2609",
                        "fuelType": "HFO", "weather": "", "draft": None, "engineHours": 24,
                        "note": "RELI-02 시나리오 전용 기록"})
    return ships, records


def summary(ship, start, end, records):
    rows = [r for r in records if r["ship"] == ship["id"] and start <= r["date"] <= end]
    fuel = sum(Decimal(str(r["fuel"])) for r in rows)
    co2 = sum(Decimal(str(r["fuel"])) * Decimal(str(r["factor"])) for r in rows)
    distance = sum(Decimal(str(r["distance"])) for r in rows)
    cii = cii_reference.assess(ship, start, end, rows)
    out = {"ship": ship["name"], "from": start, "to": end, "records": len(rows), "fuel_t": str(fuel),
           "co2_t": str(co2), "distance_nm": str(distance),
           "simple_intensity_g_per_dwt_nm": str((co2 * 10**6 / (Decimal(ship["dwt"]) * distance)).quantize(
               Decimal("0.0001"), ROUND_HALF_UP)) if distance else None,
           "avg_speed_kn": str((sum(Decimal(str(r["speed"])) for r in rows) / len(rows)).quantize(
               Decimal("0.01"), ROUND_HALF_UP)) if rows else None}
    if cii["status"] == "completed":
        out["cii"] = {k: cii[k]["display"] for k in ("attainedCii", "referenceCii", "requiredCii")}
        out["cii"]["boundaries"] = {k: v["display"] for k, v in cii["boundaries"].items()}
        out["cii"].update(rating=cii["rating"], compliance=cii["compliance"], warnings=cii["warnings"])
    else:
        out["cii"] = {"status": cii["status"], "reason": cii["reason"]}
    return out


def expected(ships, records):
    by_name = {s["name"]: s for s in ships}
    one, two = by_name["해답 1호"], by_name["해답 2호"]
    full = ("2026-10-01", "2026-10-30")
    periods = {
        "ship1_full": summary(one, *full, records), "ship2_full": summary(two, *full, records),
        "ship1_oct01_10": summary(one, "2026-10-01", "2026-10-10", records),
        "ship2_oct21_30": summary(two, "2026-10-21", "2026-10-30", records),
    }
    two_full = periods["ship2_full"]["cii"]
    target = Decimal(two_full["boundaries"][list(two_full["boundaries"])[2]])  # C/D boundary
    attained = Decimal(two_full["attainedCii"])
    last = {s["name"]: max((r for r in records if r["ship"] == s["id"]), key=lambda r: r["date"])
            for s in (one, two)}
    return {
        "seed": SEED, "factor": str(FACTOR), "periods": periods,
        "perf03": {"1": "ship1_full", "2": "ship2_full", "3": "ship1_oct01_10", "4": "ship2_oct21_30",
                   "5": {"fuel_t": "100", "factor": "3.114", "dwt": "30000", "distance_nm": "2000",
                         "co2_t": "311.4", "intensity_g_per_dwt_nm": "5.19"}},
        "extra01": {
            "1": {"ship": "해답 1호", "rating": periods["ship1_full"]["cii"]["rating"],
                  "compliance": periods["ship1_full"]["cii"]["compliance"]},
            "2": {"ship": "해답 1호", "rating": periods["ship1_full"]["cii"]["rating"],
                  "compliance": periods["ship1_full"]["cii"]["compliance"]},
            "3": {"ship": "해답 2호", "rating": two_full["rating"], "compliance": two_full["compliance"]},
            "4": {"ship": "해답 2호", "rating": two_full["rating"], "compliance": two_full["compliance"]},
            "5": {"unmet_ships": [n for n, k in (("해답 1호", "ship1_full"), ("해답 2호", "ship2_full"))
                                  if periods[k]["cii"]["compliance"] == "unmet"]},
            "6": {"ship": "해답 2호", "below": str(target),
                  "reduction_percent": str(((attained - target) / attained * 100).quantize(Decimal("0.1"), ROUND_HALF_UP))},
            "7": {"ship": "해답 1호", "from": "2026-10-01", "to": "2026-10-10",
                  "rating": periods["ship1_oct01_10"]["cii"]["rating"],
                  "compliance": periods["ship1_oct01_10"]["cii"]["compliance"]},
        },
        "last_records": {n: {k: r[k] for k in ("date", "position", "speed", "voyage", "distance", "fuel")}
                         for n, r in last.items()},
    }


def write_new(path: Path, value):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def generate(out: Path):
    ships, records = ships_and_records()
    out.mkdir(parents=True, exist_ok=True)
    for name in ("ships.json", "operations.json", "expected.json"):
        if (out / name).exists():
            raise SystemExit(f"이미 있습니다: {out / name} (덮어쓰지 않습니다)")
    write_new(out / "ships.json", ships)
    write_new(out / "operations.json", records)
    write_new(out / "expected.json", expected(ships, records))
    return ships, records


def read(out: Path):
    return (json.loads((out / "ships.json").read_text(encoding="utf-8")),
            json.loads((out / "operations.json").read_text(encoding="utf-8")))


def session(base_url, username):
    import httpx
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from benchmark_latency import login
    client = httpx.Client(base_url=base_url, follow_redirects=False, timeout=60)
    password = os.getenv("HAEDAP_BENCH_PASSWORD") or getpass.getpass("비밀번호: ")
    return client, login(client, username, password)


def operations(client, headers):
    """GET /api/operations; an error body must never be read as "no ships"."""
    response = client.get("/api/operations", headers=headers)
    if response.status_code != 200:
        raise SystemExit(f"운항 정보 조회 실패: HTTP {response.status_code} {response.text[:300]}")
    return response.json()


def load(out: Path, base_url, username):
    ships, records = read(out)
    client, headers = session(base_url, username)
    current = operations(client, headers)
    taken = {s["name"] for s in current.get("ships", [])} & {s["name"] for s in ships}
    if taken:
        raise SystemExit(f"같은 이름의 선박이 이미 있습니다: {sorted(taken)} — 적재하지 않았습니다.")
    for ship in ships:
        response = client.post("/api/changes", headers=headers,
                               json={"kind": "ship.save", "payload": {**ship, "version": 0}})
        if response.status_code != 200:
            raise SystemExit(f"선박 저장 실패 {ship['name']}: HTTP {response.status_code} {response.text[:300]}")
    response = client.post("/api/changes", headers=headers, json={"kind": "operation.import", "payload": {"rows": records}})
    if response.status_code != 200:
        raise SystemExit(f"운항 기록 저장 실패: HTTP {response.status_code} {response.text[:500]}")
    print(f"선박 {len(ships)}척, 운항 기록 {response.json()['result']['count']}건을 적재했습니다.")


def compare(ships, records, current):
    """Differences between generated rows and what the server returns (empty list = identical)."""
    ids = {s["id"] for s in ships}
    server = {r["id"]: r for r in current.get("records", []) if r.get("ship") in ids}
    problems = []
    for ship in ships:
        found = next((s for s in current.get("ships", []) if s["id"] == ship["id"]), None)
        if not found:
            problems.append(f"선박 없음: {ship['name']}")
        elif (found["name"], found["type"], float(found["dwt"])) != (ship["name"], ship["type"], float(ship["dwt"])):
            problems.append(f"선박 정보 다름: {ship['name']}")
    for row in records:
        got = server.pop(row["id"], None)
        if got is None:
            problems.append(f"기록 없음: {row['date']} {row['ship'][:8]}")
            continue
        for key in ("date", "fuel", "factor", "distance", "speed", "position", "voyage"):
            if got.get(key) != row[key]:
                problems.append(f"{row['date']} {key}: {got.get(key)!r} != {row[key]!r}")
    problems += [f"예상 밖 기록: {r['date']} {r['id'][:8]}" for r in server.values()]
    return problems


def verify(out: Path, base_url, username):
    ships, records = read(out)
    client, headers = session(base_url, username)
    problems = compare(ships, records, operations(client, headers))
    for line in problems[:50]:
        print("  - " + line)
    print("일치합니다." if not problems else f"불일치 {len(problems)}건")
    return 1 if problems else 0


def removal_plan(current, names=None):
    """Ships to delete with their records; ``names`` None means the generated test ships (by fixed id)."""
    ships = current.get("ships", [])
    if names:
        chosen = [s for s in ships if s.get("name") in set(names)]
        missing = sorted(set(names) - {s.get("name") for s in chosen})
    else:
        ids = {ship_id(k) for k in ("ship-1", "ship-2", "ship-3")}
        chosen, missing = [s for s in ships if s["id"] in ids], []
    plan = [{"ship": s, "records": sorted((r for r in current.get("records", []) if r.get("ship") == s["id"]),
                                         key=lambda r: r["date"])} for s in chosen]
    return plan, missing


def remove(base_url, username, names=None, yes=False, log=print, client=None, headers=None):
    if client is None:
        client, headers = session(base_url, username)
    plan, missing = removal_plan(operations(client, headers), names)
    if missing:
        raise SystemExit(f"없는 선박 이름: {missing} — 아무것도 지우지 않았습니다.")
    if not plan:
        log("지울 선박이 없습니다.")
        return 0
    for item in plan:
        dates = [r["date"] for r in item["records"]]
        log(f"  {item['ship']['name']} (DWT {item['ship'].get('dwt')}): 운항 기록 {len(dates)}건"
            + (f" {dates[0]}~{dates[-1]}" if dates else ""))
    if not yes:
        log("확인만 했습니다. 지우려면 --yes를 붙여 다시 실행하세요. 삭제는 되돌릴 수 없습니다(백업으로만 복구).")
        return 0

    def change(kind, payload):
        response = client.post("/api/changes", headers=headers, json={"kind": kind, "payload": payload})
        if response.status_code != 200:
            raise SystemExit(f"{kind} 실패 {payload.get('name') or payload.get('date')}: "
                             f"HTTP {response.status_code} {response.text[:300]}")

    for item in plan:
        for record in item["records"]:
            change("operation.delete", {"id": record["id"], "version": record["version"], "date": record["date"]})
        ship = item["ship"]
        change("ship.delete", {"id": ship["id"], "version": ship["version"], "name": ship["name"]})
        log(f"삭제: {ship['name']} (기록 {len(item['records'])}건)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("generate", "load", "verify", "remove"))
    parser.add_argument("--out", type=Path, help="ships.json·operations.json·expected.json 폴더")
    parser.add_argument("--base-url")
    parser.add_argument("--username")
    parser.add_argument("--name", action="append", default=[], help="remove: 지울 선박 이름(정확히 일치, 여러 번)")
    parser.add_argument("--yes", action="store_true", help="remove: 목록 확인 없이 실제로 삭제")
    args = parser.parse_args(argv)
    if args.action != "remove" and args.out is None:
        parser.error("--out이 필요합니다.")
    if args.action == "generate":
        ships, records = generate(args.out)
        print(f"{args.out}: 선박 {len(ships)}척, 운항 기록 {len(records)}건, 기준값 expected.json")
        return 0
    if not args.base_url or not args.username:
        parser.error("load·verify·remove에는 --base-url과 --username이 필요합니다.")
    if args.action == "remove":
        return remove(args.base_url, args.username, args.name or None, args.yes)
    if args.action == "load":
        load(args.out, args.base_url, args.username)
        return 0
    return verify(args.out, args.base_url, args.username)


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    raise SystemExit(main())
