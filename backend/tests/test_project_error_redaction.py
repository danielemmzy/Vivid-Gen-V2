from app.mappers.project import public_project_error_message


def test_project_error_projection_hides_worker_and_provider_diagnostics():
    sentinel = "API_KEY=private-sentinel provider trace stack frame"

    public_message = public_project_error_message(sentinel)

    assert public_message is not None
    assert "private-sentinel" not in public_message
    assert "API_KEY" not in public_message
    assert public_message == (
        "This project could not be completed. Your saved work is safe. "
        "Try again or contact support if the problem continues."
    )


def test_project_without_error_has_no_public_error_message():
    assert public_project_error_message(None) is None
    assert public_project_error_message("") is None
