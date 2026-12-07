from unittest.mock import MagicMock

import pytest
from cloudflare.types.dns import ARecord

from cloudflare_ddns.main import main
from cloudflare_ddns.services.external_ip import ExternalIPHandler


@pytest.fixture
def ip() -> str:
    return "1.1.1.1"


@pytest.fixture
def different_ip() -> str:
    return "1.1.1.2"


@pytest.fixture
def dns_name() -> str:
    return "example.com"


@pytest.fixture
def a_record(ip: str, dns_name: str) -> ARecord:
    return ARecord(id="foobar", content=ip, name=dns_name, type="A", ttl=1, proxied=False)


@pytest.fixture
def a_record_different(different_ip: str, dns_name) -> ARecord:
    return ARecord(id="foobar", content=different_ip, name=dns_name, type="A", ttl=1)


@pytest.fixture
def mock_requests_response(ip):
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"ip": ip}
    return response


def test_happy_path_same_ip(
    mock_requests_get,
    mock_requests_response,
    mock_cloudflare_client,
    mock_cloudflare_records_list,
    mock_cloudflare_records_update,
    a_record,
):
    mock_requests_get.return_value = mock_requests_response
    mock_cloudflare_records_list.return_value = [a_record]

    main()

    mock_cloudflare_records_update.assert_not_called()


def test_happy_path_with_proxy(
    monkeypatch,
    mock_requests_get,
    mock_requests_response,
    mock_cloudflare_client,
    mock_cloudflare_records_list,
    mock_cloudflare_records_update,
    a_record,
    dns_name,
    ip,
    zone_id,
):
    monkeypatch.setenv("ENABLE_PROXY", "TRUE")
    mock_requests_get.return_value = mock_requests_response
    mock_cloudflare_records_list.return_value = [a_record]

    main()

    mock_cloudflare_records_update.assert_called_once_with(
        dns_record_id=a_record.id,
        zone_id=zone_id,
        name=dns_name,
        ttl=1,
        type="A",
        content=ip,
        proxied=True,
    )


def test_happy_path_no_ip(
    mock_requests_get,
    mock_requests_response,
    mock_cloudflare_client,
    mock_cloudflare_records_list,
    mock_cloudflare_records_create,
    dns_name,
    ip,
    zone_id,
):
    mock_requests_get.return_value = mock_requests_response
    mock_cloudflare_records_list.return_value = []

    main()

    mock_cloudflare_records_create.assert_called_once_with(
        zone_id=zone_id,
        name=dns_name,
        ttl=1,
        type="A",
        content=ip,
        proxied=False,
    )


def test_happy_path_different_ip(
    mock_requests_get,
    mock_requests_response,
    mock_cloudflare_client,
    mock_cloudflare_records_list,
    mock_cloudflare_records_update,
    a_record_different,
    dns_name,
    ip,
    zone_id,
):
    mock_requests_get.return_value = mock_requests_response
    mock_cloudflare_records_list.return_value = [a_record_different]

    main()

    mock_cloudflare_records_update.assert_called_once_with(
        dns_record_id=a_record_different.id,
        zone_id=zone_id,
        name=dns_name,
        ttl=1,
        type="A",
        content=ip,
        proxied=False,
    )


def test_external_ip_sources_must_agree(mock_requests_get, mock_requests_response):
    other_response = MagicMock()
    other_response.json.return_value = {"ip": "1.1.1.2"}
    mock_requests_get.side_effect = [mock_requests_response, other_response]

    with pytest.raises(ValueError, match="disagree"):
        ExternalIPHandler().ip

    assert [call.args[0] for call in mock_requests_get.call_args_list] == list(
        ExternalIPHandler.sources
    )
