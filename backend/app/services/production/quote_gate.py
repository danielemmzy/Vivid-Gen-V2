"""Fail-closed admission rule until production quote approval is implemented.

The current production budget is an estimate, not evidence that the user saw
and approved a quote. Keep this guard centralized so routes and service-level
entry points cannot turn that estimate into a billable dispatch.
"""

from app.core.exceptions import ProductionQuoteApprovalRequiredError


def require_approved_production_quote() -> None:
    """Reject paid Director work until an auditable quote contract exists."""
    raise ProductionQuoteApprovalRequiredError(
        "Paid production actions are unavailable until a price quote can be shown and approved."
    )
