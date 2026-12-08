"""Contracts for timetables, listening reports, protected silence and repair requests."""
from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Code = Annotated[str, Field(min_length=2, max_length=70, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]+$")]


class Heard(StrEnum):
    RING = "ring"
    QUIET = "quiet"
    LATE = "late"


class SilenceReason(StrEnum):
    EXAM = "exam"
    ACCESSIBLE = "accessible_activity"
    ASSEMBLY = "assembly"


class Instruction(StrEnum):
    RING = "ring"
    SILENCE = "silence"


class DirectiveReason(StrEnum):
    EVACUATION = "evacuation"
    EXAM = "exam"
    ACCESSIBLE = "accessible_activity"
    ASSEMBLY = "assembly"


class CorrectionKind(StrEnum):
    RETRACT = "retract"
    SUPERSEDE = "supersede"
    CLARIFY = "clarify"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DayInput(Input):
    code: Code
    timetable: Code
    held_on: date


class ObservationInput(Input):
    slot: Code
    heard: Heard
    witness_ref: Code


class SilenceInput(Input):
    reference: Code
    starts_minute: int = Field(ge=0, le=1439)
    ends_minute: int = Field(ge=1, le=1440)
    reason: SilenceReason

    @model_validator(mode="after")
    def order(self):
        if self.ends_minute <= self.starts_minute:
            raise ValueError("Silence block end must follow start")
        return self


class DirectiveInput(Input):
    reference: Code
    instruction: Instruction
    starts_minute: int = Field(ge=0, le=1439)
    ends_minute: int = Field(ge=1, le=1440)
    reason: DirectiveReason

    @model_validator(mode="after")
    def order(self):
        if self.ends_minute <= self.starts_minute:
            raise ValueError("Directive block end must follow start")
        return self


class CorrectionInput(Input):
    idempotency_key: Code
    directive_ref: Code
    kind: CorrectionKind
    replacement_instruction: Instruction | None = None
    replacement_starts_minute: int | None = Field(default=None, ge=0, le=1439)
    replacement_ends_minute: int | None = Field(default=None, ge=1, le=1440)

    @model_validator(mode="after")
    def coherent(self):
        if self.kind == CorrectionKind.SUPERSEDE:
            if self.replacement_instruction is None or (
                self.replacement_starts_minute is None or self.replacement_ends_minute is None
            ):
                raise ValueError("A superseding correction needs the replacement instruction and window")
            if self.replacement_ends_minute <= self.replacement_starts_minute:
                raise ValueError("Replacement block end must follow start")
        elif (
            self.replacement_instruction is not None
            or self.replacement_starts_minute is not None
            or self.replacement_ends_minute is not None
        ):
            raise ValueError("Only a superseding correction carries a replacement instruction")
        return self


class RequestInput(Input):
    reference: Code
    slot: Code
    scan_job: int = Field(gt=0)
    checked_cabinet: Code


class ApprovalInput(Input):
    change_ref: Code
