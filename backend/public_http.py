"""HTTP to addresses that strangers choose, such as where a modpack's author put its server pack (#44).

Isopod runs inside the home network. Without this, somebody's pack could make it send requests to a router,
another container or a cloud provider's metadata service. The address is checked when it's connected to and is
the one that's used, so a name that changes in between doesn't help. That goes for every redirect too.
"""
import asyncio
import ipaddress
import socket
from typing import Dict, List

import httpx


class NotPublic(httpx.RequestError):
    """The address isn't on the internet, or isn't HTTPS."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        # 64:ff9b::/96 is IPv4 behind NAT64
        if inner is None and ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return _is_public(str(inner))
    return ip.is_global and not ip.is_multicast


def _public_address(request: httpx.Request) -> str:
    url = request.url
    if url.scheme != "https":
        raise NotPublic("Only HTTPS addresses are allowed.", request=request)
    try:
        found: List[str] = [str(info[4][0]) for info in socket.getaddrinfo(url.host, url.port or 443, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError) as e:
        raise httpx.ConnectError(f"{url.host} can't be found.", request=request) from e
    # All of them: a name with one address in the home network is up to something
    if not found or not all(_is_public(address.partition("%")[0]) for address in found):
        raise NotPublic(f"{url.host} isn't on the internet.", request=request)
    # Docker networks often have no IPv6
    return next((address for address in found if ":" not in address), found[0])


def _to_address(request: httpx.Request, address: str) -> httpx.Request:
    """The same request to that address. Host header and certificate check stay with the name."""
    return httpx.Request(request.method, request.url.copy_with(host=address), headers=request.headers, stream=request.stream,
                         extensions={**request.extensions, "sni_hostname": request.url.host})


class PublicTransport(httpx.BaseTransport):
    def __init__(self) -> None:
        # One for each name: a connection is for the certificate it was made with
        self._by_host: Dict[str, httpx.HTTPTransport] = {}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        address = _public_address(request)
        transport = self._by_host.setdefault(request.url.host, httpx.HTTPTransport(trust_env=False))
        return transport.handle_request(_to_address(request, address))

    def close(self) -> None:
        for transport in self._by_host.values():
            transport.close()


class AsyncPublicTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self._by_host: Dict[str, httpx.AsyncHTTPTransport] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        address = await asyncio.to_thread(_public_address, request)
        transport = self._by_host.setdefault(request.url.host, httpx.AsyncHTTPTransport(trust_env=False))
        return await transport.handle_async_request(_to_address(request, address))

    async def aclose(self) -> None:
        for transport in self._by_host.values():
            await transport.aclose()
