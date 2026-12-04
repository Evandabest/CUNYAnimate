"""Summarize logical submissions and preserve costs from every attempt."""

from collections import Counter
from decimal import Decimal
from itertools import groupby
from math import ceil


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return None
    return {
        "n": len(ordered), "min": round(ordered[0], 3),
        "p50": round(ordered[ceil(len(ordered) * 0.50) - 1], 3),
        "p95": round(ordered[ceil(len(ordered) * 0.95) - 1], 3),
        "max": round(ordered[-1], 3),
    }


def summarize(attempts, cost_evidence=None):
    submissions = completed = 0
    latency = []
    for _, rows in groupby(sorted(attempts, key=lambda row: row["submission"]), key=lambda row: row["submission"]):
        group = list(rows)
        submissions += 1
        success = next((row for row in group if row["status"] == "completed"), None)
        if success:
            completed += 1
            latency.append(success["submission_seconds"])

    missing_cost = []
    openai_spend = speech_spend = failed_spend = retry_spend = Decimal(0)
    estimated = False
    free_speech_used = False
    cost_evidence = cost_evidence if cost_evidence is not None else {}
    unknown_ids = set(cost_evidence) - {row["id"] for row in attempts}
    if unknown_ids:
        raise ValueError("Cost evidence contains IDs outside this run.")
    for row in attempts:
        speech = row["speech"]
        speech_billable = speech.get("billable", True)
        free_speech_used |= bool(speech["requests"] and not speech_billable)
        if row["id"] not in cost_evidence:
            if row["openai"]["requests"] or (speech["requests"] and speech_billable):
                missing_cost.append(row["id"])
            continue
        entry = cost_evidence[row["id"]]
        if entry["kind"] not in ("billed", "estimate") or not entry["basis"].strip():
            raise ValueError("Each cost needs a billed/estimate label and an evidence description.")
        openai_cost = Decimal(str(entry["openai_usd"]))
        speech_cost = Decimal(str(entry["speech_usd"] if speech_billable else entry.get("speech_usd", 0)))
        for amount in (openai_cost, speech_cost):
            if not amount.is_finite() or amount < 0:
                raise ValueError("Provider costs must be finite, nonnegative USD amounts.")
        openai_spend += openai_cost
        speech_spend += speech_cost
        attempt_spend = openai_cost + speech_cost
        if row["status"] == "failed":
            failed_spend += attempt_spend
        if row["attempt"] > 1:
            retry_spend += attempt_spend
        estimated |= entry["kind"] == "estimate"

    spend = openai_spend + speech_spend
    return {
        "submissions": submissions,
        "completed": completed,
        "completion_rate": completed / submissions if submissions else None,
        "attempts": len(attempts),
        "failed_attempts": sum(row["status"] == "failed" for row in attempts),
        "retry_attempts": sum(row["attempt"] > 1 for row in attempts),
        "failure_codes": dict(Counter(row["failure"] for row in attempts if row["status"] == "failed")),
        "submission_to_playable_seconds": distribution(latency),
        "toolkit_render_seconds": distribution(
            row["toolkit_render_seconds"] for row in attempts if row["toolkit_render_seconds"] is not None
        ),
        "cost_basis": "incomplete" if missing_cost else "estimate" if estimated else (
            "billed" if cost_evidence else "free_speech" if free_speech_used else "no_provider_calls"
        ),
        "spend_usd": None if missing_cost else str(spend),
        "openai_spend_usd": None if missing_cost else str(openai_spend),
        "speech_spend_usd": None if missing_cost else str(speech_spend),
        "failed_attempt_spend_usd": None if missing_cost else str(failed_spend),
        "retry_attempt_spend_usd": None if missing_cost else str(retry_spend),
        "cost_per_completed_video_usd": str(spend / completed) if completed and not missing_cost else None,
        "attempts_missing_cost": missing_cost,
    }
