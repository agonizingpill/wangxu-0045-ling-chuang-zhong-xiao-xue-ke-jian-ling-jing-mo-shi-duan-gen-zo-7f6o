"""Resolve conflicting school directives into exactly one verdict per bell.

This module holds no database dependency so the precedence and correction rules can
be tested in isolation. Two operative directives may cover the same minute. When the
campus has not declared which one wins, a ``ring`` directive is chosen over a
``silence`` directive: a missed dismissal bell strands people on site, whereas a
false dispatch only sends a patrol for nothing.
"""
from domain.contracts import Heard, Instruction
from domain.markov_transitions import estimate, fit

RING = Instruction.RING.value

RING_CONFIRMED = "ring_confirmed"
MISSING_BELL = "missing_bell"
ANNOUNCED_SILENCE = "announced_silence"
UNAUTHORISED_RING = "unauthorised_ring"
UNOBSERVED = "unobserved"
REVIEWED = "reviewed"

# A retraction removes the directive; a supersede swaps its instruction/window; a
# clarification only adds context and never changes the operative instruction.
RETRACT = "retract"
SUPERSEDE = "supersede"


def _covers(directive, minute):
    return directive["starts_minute"] <= minute < directive["ends_minute"]


def active_directives(directives, corrections):
    """Fold the append-only correction log into the operative directive set.

    Corrections are applied in arrival order. They never create a directive: an
    unknown or already-retracted reference is ignored, which keeps a retried
    correction idempotent. Retried corrections sharing an idempotency key are
    deduplicated so a retry cannot generate a second obligation.
    """
    effective = {
        directive["reference"]: dict(directive)
        for directive in sorted(directives, key=lambda item: item["received_seq"])
    }
    seen_keys = set()
    for correction in sorted(corrections, key=lambda item: item["received_seq"]):
        key = correction["idempotency_key"]
        if key in seen_keys:
            continue
        seen_keys.add(key)
        target = effective.get(correction["directive_ref"])
        if target is None:
            continue
        kind = correction["kind"]
        if kind == RETRACT:
            effective.pop(correction["directive_ref"], None)
        elif kind == SUPERSEDE:
            effective[correction["directive_ref"]] = {
                **target,
                "instruction": correction["replacement_instruction"],
                "starts_minute": correction["replacement_starts_minute"],
                "ends_minute": correction["replacement_ends_minute"],
                "superseded_by": key,
            }
        # A clarification leaves the operative instruction and window untouched.
    return sorted(effective.values(), key=lambda item: (item["starts_minute"], item["received_seq"]))


def operative_directive(active, minute):
    """Return the single directive governing a minute, applying ring precedence."""
    covering = [directive for directive in active if _covers(directive, minute)]
    if not covering:
        return None
    rings = [directive for directive in covering if directive["instruction"] == RING]
    pool = rings or covering  # Unresolved tie -> ring; otherwise every cover agrees.
    return sorted(pool, key=lambda item: item["received_seq"])[0]


def decide_day(day, record, directives, corrections, silence, history):
    """Classify every slot; each bell receives one verdict naming the applied directive."""
    model = fit(history)
    active = active_directives(directives, corrections)
    results = []
    previous = "start"
    for slot in record:
        minute = slot["scheduled_minute"]
        actual = slot["heard"]
        expected, samples, fallback = estimate(model, slot["purpose"], previous)
        chosen = operative_directive(active, minute)
        legacy_refs = [
            row["reference"] for row in silence
            if row["starts_minute"] <= minute < row["ends_minute"]
        ]
        directive_refs = [directive["reference"] for directive in active if _covers(directive, minute)]
        if chosen is not None:
            silence_references = directive_refs + [ref for ref in legacy_refs if ref not in directive_refs]
        elif legacy_refs:
            silence_references = legacy_refs
        else:
            silence_references = []
        applied_ref = None
        instruction = None
        if chosen is not None:
            applied_ref = chosen["reference"]
            instruction = chosen["instruction"]
            if instruction == RING:
                if actual is None:
                    verdict, finding = UNOBSERVED, "unobserved"
                elif actual == Heard.QUIET.value:
                    verdict, finding = MISSING_BELL, "suspected_missing"
                else:
                    verdict, finding = RING_CONFIRMED, "reviewed"
            elif actual in (Heard.RING.value, Heard.LATE.value):
                verdict, finding = UNAUTHORISED_RING, "reviewed"
            else:  # Quiet or unobserved inside an instructed hush: the pause held.
                verdict, finding = ANNOUNCED_SILENCE, "announced_silence"
        elif legacy_refs:
            # Legacy declared silence still protects a slot that no operative directive names.
            verdict, finding = ANNOUNCED_SILENCE, "announced_silence"
        elif actual is None:
            verdict, finding = UNOBSERVED, "unobserved"
        elif actual == Heard.QUIET.value and samples >= 5 and expected["ring"] >= .68:
            verdict, finding = MISSING_BELL, "suspected_missing"
        else:
            verdict, finding = REVIEWED, "reviewed"
        results.append({
            **slot,
            "previous_state": previous,
            "probabilities": expected,
            "historical_samples": samples,
            "transition_scope": fallback,
            "finding": finding,
            "verdict": verdict,
            "directive": instruction,
            "applied_directive_ref": applied_ref,
            "directive_references": directive_refs,
            "silence_references": silence_references,
        })
        previous = actual or "unobserved"
    return {
        "method": "smoothed_categorical_markov",
        "day": day["code"],
        "timetable": day["timetable"],
        "matching_history_days": len(history),
        "history_sha256": model[2],
        "directive_policy": "ring_precedence_on_tie",
        "slots": results,
    }
