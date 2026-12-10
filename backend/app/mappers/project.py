"""Customer-safe projections for project data."""


def public_project_error_message(error_message: str | None) -> str | None:
    """Never expose worker/provider diagnostics through the project read model."""
    if not error_message:
        return None
    return (
        "This project could not be completed. Your saved work is safe. "
        "Try again or contact support if the problem continues."
    )
