from functools import cached_property
from ipaddress import ip_address

import requests

from cloudflare_ddns.utils import IPAddress, JsonDict


class ExternalIPHandler:
    sources = (
        "https://api.ipify.org?format=json",
        "https://ifconfig.co/json",
    )

    def _get(self, url: str) -> JsonDict:
        response = requests.get(url, headers={"Content-Type": "application/json"}, timeout=10)
        response.raise_for_status()
        return response.json()

    @cached_property
    def ip(self) -> IPAddress:
        ips = {ip_address(self._get(url)["ip"]) for url in self.sources}
        if len(ips) != 1:
            raise ValueError("external IP sources disagree")
        return ips.pop()
