"""Silently register school directives and the corrections that later monitor runs apply."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import directive_register
from domain.contracts import CorrectionInput, DirectiveInput

router = APIRouter(tags=["公告静默登记与静默更正"])


@router.post("/bell-days/{code}/directives", status_code=201)
def directive(code: str, body: DirectiveInput, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return directive_register.register(conn, code, body, actor["username"])


@router.get("/bell-days/{code}/directives")
def directives(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return {"directives": directive_register.list_directives(conn, code),
                "corrections": directive_register.list_corrections(conn, code)}


@router.post("/bell-days/{code}/directive-corrections", status_code=201)
def correction(code: str, body: CorrectionInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return directive_register.register_correction(conn, code, body, actor["username"])
