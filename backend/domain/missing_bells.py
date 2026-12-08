"""Classify quiet witnesses through the operative school-directive resolution.

The precedence and verdict rules live in :mod:`domain.directives` so they can be
tested without a database. This wrapper keeps the historical ``scan`` entry point.
"""
from domain.directives import decide_day


def scan(day, record, silence, history, directives=(), corrections=()):
    return decide_day(day, record, directives, corrections, silence, history)
