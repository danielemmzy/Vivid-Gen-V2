"""Customer-safe projections for project data."""

_PUBLIC_FAILURE_MESSAGE = (
    "This project could not be completed. Your saved work is safe. "
    "Try again or contact support if the problem continues."
)


def public_project_error_message(error_message: str | None) -> str | None:
    """Never expose worker/provider diagnostics through the project read model."""
    if not error_message:
        return None
    return _PUBLIC_FAILURE_MESSAGE


def public_workflow_error_message(error_message: str | None) -> str | None:
    """Project, production, task and render errors may contain private diagnostics."""
    if not error_message:
        return None
    return _PUBLIC_FAILURE_MESSAGE
