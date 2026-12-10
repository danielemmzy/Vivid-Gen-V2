import pytest

from app.services.production.settlement_service import can_retry_full_refund


@pytest.mark.parametrize("status,accepted_by,expected", [
    ("escalated", None, True),
    ("in_review", "admin-1", True),
    ("in_review", None, False),
    ("open", None, False),
    ("settled", "admin-1", False),
])
def test_refund_retry_requires_escalated_or_accepted_review(status, accepted_by, expected):
    assert can_retry_full_refund(
        status=status, user_decision="full_refund", accepted_by=accepted_by,
    ) is expected
