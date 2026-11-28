"""results/ 의 실행 결과를 모아 비교표를 만든다.

    python analyze.py                       # 각 방식(ours, live 설정별)의 가장 최근 실행으로
    python analyze.py results/A results/B   # 고른 실행만

우리 방식: 1회 비용 = 판정 비용 × (1 + 재촬영률). 실사 시간과 상관없다.
Live: 1분당 비용 = 실행 총액 / 흉내 낸 실사 시간. 실사 시간 T 분이면 1분당 비용 × T.
  (대화가 길수록 앞 맥락을 다시 읽어 1분당 비용이 커지므로, T 가 실행 길이보다 길면 실제는 이보다 더 나온다)
"""

import csv
import json
import sys
from pathlib import Path

from common import RESULTS

MINUTES = [2, 4, 8]
RETAKE = [0.0, 0.2, 0.5]
PER_DAY = [100, 1_000, 10_000]


def load(run: Path) -> dict:
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    rows = list(csv.DictReader(open(run / "calls.csv", encoding="utf-8-sig")))
    by = {}
    for r in rows:
        by[r["component"]] = by.get(r["component"], 0) + float(r["cost_usd"] or 0)
    meta["by_component"] = by
    meta["total"] = sum(by.values())
    meta["calls"] = len(rows)
    meta["run"] = run.name
    return meta


def label(m: dict) -> str:
    if m["arm"] == "ours":
        return "우리 방식" + ("" if m.get("step_check") else " (단계 판정 없음)")
    return (f"Live {m['model']} {m['fps']:g}fps {m['size']}px {m['output']} audio={m['audio']}"
            + (f" keep={m['keep_frames']}" if m.get("keep_frames") else ""))


def pick(args: list[str]) -> list[Path]:
    if args:
        return [Path(a) for a in args]
    latest = {}
    for run in sorted(RESULTS.glob("*")):
        if (run / "meta.json").exists():
            latest[label(json.loads((run / "meta.json").read_text(encoding="utf-8")))] = run
    return list(latest.values())


def main():
    runs = [load(r) for r in pick(sys.argv[1:])]
    if not runs:
        raise SystemExit("results/ 에 실행 결과가 없어요. ours.py, live.py 를 먼저 돌려 주세요")
    out = []
    p = out.append

    p("# 실사 1회 AI 비용 비교\n")
    p("## 실행별 결과\n")
    p("| 방식 | 호출 | 총액 | 구성 | 흉내 낸 시간 | 1분당 |")
    p("|---|---|---|---|---|---|")
    ours = [m for m in runs if m["arm"] == "ours"]
    lives = [m for m in runs if m["arm"] == "live"]
    for m in runs:
        comp = ", ".join(f"{k} ${v:.4f}" for k, v in m["by_component"].items() if v)
        sec = m.get("sim_seconds")
        per_min = f"${m['total'] / sec * 60:.4f}" if sec else "-"
        p(f"| {label(m)} | {m['calls']} | ${m['total']:.4f} | {comp} | {f'{sec:.0f}초' if sec else '-'} | {per_min} |")

    for m in lives:
        steps = m.get("steps", [])
        p(f"\n{label(m)} 단계별: " + ", ".join(f"{s['step_id']} {s['result']} {s['sec']:.0f}s" for s in steps))

    p("\n## 실사 1회 비용 (가정별)\n")
    head = ["방식"] + [f"재촬영 {int(r * 100)}%" for r in RETAKE] if ours else ["방식"]
    if ours:
        p("| " + " | ".join(head) + " |")
        p("|" + "---|" * len(head))
        for m in ours:
            judged = m["total"]  # 재촬영하면 그 단계 판정을 다시 부른다고 본다
            p(f"| {label(m)} | " + " | ".join(f"${judged * (1 + r):.4f}" for r in RETAKE) + " |")
    if lives:
        p("\n| Live | " + " | ".join(f"{t}분" for t in MINUTES) + " |")
        p("|---|" + "---|" * len(MINUTES))
        for m in lives:
            pm = m["total"] / m["sim_seconds"] * 60 if m.get("sim_seconds") else 0
            p(f"| {label(m)} | " + " | ".join(f"${pm * t:.4f}" for t in MINUTES) + " |")

    p("\n## 한 달 비용 (30일)\n")
    p("| 방식 | " + " | ".join(f"하루 {n:,}건" for n in PER_DAY) + " |")
    p("|---|" + "---|" * len(PER_DAY))
    for m in ours:
        p(f"| {label(m)} (재촬영 20%) | " + " | ".join(f"${m['total'] * 1.2 * n * 30:,.0f}" for n in PER_DAY) + " |")
    for m in lives:
        if m.get("sim_seconds"):
            pm = m["total"] / m["sim_seconds"] * 60
            p(f"| {label(m)} (4분) | " + " | ".join(f"${pm * 4 * n * 30:,.0f}" for n in PER_DAY) + " |")

    if ours and lives:
        p("\n## 비용이 같아지는 실사 시간\n")
        base = ours[0]["total"] * 1.2
        for m in lives:
            if m.get("sim_seconds") and m["total"]:
                pm = m["total"] / m["sim_seconds"] * 60
                p(f"- {label(m)}: {base / pm * 60:.0f}초 (우리 방식 재촬영 20% 기준 ${base:.4f}). "
                  f"4분이면 우리 방식의 {pm * 4 / base:.0f}배")

    p("\n## 이 실험이 다루지 않은 것\n")
    p("- 정확도. 비용만 비교했다")
    p("- 실제 사람의 움직임. Live 는 모델이 뭐라고 하든 미리 찍은 사진이 순서대로 들어갔다")
    p("- 서버, 클러스터, 저장소 비용. 두 방식에 똑같이 들어서 뺐다")
    p("- 우리 방식의 OCR, 단계 판정은 서버에 아직 없어 같은 모델의 최소 호출로 대신했다")

    report = "\n".join(out)
    (RESULTS / "report.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"\n저장: {RESULTS / 'report.md'}")


if __name__ == "__main__":
    main()
