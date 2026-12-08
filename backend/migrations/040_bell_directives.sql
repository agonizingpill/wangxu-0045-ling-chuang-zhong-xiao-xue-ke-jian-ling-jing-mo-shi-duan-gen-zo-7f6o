-- Operative school directives (evacuation "ring" vs exam "silence") and the silent
-- correction log. Directives are immutable once registered; corrections are an
-- append-only event stream whose application is evaluated by each new monitor run.
CREATE SEQUENCE bell_directives_received_seq;
CREATE SEQUENCE directive_corrections_received_seq;

CREATE TABLE bell_directives (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference text NOT NULL UNIQUE,
    day_code text NOT NULL REFERENCES bell_days(code),
    instruction text NOT NULL CHECK(instruction IN ('ring','silence')),
    starts_minute integer NOT NULL CHECK(starts_minute BETWEEN 0 AND 1439),
    ends_minute integer NOT NULL CHECK(ends_minute BETWEEN 1 AND 1440 AND ends_minute > starts_minute),
    reason text NOT NULL CHECK(reason IN ('evacuation','exam','accessible_activity','assembly')),
    received_seq bigint NOT NULL UNIQUE DEFAULT nextval('bell_directives_received_seq'),
    registered_by text NOT NULL REFERENCES users(username),
    registered_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX bell_directives_day ON bell_directives(day_code, received_seq);

CREATE TABLE directive_corrections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    idempotency_key text NOT NULL UNIQUE,
    day_code text NOT NULL REFERENCES bell_days(code),
    directive_ref text NOT NULL REFERENCES bell_directives(reference),
    kind text NOT NULL CHECK(kind IN ('retract','supersede','clarify')),
    replacement_instruction text CHECK(replacement_instruction IN ('ring','silence')),
    replacement_starts_minute integer CHECK(replacement_starts_minute BETWEEN 0 AND 1439),
    replacement_ends_minute integer
        CHECK(replacement_ends_minute IS NULL OR (replacement_ends_minute BETWEEN 1 AND 1440)),
    received_seq bigint NOT NULL UNIQUE DEFAULT nextval('directive_corrections_received_seq'),
    registered_by text NOT NULL REFERENCES users(username),
    registered_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT supersede_complete CHECK (
        kind <> 'supersede'
        OR (replacement_instruction IS NOT NULL
            AND replacement_starts_minute IS NOT NULL
            AND replacement_ends_minute IS NOT NULL
            AND replacement_ends_minute > replacement_starts_minute)
    )
);
CREATE INDEX directive_corrections_day ON directive_corrections(day_code, received_seq);
