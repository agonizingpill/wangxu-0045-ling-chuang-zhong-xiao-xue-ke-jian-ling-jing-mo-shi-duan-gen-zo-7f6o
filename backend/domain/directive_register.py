"""Persist silently-registered school directives and their correction log."""
from core.errors import DomainError
from domain.school_calendar import editable


def register(conn, code, item, actor):
    editable(conn, code)
    duplicate = conn.execute(
        "SELECT 1 FROM bell_directives WHERE reference=%s", (item.reference,),
    ).fetchone()
    if duplicate:
        raise DomainError(409, "Directive reference already registered")
    return conn.execute(
        """
        INSERT INTO bell_directives(
            reference, day_code, instruction, starts_minute, ends_minute, reason, registered_by
        ) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (item.reference, code, item.instruction.value, item.starts_minute, item.ends_minute,
         item.reason.value, actor),
    ).fetchone()


def register_correction(conn, code, item, actor):
    editable(conn, code)
    # A retried correction shares its idempotency key: replay returns the stored record
    # instead of generating a second obligation.
    existing = conn.execute(
        "SELECT * FROM directive_corrections WHERE idempotency_key=%s", (item.idempotency_key,),
    ).fetchone()
    if existing:
        return existing
    target = conn.execute(
        "SELECT reference FROM bell_directives WHERE reference=%s AND day_code=%s",
        (item.directive_ref, code),
    ).fetchone()
    if not target:
        raise DomainError(404, "Correction target directive is not registered for this day")
    return conn.execute(
        """
        INSERT INTO directive_corrections(
            idempotency_key, day_code, directive_ref, kind,
            replacement_instruction, replacement_starts_minute, replacement_ends_minute, registered_by
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (item.idempotency_key, code, item.directive_ref, item.kind.value,
         item.replacement_instruction.value if item.replacement_instruction else None,
         item.replacement_starts_minute, item.replacement_ends_minute, actor),
    ).fetchone()


def list_directives(conn, code):
    return conn.execute(
        "SELECT * FROM bell_directives WHERE day_code=%s ORDER BY received_seq,reference", (code,),
    ).fetchall()


def list_corrections(conn, code):
    return conn.execute(
        "SELECT * FROM directive_corrections WHERE day_code=%s ORDER BY received_seq,idempotency_key",
        (code,),
    ).fetchall()
