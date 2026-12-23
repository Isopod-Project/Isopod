"""The address of this network on the internet, as other sites see it (#333).

Looking it up can take seconds, or fail when offline. So `known` never waits: the dashboard asks for it
every few seconds. Only one lookup runs at a time, and a failed one counts as an answer for a while.
"""
import asyncio
import ipaddress
from time import monotonic
from typing import NamedTuple, Optional

import httpx

# The first has no IPv6 address, so it always answers with the IPv4 one
IPV4_URL = "https://api.ipify.org?format=json"
ANY_URL = "https://api64.ipify.org?format=json"
TIMEOUT = 5.0
KEEP = 3600
RETRY = 300


class Address(NamedTuple):
    # Docker publishes Bedrock ports over IPv4
    ipv4: Optional[str]
    # The IPv4 address, or the IPv6 one of a network that has no other
    best: Optional[str]


async def _ask(client: httpx.AsyncClient, url: str) -> Optional[str]:
    try:
        response = await client.get(url)
        response.raise_for_status()
        address = ipaddress.ip_address(response.json()["ip"])
        if address.is_loopback or address.is_unspecified or address.is_link_local:
            raise ValueError("not a public address")
        return str(address)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"Couldn't look up the public IP address: {type(e).__name__}")
        return None


async def _look_up() -> Address:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        ipv4 = await _ask(client, IPV4_URL)
        best = ipv4 or await _ask(client, ANY_URL)
        # The first service can be down and the second still see the IPv4 address
        return Address(best if best and ":" not in best else None, best)


class PublicAddress:
    """Used on the event loop only."""

    def __init__(self) -> None:
        self._address: Optional[Address] = None
        self._until = 0.0
        self._lookup: Optional[asyncio.Task] = None

    async def _refresh(self) -> None:
        try:
            address = await _look_up()
        except Exception as e:
            print(f"Couldn't look up the public IP address: {e}")
            address = Address(None, None)
        self._address = address
        self._until = monotonic() + (KEEP if address.best else RETRY)

    def _start_if_old(self) -> Optional[asyncio.Task]:
        if self._address is not None and monotonic() < self._until:
            return None
        if self._lookup is None or self._lookup.done() or self._lookup.get_loop() is not asyncio.get_running_loop():
            self._lookup = asyncio.ensure_future(self._refresh())
        return self._lookup

    def known(self) -> Optional[Address]:
        """What the last lookup found, or None before the first has ended. Starts another if it's time."""
        self._start_if_old()
        return self._address

    async def get(self) -> Address:
        """The address, after waiting for a lookup if it's time for one."""
        lookup = self._start_if_old()
        if lookup:
            # Others can be waiting for the same lookup
            await asyncio.shield(lookup)
        return self._address or Address(None, None)
