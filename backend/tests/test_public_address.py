"""Finding the public IP address, also without a connection (#333)."""
import asyncio
import tempfile
import time
import unittest
from unittest import mock

import httpx
from fastapi import HTTPException

from backend import main, public_address
from backend.public_address import ANY_URL, IPV4_URL, Address, PublicAddress
from backend.tests.test_server_operations import ServerCase


class LookupCase(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.answers = {IPV4_URL: "203.0.113.5", ANY_URL: "2001:db8::1"}
        self.wait = 0
        test = self

        async def get(client, url, **_):
            test.asked.append(url)
            await asyncio.sleep(test.wait)
            answer = test.answers[url]
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(200, json=answer if isinstance(answer, dict) else {"ip": answer}, request=httpx.Request("GET", url))
        self.enterContext(mock.patch.object(httpx.AsyncClient, "get", get))
        self.now = 1000.0
        self.enterContext(mock.patch.object(public_address, "monotonic", lambda: self.now))


class PublicAddressTests(LookupCase):
    def test_ipv4_comes_first_and_is_kept(self):
        async def run():
            public = PublicAddress()
            self.assertIsNone(public.known())
            self.assertEqual(await public.get(), Address("203.0.113.5", "203.0.113.5"))
            self.now += public_address.KEEP - 1
            self.assertEqual(public.known().best, "203.0.113.5")
            self.assertEqual(self.asked, [IPV4_URL])
            self.now += 1
            self.answers[IPV4_URL] = "203.0.113.6"
            self.assertEqual((await public.get()).ipv4, "203.0.113.6")
        asyncio.run(run())

    def test_a_network_with_only_ipv6(self):
        self.answers[IPV4_URL] = httpx.ConnectError("no route")
        self.assertEqual(asyncio.run(PublicAddress().get()), Address(None, "2001:db8::1"))

    def test_the_second_service_can_give_the_ipv4_address(self):
        self.answers = {IPV4_URL: httpx.ConnectError("down"), ANY_URL: "203.0.113.6"}
        self.assertEqual(asyncio.run(PublicAddress().get()), Address("203.0.113.6", "203.0.113.6"))

    def test_a_lookup_from_a_closed_loop_does_not_block_the_next(self):
        public = PublicAddress()
        self.wait = 60
        loop = asyncio.new_event_loop()

        async def start():
            public.known()
        loop.run_until_complete(start())
        loop.close()
        self.wait = 0
        self.assertEqual(asyncio.run(public.get()).ipv4, "203.0.113.5")

    def test_a_failure_is_remembered_for_a_while(self):
        self.answers = dict.fromkeys(self.answers, httpx.ConnectTimeout("offline"))

        async def run():
            public = PublicAddress()
            self.assertEqual(await public.get(), Address(None, None))
            self.now += public_address.RETRY - 1
            for _ in range(5):
                self.assertEqual(public.known(), Address(None, None))
            self.assertEqual(len(self.asked), 2)
            self.now += 1
            self.answers[IPV4_URL] = "203.0.113.5"
            self.assertEqual((await public.get()).best, "203.0.113.5")
        asyncio.run(run())

    def test_what_is_not_an_address_is_a_failure(self):
        for answer in ({"ip": "<html>"}, {"ip": None}, {}, {"ip": ["203.0.113.5"]}, {"ip": "127.0.0.1"}, {"ip": "::1"}, {"ip": "0.0.0.0"}):
            with self.subTest(answer=answer):
                self.answers = dict.fromkeys(self.answers, answer)
                self.assertEqual(asyncio.run(PublicAddress().get()), Address(None, None))

    def test_many_ask_at_once_and_one_lookup_runs(self):
        self.wait = 0.05

        async def run():
            public = PublicAddress()
            first = asyncio.ensure_future(public.get())
            others = [asyncio.ensure_future(public.get()) for _ in range(5)]
            await asyncio.sleep(0)
            first.cancel()
            self.assertEqual({await other for other in others}, {Address("203.0.113.5", "203.0.113.5")})
        asyncio.run(run())
        self.assertEqual(self.asked, [IPV4_URL])


class StatusTests(ServerCase):
    def status(self, port=None, public=None, **settings):
        with mock.patch.object(main.public_address, "known", return_value=public), \
                mock.patch.object(main, "get_settings", return_value=settings), \
                mock.patch.object(main, "shared_docker_check", mock.AsyncMock(return_value={"bedrock_port": port})):
            return asyncio.run(main.get_instance_status("one"))

    def test_status_does_not_wait_for_the_lookup(self):
        async def slow(*_, **__):
            await asyncio.sleep(30)

        async def run():
            before = time.monotonic()
            for _ in range(3):
                status = await main.get_instance_status("one")
            self.assertNotIn("public_ip", status)
            self.assertLess(time.monotonic() - before, 5)
        with mock.patch.object(main, "public_address", PublicAddress()), mock.patch.object(httpx.AsyncClient, "get", slow):
            asyncio.run(run())

    def test_status_says_what_is_known(self):
        found, failed = Address("203.0.113.5", "203.0.113.5"), Address(None, None)
        self.assertEqual(self.status(), {"bedrock_port": None})
        self.assertEqual(self.status(public=failed), {"bedrock_port": None, "public_ip": None})
        self.assertEqual(self.status(19132, failed), {"bedrock_port": 19132, "public_ip": None, "bedrock_address": None})
        self.assertEqual(self.status(19132, found), {"bedrock_port": 19132, "public_ip": "203.0.113.5", "bedrock_address": "203.0.113.5"})
        self.assertEqual(self.status(19132, bedrockAddress="192.168.1.20"), {"bedrock_port": 19132, "bedrock_address": "192.168.1.20"})


class LanAddressTests(unittest.TestCase):
    def test_setting(self):
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.enterContext(tempfile.TemporaryDirectory())))
        for typed, saved in (("", ""), (" 192.168.1.20 ", "192.168.1.20"), ("[fd12::1]", "fd12::1"), ("minecraft.local", "minecraft.local"), ("nas", "nas"), (None, "")):
            with self.subTest(typed=typed):
                main.update_settings({"lanAddress": typed})
                self.assertEqual(main.get_settings()["lanAddress"], saved)
        for bad in ("192.168.1.20:25565", "http://nas", "192.168.1", "300.1.1.1", "127.0.0.1", "::1", "0.0.0.0", "localhost", "a.localhost", "my nas", "a..b", "x" * 300, "-x"):
            with self.subTest(bad=bad), self.assertRaises(HTTPException) as refused:
                main.update_settings({"lanAddress": bad})
            self.assertEqual(refused.exception.status_code, 400)
        self.assertEqual(main.get_settings()["lanAddress"], "")
