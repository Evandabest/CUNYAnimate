"""Reliability calculator: run records in, markdown and JSON summary out.

Statistics come from the CA-504 benchmark (`services/generation/ca504/metrics.py`, nearest
rank), loaded by file path so nothing in that folder changes. Percentiles are reported only
when the sample size meets `min_samples` in thresholds.json. Below that the raw values are
reported. Controlled synthetic and live rows are never mixed: each mode gets its own section.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import operator
from collections import Counter
from pathlib import Path

from . import records

HERE = Path(__file__).resolve().parent
DEFAULT_THRESHOLDS = HERE / "thresholds.json"
_METRICS = HERE.parents[1] / "generation" / "ca504" / "metrics.py"
_OPS = {">=": operator.ge, "<=": operator.le}


def _load_distribution():
    spec = importlib.util.spec_from_file_location("ca504_metrics", _METRICS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.distribution


distribution = _load_distribution()


def latency_block(values: list[float], min_samples: dict) -> dict:
    values = sorted(round(v, 3) for v in values)
    block = {"n": len(values), "raw_seconds": values, "p50": None, "p95": None}
    if not values:
        return block
    dist = distribution(values)
    if len(values) >= min_samples["p50"]:
        block["p50"] = dist["p50"]
    if len(values) >= min_samples["p95"]:
        block["p95"] = dist["p95"]
    return block


def summarize_mode(rows: list[dict], cfg: dict) -> dict:
    ms = cfg["min_samples"]
    by_type = {t: [r for r in rows if r["trial_type"] == t] for t in records.TRIAL_TYPES}
    counts = {t: {"n": len(rs), "completed": sum(r["result"] == "completed" for r in rs)} for t, rs in by_type.items()}

    measured = by_type["cold_start"] + by_type["subsequent"]
    done = [r for r in measured if r["result"] == "completed"]
    completion = {"successful": len(done), "submitted": len(measured),
                  "rate": len(done) / len(measured) if measured else None}

    latency = {"overall": latency_block([records.elapsed_seconds(r) for r in done], ms)}
    for t in ("cold_start", "subsequent"):
        latency[t] = latency_block([records.elapsed_seconds(r) for r in done if r["trial_type"] == t], ms)

    failures = Counter(f"{r['failure_stage']}/{r['failure_code'] or 'unspecified'}"
                       for r in measured if r["result"] != "completed")
    retries = {"rows_with_retries": sum(r["retry_count"] > 0 for r in measured),
               "total_retries": sum(r["retry_count"] for r in measured),
               "rows_needing_assistance": sum(r["assistance_needed"] for r in measured)}

    inter = by_type["interrupted"]
    recovered = [r for r in inter if r["recovery"]["recovered"]]
    recovery = {"n": len(inter), "recovered": len(recovered),
                "rate": len(recovered) / len(inter) if inter else None,
                "by_interrupt_stage": {s: {"n": sum(r["recovery"]["interrupt_stage"] == s for r in inter),
                                           "recovered": sum(r["recovery"]["interrupt_stage"] == s for r in recovered)}
                                       for s in records.INTERRUPT_STAGES},
                "first_visible_states": dict(Counter(r["recovery"]["first_visible_state"] for r in inter)),
                "retry_possible": sum(r["recovery"]["retry_possible"] for r in inter)}

    loaded = {"completed": len(done), "captions_loaded": sum(r["captions_loaded"] for r in done),
              "sources_loaded": sum(r["sources_loaded"] for r in done),
              "both": sum(r["captions_loaded"] and r["sources_loaded"] for r in done)}
    result = {"sample_counts": {"total": len(rows), "by_trial_type": counts}, "completion": completion,
              "latency": latency, "failures_by_stage": dict(failures), "retries": retries,
              "recovery": recovery, "captions_sources": loaded}
    result["thresholds"] = compare(result, cfg)
    return result


def _metric(result: dict, name: str):
    if name == "completion_rate":
        return result["completion"]["rate"], result["completion"]["submitted"]
    if name == "latency_p95_seconds":
        lat = result["latency"]["overall"]
        return lat["p95"], lat["n"]
    if name == "recovery_rate":
        return result["recovery"]["rate"], result["recovery"]["n"]
    if name == "captions_sources_rate":
        c = result["captions_sources"]
        return (c["both"] / c["completed"] if c["completed"] else None), c["completed"]
    raise KeyError(name)


def compare(result: dict, cfg: dict) -> list[dict]:
    out = []
    for check in cfg["checks"]:
        value, n = _metric(result, check["metric"])
        entry = {"id": check["id"], "metric": check["metric"], "op": check["op"], "target": check["value"],
                 "observed": value, "n": n, "source": check["source"]}
        if value is None:
            entry["status"] = "insufficient_samples" if n else "no_data"
            if check["metric"] == "latency_p95_seconds" and n:
                entry["note"] = f"p95 needs {cfg['min_samples']['p95']} samples; raw values are in the latency table."
        elif n < check.get("min_n", 1):
            entry["status"] = "insufficient_samples"
        else:
            entry["status"] = "pass" if _OPS[check["op"]](value, check["value"]) else "fail"
        out.append(entry)
    return out


def summarize(rows: list[dict], cfg: dict) -> dict:
    return {"modes": {m: summarize_mode([r for r in rows if r["mode"] == m], cfg)
                      for m in records.MODES if any(r["mode"] == m for r in rows)},
            "candidates": sorted({(r["candidate"]["commit_sha"], r["candidate"]["installer_sha256"]) for r in rows}),
            "thresholds_source": cfg["source"], "definitions": cfg["definitions"]}


def _pct(v):
    return "n/a" if v is None else f"{v * 100:.1f}%"


def render(summary: dict, label: str | None = None) -> str:
    lines = ["# CA-603 reliability summary", ""]
    if label:
        lines += [f"**{label}**", ""]
    lines += [f"Thresholds: {summary['thresholds_source']}", ""]
    for sha, installer in summary["candidates"]:
        lines.append(f"- Candidate commit `{sha}`, installer SHA-256 `{installer}`")
    for mode, r in summary["modes"].items():
        c = r["completion"]
        lines += ["", f"## Mode: {mode}", "", "### Sample counts", "", "| Trial type | Runs | Completed |", "| --- | ---: | ---: |"]
        for t, v in r["sample_counts"]["by_trial_type"].items():
            lines.append(f"| {t} | {v['n']} | {v['completed']} |")
        lines += ["", f"Completion rate: {c['successful']} of {c['submitted']} = {_pct(c['rate'])} "
                      "(cold_start and subsequent submissions; interrupted runs are under recovery).", "",
                  "### Request-to-playable latency (seconds)", "", "| Group | n | p50 | p95 | Raw values |", "| --- | ---: | ---: | ---: | --- |"]
        for g, lat in r["latency"].items():
            raw = ", ".join(str(v) for v in lat["raw_seconds"]) if lat["n"] and (lat["p50"] is None or lat["p95"] is None) else "(percentiles shown)"
            lines.append(f"| {g} | {lat['n']} | {lat['p50'] if lat['p50'] is not None else 'n/a'} | "
                         f"{lat['p95'] if lat['p95'] is not None else 'n/a'} | {raw} |")
        lines += ["", "### Failures by stage", ""]
        lines += [f"- {k}: {v}" for k, v in r["failures_by_stage"].items()] or ["- none"]
        t = r["retries"]
        lines += ["", f"Retries: {t['total_retries']} across {t['rows_with_retries']} runs. Runs needing assistance: {t['rows_needing_assistance']}.", "",
                  "### Recovery", "",
                  f"Interrupted runs: {r['recovery']['n']}. Recovered (verified): {r['recovery']['recovered']} ({_pct(r['recovery']['rate'])}). "
                  f"Retry possible: {r['recovery']['retry_possible']}."]
        for s, v in r["recovery"]["by_interrupt_stage"].items():
            lines.append(f"- interrupted at {s}: {v['recovered']} of {v['n']} recovered")
        cs = r["captions_sources"]
        lines += ["", f"Captions loaded on {cs['captions_loaded']} of {cs['completed']} completed runs. Sources loaded on {cs['sources_loaded']} of {cs['completed']}.",
                  "", "### Threshold comparison", "", "| Check | Target | Observed | n | Status |", "| --- | --- | --- | ---: | --- |"]
        for k in r["thresholds"]:
            obs = "n/a" if k["observed"] is None else (f"{k['observed']:.3f}" if isinstance(k["observed"], float) else k["observed"])
            lines.append(f"| {k['id']} | {k['op']} {k['target']} | {obs} | {k['n']} | {k['status']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="reliability calculate")
    ap.add_argument("records", type=Path)
    ap.add_argument("--thresholds", type=Path, default=DEFAULT_THRESHOLDS)
    ap.add_argument("--markdown", type=Path)
    ap.add_argument("--json", type=Path, dest="json_out")
    ap.add_argument("--label", help="banner printed at the top of the markdown summary")
    args = ap.parse_args(argv)
    summary = summarize(records.read(args.records), json.loads(args.thresholds.read_text()))
    md = render(summary, args.label)
    if args.json_out:
        args.json_out.write_text(json.dumps({"label": args.label, **summary}, indent=2, sort_keys=True) + "\n")
    if args.markdown:
        args.markdown.write_text(md)
    else:
        print(md)
    return 0
