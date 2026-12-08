"""Rule-level tests for school-directive precedence and the silent correction log.

These exercise the database-free decision core so the business rules from the
evacuation/exam scenario are pinned without needing PostgreSQL or Redis.
"""
import unittest

from pydantic import ValidationError

from domain.contracts import CorrectionInput, Instruction
from domain.directives import (
    ANNOUNCED_SILENCE,
    MISSING_BELL,
    RING_CONFIRMED,
    UNAUTHORISED_RING,
    active_directives,
    decide_day,
    operative_directive,
)

DAY = {"code": "QW-STD-D1", "timetable": "QW-STD"}


def history(days=10):
    slot = [
        {"slot": "FIRST", "scheduled_minute": 480, "purpose": "class_start", "heard": "ring"},
        {"slot": "BREAK", "scheduled_minute": 520, "purpose": "break_start", "heard": "ring"},
        {"slot": "RETURN", "scheduled_minute": 540, "purpose": "class_start", "heard": "ring"},
        {"slot": "FINISH", "scheduled_minute": 680, "purpose": "dismissal", "heard": "ring"},
    ]
    return [[dict(item) for item in slot] for _ in range(days)]


def record(finish_heard="quiet", extra=None):
    slots = [
        {"slot": "FIRST", "scheduled_minute": 480, "purpose": "class_start", "heard": "ring",
         "reading_id": 1, "witness_ref": "w1"},
        {"slot": "BREAK", "scheduled_minute": 520, "purpose": "break_start", "heard": "ring",
         "reading_id": 2, "witness_ref": "w2"},
        {"slot": "RETURN", "scheduled_minute": 540, "purpose": "class_start", "heard": "ring",
         "reading_id": 3, "witness_ref": "w3"},
        {"slot": "FINISH", "scheduled_minute": 680, "purpose": "dismissal", "heard": finish_heard,
         "reading_id": 4, "witness_ref": "w4"},
    ]
    if extra:
        slots.insert(3, extra)
    return slots


def directive(ref, instruction, start, end, seq, reason="evacuation"):
    return {"reference": ref, "instruction": instruction, "starts_minute": start,
            "ends_minute": end, "reason": reason, "received_seq": seq}


def correction(key, target, kind, seq, **replacement):
    return {"idempotency_key": key, "directive_ref": target, "kind": kind,
            "received_seq": seq, **replacement}


def finish_slot(result):
    return next(slot for slot in result["slots"] if slot["slot"] == "FINISH")


class DirectivePrecedenceTests(unittest.TestCase):
    def test_ring_wins_unresolved_conflict_and_names_the_evacuation_notice(self):
        # Evacuation (ring) arrives first, exam (silence) second; priority never set.
        directives = [
            directive("EVAC-1", "ring", 670, 700, seq=1),
            directive("EXAM-1", "silence", 675, 690, seq=2, reason="exam"),
        ]
        result = decide_day(DAY, record(), directives, [], [], history())
        slot = finish_slot(result)
        self.assertEqual(slot["verdict"], MISSING_BELL)
        self.assertEqual(slot["finding"], "suspected_missing")
        # One bell -> one outcome, and it must say which directive was applied.
        self.assertEqual(slot["applied_directive_ref"], "EVAC-1")
        self.assertEqual(slot["directive"], "ring")
        self.assertIn("EXAM-1", slot["directive_references"])
        self.assertEqual(result["directive_policy"], "ring_precedence_on_tie")

    def test_ring_precedence_is_policy_not_arrival_order(self):
        # Even when the silence notice arrives first, an undecided tie still rings.
        directives = [
            directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam"),
            directive("EVAC-1", "ring", 670, 700, seq=2),
        ]
        result = decide_day(DAY, record(), directives, [], [], history())
        self.assertEqual(finish_slot(result)["applied_directive_ref"], "EVAC-1")

    def test_silence_directive_protects_a_quiet_bell(self):
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        result = decide_day(DAY, record(), directives, [], [], history())
        slot = finish_slot(result)
        self.assertEqual(slot["verdict"], ANNOUNCED_SILENCE)
        self.assertEqual(slot["finding"], "announced_silence")
        self.assertEqual(slot["applied_directive_ref"], "EXAM-1")

    def test_ringing_inside_an_instructed_pause_is_unauthorised(self):
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        result = decide_day(DAY, record(finish_heard="ring"), directives, [], [], history())
        self.assertEqual(finish_slot(result)["verdict"], UNAUTHORISED_RING)

    def test_ring_directive_confirms_a_bell_that_actually_rang(self):
        directives = [directive("EVAC-1", "ring", 670, 700, seq=1)]
        result = decide_day(DAY, record(finish_heard="ring"), directives, [], [], history())
        self.assertEqual(finish_slot(result)["verdict"], RING_CONFIRMED)

    def test_directive_only_protects_the_bells_it_names(self):
        # The directive covers dismissal (680) but not the 500-minute break bell.
        extra = {"slot": "EXTRA", "scheduled_minute": 500, "purpose": "break_start",
                 "heard": "quiet", "reading_id": 9, "witness_ref": "w9"}
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        result = decide_day(DAY, record(extra=extra), directives, [], [], history())
        outside = next(slot for slot in result["slots"] if slot["slot"] == "EXTRA")
        self.assertIsNone(outside["applied_directive_ref"])
        self.assertEqual(outside["directive_references"], [])
        self.assertEqual(outside["silence_references"], [])
        # Outside the named window the quiet witness is judged on the model, not protected.
        self.assertEqual(outside["finding"], "suspected_missing")

    def test_each_bell_has_exactly_one_verdict_and_applied_reference(self):
        directives = [
            directive("EVAC-1", "ring", 670, 700, seq=1),
            directive("EXAM-1", "silence", 675, 690, seq=2, reason="exam"),
        ]
        result = decide_day(DAY, record(), directives, [], [], history())
        for slot in result["slots"]:
            self.assertIsNotNone(slot["verdict"])
            self.assertIsNotNone(slot["finding"])
            self.assertIsInstance(slot["applied_directive_ref"], (str, type(None)))


