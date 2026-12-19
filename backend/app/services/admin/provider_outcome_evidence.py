"""Fail-closed validation for admin provider-outcome decisions."""


def has_verified_provider_outcome(
    evidence: dict | None,
    *,
    decision: str,
    provider_request_id: str | None,
    model_id: str,
    provider_model_id: str | None = None,
    current_attempt_id: str,
    current_attempt_number: int,
) -> bool:
    """Accept only a server-recorded provider observation bound to this call.

    Admin notes are intentionally insufficient. A future provider reconciler
    must write this structured record after authenticating an observation.
    """
    observation = (evidence or {}).get("verified_provider_observation")
    if not isinstance(observation, dict):
        return False
    if observation.get("verification") != "provider_adapter_authenticated":
        return False
    if observation.get("provider") != "fal":
        return False
    if observation.get("model_id") != model_id:
        return False
    if provider_model_id is not None and observation.get("provider_model_id") != provider_model_id:
        return False
    if observation.get("provider_request_id") != provider_request_id:
        return False
    if observation.get("attempt_id") != current_attempt_id:
        return False
    if observation.get("attempt_number") != current_attempt_number:
        return False
    outcome = observation.get("outcome")
    if decision == "provider_accepted":
        return outcome in {"accepted", "processing"} and bool(provider_request_id)
    if decision == "provider_failed":
        return outcome == "provider_terminal_failure" and bool(provider_request_id)
    if decision == "provider_not_accepted":
        return outcome == "definitively_not_accepted"
    return False
