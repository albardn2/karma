from app.entrypoint.routes.common.errors import BadRequestError


def require_account(uow) -> str:
    """The caller's company. Attendance queries filter on it explicitly, so an
    unscoped unit of work must never reach them: it would read every company."""
    if not uow.account_uuid:
        raise BadRequestError("Attendance needs a company context")
    return uow.account_uuid