class CorrectionTests(unittest.TestCase):
    def test_late_retraction_only_changes_a_not_yet_issued_monitor_run(self):
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        first = decide_day(DAY, record(), directives, [], [], history())
        # The first monitor run already issued its snapshot conclusion.
        self.assertEqual(finish_slot(first)["verdict"], ANNOUNCED_SILENCE)

        corrections = [correction("FIX-1", "EXAM-1", "retract", seq=10)]
        second = decide_day(DAY, record(), directives, corrections, [], history())
        self.assertEqual(finish_slot(second)["verdict"], MISSING_BELL)
        # The already-issued run keeps its original conclusion.
        self.assertEqual(finish_slot(first)["verdict"], ANNOUNCED_SILENCE)

    def test_retried_correction_is_idempotent(self):
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        once = [correction("FIX-1", "EXAM-1", "retract", seq=10)]
        retried = once + [correction("FIX-1", "EXAM-1", "retract", seq=11)]
        self.assertEqual(
            [d["reference"] for d in active_directives(directives, once)],
            [d["reference"] for d in active_directives(directives, retried)],
        )
        # A retracted directive stays gone even if the same correction is replayed.
        self.assertEqual(active_directives(directives, retried), [])

    def test_correction_cannot_create_a_directive(self):
        directives = [directive("EVAC-1", "ring", 670, 700, seq=1)]
        corrections = [correction("FIX-9", "GHOST", "retract", seq=10)]
        active = active_directives(directives, corrections)
        self.assertEqual([d["reference"] for d in active], ["EVAC-1"])

    def test_supersede_swaps_the_instruction_for_later_runs(self):
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        corrections = [correction("FIX-2", "EXAM-1", "supersede", seq=10,
                                  replacement_instruction="ring",
                                  replacement_starts_minute=670, replacement_ends_minute=700)]
        result = decide_day(DAY, record(), directives, corrections, [], history())
        slot = finish_slot(result)
        self.assertEqual(slot["verdict"], MISSING_BELL)
        self.assertEqual(slot["applied_directive_ref"], "EXAM-1")
        self.assertEqual(slot["directive"], "ring")

    def test_clarification_never_changes_the_operative_instruction(self):
        directives = [directive("EXAM-1", "silence", 675, 690, seq=1, reason="exam")]
        corrections = [correction("NOTE-1", "EXAM-1", "clarify", seq=10)]
        result = decide_day(DAY, record(), directives, corrections, [], history())
        slot = finish_slot(result)
        self.assertEqual(slot["verdict"], ANNOUNCED_SILENCE)
        self.assertEqual(slot["directive"], "silence")

    def test_no_operative_directive_returns_none(self):
        self.assertIsNone(operative_directive(active_directives([], []), 680))


class ContractTests(unittest.TestCase):
    def test_supersede_requires_a_replacement(self):
        with self.assertRaises(ValidationError):
            CorrectionInput(idempotency_key="FIX-1", directive_ref="EXAM-1", kind="supersede")

    def test_retract_rejects_replacement_fields(self):
        with self.assertRaises(ValidationError):
            CorrectionInput(idempotency_key="FIX-1", directive_ref="EXAM-1", kind="retract",
                            replacement_instruction=Instruction.RING)

    def test_well_formed_supersede_accepts(self):
        item = CorrectionInput(
            idempotency_key="FIX-2", directive_ref="EXAM-1", kind="supersede",
            replacement_instruction=Instruction.RING,
            replacement_starts_minute=670, replacement_ends_minute=700,
        )
        self.assertEqual(item.kind, "supersede")


if __name__ == "__main__":
    unittest.main()
