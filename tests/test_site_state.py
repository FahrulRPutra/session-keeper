import pytest

from session_keeper.extract import STATUS_ERROR, STATUS_LOGIN_NEEDED, STATUS_OK, STATUS_PENDING
from session_keeper.keeper import SiteState


def state(status):
    return SiteState(site="grafana", status=status, value="a=1", header="Cookie: a=1",
                     refreshed_at="2026-12-10T00:00:00+00:00", final_url="https://grafana.example.com/")


def test_public_with_value_returns_credential_when_ok():
    data = state(STATUS_OK).public(include_value=True)

    assert data["value"] == "a=1"
    assert data["header"] == "Cookie: a=1"
    assert data["status"] == STATUS_OK


@pytest.mark.parametrize("status", [STATUS_LOGIN_NEEDED, STATUS_ERROR, STATUS_PENDING])
def test_public_with_value_hides_credential_unless_ok(status):
    data = state(status).public(include_value=True)

    assert data["value"] == ""
    assert data["header"] is None
    assert data["status"] == status
    assert data["final_url"] == "https://grafana.example.com/"


def test_public_without_value_omits_credential_fields():
    data = state(STATUS_OK).public(include_value=False)

    assert "value" not in data
    assert "header" not in data
    assert data["refreshed_at"] == "2026-12-10T00:00:00+00:00"
