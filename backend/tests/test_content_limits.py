"""Bounded content processing, archive/image/download budgets, cleanup and responsiveness (#222).

Run from the repo root: python -m unittest backend/tests/test_content_limits.py
"""
import asyncio
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

import httpx
from fastapi import FastAPI, UploadFile
from PIL import Image

from backend import bedrock_addons, content_limits, main, memory_advice, modpacks, resource_packs, rollback


def _make_zip_bytes(entries: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_png_bytes(size=(16, 16), color=(10, 120, 220, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _upload(filename: str, data: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(data))


class DownloadBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_stream_download_accepts_within_budget_and_cleans_up_over_budget(self):
        def handler(request: httpx.Request):
            if request.url.path == "/ok":
                return httpx.Response(200, content=b"hello world")
            if request.url.path == "/too-big-header":
                return httpx.Response(200, headers={"content-length": "5000"}, content=b"x" * 100)
            if request.url.path == "/too-big-stream":
                # No Content-Length header; streams past budget
                async def gen():
                    for _ in range(10):
                        yield b"A" * 100
                return httpx.Response(200, stream=httpx.AsyncByteStream if False else _ChunkStream([b"A" * 100] * 10))
            return httpx.Response(404)

        async def run():
            transport = httpx.MockTransport(handler)
            async with httpx.AsyncClient(transport=transport) as client:
                ok_path = os.path.join(self.tmp.name, "ok.bin")
                n = await content_limits.stream_download_to_file(client, "https://example.test/ok", ok_path, max_bytes=64)
                self.assertEqual(n, 11)
                with open(ok_path, "rb") as f:
                    self.assertEqual(f.read(), b"hello world")

                hdr_path = os.path.join(self.tmp.name, "hdr.bin")
                with self.assertRaises(content_limits.ContentLimitError) as ctx:
                    await content_limits.stream_download_to_file(client, "https://example.test/too-big-header", hdr_path, max_bytes=64)
                self.assertEqual(ctx.exception.status_code, 413)
                self.assertFalse(os.path.exists(hdr_path))

                stream_path = os.path.join(self.tmp.name, "stream.bin")
                with self.assertRaises(content_limits.ContentLimitError) as ctx:
                    await content_limits.stream_download_to_file(client, "https://example.test/too-big-stream", stream_path, max_bytes=250)
                self.assertEqual(ctx.exception.status_code, 413)
                self.assertFalse(os.path.exists(stream_path))

        asyncio.run(run())
        # Only the valid file exists; no leftover .part files
        self.assertEqual(os.listdir(self.tmp.name), ["ok.bin"])


class _ChunkStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self._chunks = chunks

    async def __aiter__(self):
        for c in self._chunks:
            yield c


class ArchiveAndSharedBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_resource_pack_merge_enforces_shared_aggregate_budget_and_cleans_up(self):
        pack1 = os.path.join(self.tmp.name, "p1.zip")
        pack2 = os.path.join(self.tmp.name, "p2.zip")
        with open(pack1, "wb") as f:
            f.write(_make_zip_bytes({"assets/a.txt": b"A" * 600}))
        with open(pack2, "wb") as f:
            f.write(_make_zip_bytes({"assets/b.txt": b"B" * 600}))

        # Each pack is 600 bytes (< 1000), but together they exceed the shared 1000-byte aggregate budget
        bundle = os.path.join(self.tmp.name, "bundle.zip")
        shared = content_limits.ArchiveBudget(
            max_members=100,
            max_member_bytes=1000,
            max_total_bytes=1000,
            label="Resource pack bundle",
        )
        with self.assertRaises(content_limits.ContentLimitError):
            resource_packs.merge_resource_packs([pack1, pack2], bundle, budget=shared)
        self.assertFalse(os.path.exists(bundle))
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.endswith(".part")], [])

        # Within budget succeeds
        ok_budget = content_limits.ArchiveBudget(max_members=100, max_member_bytes=1000, max_total_bytes=2000)
        resource_packs.merge_resource_packs([pack1, pack2], bundle, budget=ok_budget)
        self.assertTrue(os.path.exists(bundle))

    def test_bedrock_nested_mcaddon_shares_aggregate_budget(self):
        manifest = lambda uid, name: json.dumps({
            "format_version": 2,
            "header": {"name": name, "description": "", "uuid": uid, "version": [1, 0, 0], "min_engine_version": [1, 20, 0]},
            "modules": [{"type": "resources", "uuid": uid[:-1] + "9", "version": [1, 0, 0]}],
        }).encode()
        inner1 = _make_zip_bytes({
            "manifest.json": manifest("11111111-1111-4111-8111-111111111111", "Pack 1"),
            "textures/a.bin": b"X" * 600,
        })
        inner2 = _make_zip_bytes({
            "manifest.json": manifest("22222222-2222-4222-8222-222222222222", "Pack 2"),
            "textures/b.bin": b"Y" * 600,
        })
        mcaddon = os.path.join(self.tmp.name, "combo.mcaddon")
        with open(mcaddon, "wb") as f:
            f.write(_make_zip_bytes({"one.mcpack": inner1, "two.mcpack": inner2}))

        work = os.path.join(self.tmp.name, "work")
        os.makedirs(work, exist_ok=True)
        # Aggregate expanded bytes across outer + both nested packs exceed patched limit
        with mock.patch.object(bedrock_addons, "MAX_UNPACKED_BYTES", 1000):
            with self.assertRaises(bedrock_addons.AddonError):
                bedrock_addons.unpack_addon(mcaddon, work, "combo.mcaddon")

    def test_import_refuses_a_bad_memory_value_before_creating_anything(self):
        servers_dir = os.path.join(self.tmp.name, "servers")
        os.makedirs(servers_dir, exist_ok=True)
        archive = _make_zip_bytes({"world/level.dat": b"ok"})
        with mock.patch.object(main, "SERVERS_DIR", servers_dir):
            for memory in ("lots", "4 G", "-1G", "4G\nEVIL: 1"):
                with self.subTest(memory=memory), self.assertRaises(main.HTTPException) as ctx:
                    asyncio.run(main.import_instance(
                        file=_upload("world.zip", archive), name="World", memory=memory, eula_accepted="true"))
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertEqual(ctx.exception.detail, main.MEMORY_INVALID)
        self.assertEqual(os.listdir(servers_dir), [])

    def test_import_instance_rejects_over_budget_fixtures_and_cleans_up(self):
        servers_dir = os.path.join(self.tmp.name, "servers")
        os.makedirs(servers_dir, exist_ok=True)

        # Oversized upload rejected before creating instance folder
        big_zip = _make_zip_bytes({"world/level.dat": b"0" * 512})
        with mock.patch.object(main, "SERVERS_DIR", servers_dir), \
             mock.patch.object(content_limits, "MAX_IMPORT_ARCHIVE_BYTES", 64):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.import_instance(file=_upload("big.zip", big_zip), name="BigWorld", eula_accepted="true"))
            self.assertEqual(ctx.exception.status_code, 413)
        self.assertEqual(os.listdir(servers_dir), [])

        # Over-budget member count rejected and instance directory cleaned up
        many_files = {f"world/f{i}.txt": b"x" for i in range(15)}
        many_files["world/level.dat"] = b"ok"
        many_zip = _make_zip_bytes(many_files)
        with mock.patch.object(main, "SERVERS_DIR", servers_dir), \
             mock.patch.object(content_limits, "IMPORT_MAX_MEMBERS", 5):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.import_instance(file=_upload("many.zip", many_zip), name="ManyWorld", eula_accepted="true"))
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(os.listdir(servers_dir), [])

        # Over-budget expanded bytes rejected and cleaned up
        expanded_zip = _make_zip_bytes({"world/level.dat": b"A" * 2048})
        with mock.patch.object(main, "SERVERS_DIR", servers_dir), \
             mock.patch.object(content_limits, "IMPORT_MAX_EXPANDED_BYTES", 512):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.import_instance(file=_upload("exp.zip", expanded_zip), name="ExpWorld", eula_accepted="true"))
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(os.listdir(servers_dir), [])

    def test_jar_metadata_modpack_index_and_image_budgets(self):
        # Valid JAR with valid PNG icon
        good_jar = os.path.join(self.tmp.name, "good.jar")
        with open(good_jar, "wb") as f:
            f.write(_make_zip_bytes({
                "fabric.mod.json": json.dumps({"id": "good", "name": "Good Mod", "version": "1.0", "icon": "icon.png"}).encode(),
                "icon.png": _make_png_bytes((16, 16)),
            }))
        meta = main.parse_mod_jar_metadata(good_jar)
        self.assertEqual(meta["id"], "good")
        self.assertTrue((meta["icon_url"] or "").startswith("data:image/png;base64,"))

        # JAR with over-budget embedded icon dimension skips icon cleanly
        with mock.patch.object(content_limits, "MAX_IMAGE_DIMENSION", 8):
            meta_limited = main.parse_mod_jar_metadata(good_jar)
        self.assertEqual(meta_limited["id"], "good")
        self.assertIsNone(meta_limited["icon_url"])

        # Modpack .mrpack index over metadata byte budget is rejected
        mrpack = _make_zip_bytes({"modrinth.index.json": json.dumps({"files": [{"path": "mods/a.jar"}] * 50}).encode()})
        with mock.patch.object(content_limits, "MODPACK_MAX_METADATA_BYTES", 64):
            with self.assertRaises(content_limits.ContentLimitError):
                modpacks.parse_mrpack_index(mrpack)

        # Oversized mod upload leaves no partial file in mods/
        mods_dir = os.path.join(self.tmp.name, "mods")
        os.makedirs(mods_dir, exist_ok=True)
        with mock.patch.object(main, "get_instance_mods_dir", return_value=mods_dir), \
             mock.patch.object(main, "get_instance_path", return_value=self.tmp.name), \
             mock.patch.object(main, "take_pre_update_snapshot"), \
             mock.patch.object(content_limits, "MAX_MOD_JAR_BYTES", 32):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.upload_instance_mod("srv1", _upload("big.jar", b"J" * 128)))
            self.assertEqual(ctx.exception.status_code, 413)
        self.assertEqual(os.listdir(mods_dir), [])

        # Oversized icon dimensions rejected without writing
        inst_dir = os.path.join(self.tmp.name, "inst")
        os.makedirs(os.path.join(inst_dir, "data"), exist_ok=True)
        with mock.patch.object(main, "get_instance_path", return_value=inst_dir), \
             mock.patch.object(content_limits, "MAX_IMAGE_DIMENSION", 8):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.upload_icon("srv1", _upload("icon.png", _make_png_bytes((32, 32)))))
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertFalse(os.path.exists(os.path.join(inst_dir, "icon.png")))


class BoundedWorkerResponsivenessTests(unittest.TestCase):
    def test_worker_deadline_trips_cancellation_and_rejects_overflow(self):
        pool = content_limits.BoundedWorkerPool(max_workers=1, max_pending=1, cancel_grace=0.1)
        self.addCleanup(pool.shutdown, False)

        entered = threading.Event()
        release = threading.Event()

        def blocking_job(budget: content_limits.ArchiveBudget):
            entered.set()
            release.wait(timeout=3)
            budget.check_deadline()
            return "done"

        async def scenario():
            b1 = content_limits.ArchiveBudget(max_members=10, max_member_bytes=100, max_total_bytes=100, label="Slow job")
            task = asyncio.create_task(pool.run(blocking_job, b1, timeout=0.05, budget=b1))
            await asyncio.to_thread(entered.wait, 2)

            # Pool is at max_pending=1 -> second job is shed immediately with 503
            with self.assertRaises(content_limits.ContentLimitError) as busy_ctx:
                await pool.run(lambda: "second", timeout=1)
            self.assertEqual(busy_ctx.exception.status_code, 503)

            # First job times out with 504 and cooperatively cancels its budget
            with self.assertRaises(content_limits.ContentLimitError) as timeout_ctx:
                await task
            self.assertEqual(timeout_ctx.exception.status_code, 504)
            self.assertTrue(b1.cancelled)
            release.set()

        asyncio.run(scenario())

    def test_expired_queued_job_is_dropped_without_running(self):
        pool = content_limits.BoundedWorkerPool(max_workers=1, max_pending=4, cancel_grace=0.2)
        self.addCleanup(pool.shutdown, True)

        first_entered = threading.Event()
        release_first = threading.Event()
        second_ran = threading.Event()

        def first_job():
            first_entered.set()
            release_first.wait(timeout=3)
            return "first"

        def second_job():
            second_ran.set()
            return "second"

        async def scenario():
            t1 = asyncio.create_task(pool.run(first_job, timeout=3.0))
            await asyncio.to_thread(first_entered.wait, 2)

            # Second job sits in the queue and expires before the worker is free
            with self.assertRaises(content_limits.ContentLimitError) as ctx:
                await pool.run(second_job, timeout=0.05, queue_timeout=0.05)
            self.assertEqual(ctx.exception.status_code, 504)

            release_first.set()
            self.assertEqual(await t1, "first")
            # Wait briefly to make sure the pool drained and never ran second_job
            await asyncio.sleep(0.05)
            self.assertFalse(second_ran.is_set())

        asyncio.run(scenario())

    def test_execution_deadline_starts_when_worker_begins_not_while_queued(self):
        pool = content_limits.BoundedWorkerPool(max_workers=1, max_pending=4)
        self.addCleanup(pool.shutdown, True)

        first_entered = threading.Event()
        release_first = threading.Event()

        def first_job():
            first_entered.set()
            release_first.wait(timeout=3)
            return "first"

        def second_job(budget: content_limits.ArchiveBudget):
            budget.check_deadline()
            return "second-ok"

        async def scenario():
            t1 = asyncio.create_task(pool.run(first_job, timeout=3.0))
            await asyncio.to_thread(first_entered.wait, 2)

            # Create budget with a short execution deadline; queue wait exceeds it,
            # but queue_timeout allows waiting and execution deadline resets when work starts.
            budget = content_limits.ArchiveBudget(
                max_members=10,
                max_member_bytes=100,
                max_total_bytes=100,
                deadline_seconds=0.1,
                label="Queued job",
            )
            t2 = asyncio.create_task(pool.run(second_job, budget, timeout=0.5, queue_timeout=2.0, budget=budget))
            await asyncio.sleep(0.15)
            release_first.set()
            self.assertEqual(await t1, "first")
            self.assertEqual(await t2, "second-ok")

        asyncio.run(scenario())

    def test_extract_pool_does_not_starve_fast_metadata_pool(self):
        entered = []
        release = threading.Event()

        def slow_extract():
            entered.append(1)
            release.wait(timeout=3)
            return "extracted"

        async def scenario():
            tasks = [
                asyncio.create_task(content_limits.run_bounded(slow_extract, timeout=3.0, pool="extract"))
                for _ in range(content_limits.extract_worker_pool.max_workers)
            ]
            # Wait until all extract workers are busy
            for _ in range(50):
                if len(entered) >= content_limits.extract_worker_pool.max_workers:
                    break
                await asyncio.sleep(0.01)

            # Fast pool job still completes immediately while extract pool is saturated
            fast_res = await asyncio.wait_for(
                content_limits.run_bounded(lambda: "fast-ok", timeout=1.0, pool="fast"),
                timeout=1.0,
            )
            self.assertEqual(fast_res, "fast-ok")

            release.set()
            results = await asyncio.gather(*tasks)
            self.assertEqual(results, ["extracted"] * len(tasks))

        asyncio.run(scenario())

    def test_ordinary_dashboard_requests_stay_responsive_during_heavy_extraction(self):
        app = FastAPI()

        @app.get("/api/health")
        async def health():
            return {"ok": True}

        entered = threading.Event()
        release = threading.Event()

        def slow_parse():
            entered.set()
            release.wait(timeout=5)
            return {"done": True}

        async def scenario():
            # Start heavy work in bounded worker pool while issuing normal async HTTP health checks
            heavy = asyncio.create_task(content_limits.run_bounded(slow_parse, timeout=5.0, pool="extract"))
            await asyncio.to_thread(entered.wait, 2)

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                for _ in range(5):
                    res = await asyncio.wait_for(client.get("/api/health"), timeout=1.0)
                    self.assertEqual(res.status_code, 200)
                    self.assertEqual(res.json(), {"ok": True})

            release.set()
            self.assertEqual(await heavy, {"done": True})

        asyncio.run(scenario())


class TimeoutSafetyAndHardeningRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _make_mcpack(self, uid="11111111-1111-4111-8111-111111111111", name="Timeout Pack") -> bytes:
        manifest = json.dumps({
            "format_version": 2,
            "header": {"name": name, "description": "", "uuid": uid, "version": [1, 0, 0], "min_engine_version": [1, 20, 0]},
            "modules": [{"type": "resources", "uuid": uid[:-1] + "9", "version": [1, 0, 0]}],
        }).encode()
        return _make_zip_bytes({"manifest.json": manifest, "textures/a.txt": b"ok"})

    def test_bedrock_timeout_before_commit_exits_cleanly_without_installing(self):
        data_dir = os.path.join(self.tmp.name, "data")
        os.makedirs(data_dir, exist_ok=True)
        mcpack = os.path.join(self.tmp.name, "pack.mcpack")
        with open(mcpack, "wb") as f:
            f.write(self._make_mcpack())

        entered = threading.Event()
        worker_exited = threading.Event()
        real_unpack = bedrock_addons.unpack_addon

        def slow_unpack(*args, **kwargs):
            entered.set()
            budget = kwargs.get("shared_budget")
            try:
                # Wait until cancelled by pool timeout, then proceed to real check
                for _ in range(200):
                    if budget is not None and budget.cancelled:
                        break
                    threading.Event().wait(0.01)
                return real_unpack(*args, **kwargs)
            finally:
                worker_exited.set()

        async def scenario():
            budget = content_limits.ArchiveBudget(
                max_members=100,
                max_member_bytes=1024 * 1024,
                max_total_bytes=1024 * 1024,
                deadline_seconds=0.05,
                label="pack.mcpack",
            )
            with mock.patch.object(bedrock_addons, "unpack_addon", side_effect=slow_unpack):
                with self.assertRaises(content_limits.ContentLimitError) as ctx:
                    await content_limits.run_bounded(
                        lambda: bedrock_addons.install_addon(data_dir, mcpack, "pack.mcpack", {}, shared_budget=budget),
                        timeout=0.05,
                        budget=budget,
                        pool="extract",
                    )
                self.assertEqual(ctx.exception.status_code, 504)
            # Worker MUST have exited before run_bounded raised, and ZERO packs installed
            self.assertTrue(worker_exited.is_set())
            self.assertFalse(os.path.exists(os.path.join(data_dir, "resource_packs")))
            self.assertFalse(os.path.exists(os.path.join(data_dir, "worlds")))

        asyncio.run(scenario())

    def test_bedrock_timeout_after_commit_begins_returns_committed_result(self):
        data_dir = os.path.join(self.tmp.name, "data")
        os.makedirs(data_dir, exist_ok=True)
        mcpack = os.path.join(self.tmp.name, "pack.mcpack")
        with open(mcpack, "wb") as f:
            f.write(self._make_mcpack())

        real_set_enabled = bedrock_addons.set_pack_enabled

        def slow_commit_enable(*args, **kwargs):
            # Sleep past the 0.05s timeout AFTER begin_commit() was already acquired
            threading.Event().wait(0.12)
            return real_set_enabled(*args, **kwargs)

        async def scenario():
            budget = content_limits.ArchiveBudget(
                max_members=100,
                max_member_bytes=1024 * 1024,
                max_total_bytes=1024 * 1024,
                deadline_seconds=0.05,
                label="pack.mcpack",
            )
            with mock.patch.object(bedrock_addons, "set_pack_enabled", side_effect=slow_commit_enable):
                installed = await content_limits.run_bounded(
                    lambda: bedrock_addons.install_addon(data_dir, mcpack, "pack.mcpack", {}, shared_budget=budget),
                    timeout=0.05,
                    budget=budget,
                    pool="extract",
                )
            # Must NOT report failed after a committed install!
            self.assertEqual(len(installed), 1)
            self.assertTrue(budget.committed)

        asyncio.run(scenario())

    def test_import_timeout_waits_for_worker_exit_and_leaves_no_partial_dir(self):
        servers_dir = os.path.join(self.tmp.name, "servers")
        os.makedirs(servers_dir, exist_ok=True)
        zip_bytes = _make_zip_bytes({"world/level.dat": b"ok", "world/data.bin": b"X" * 1024})
        worker_exited = threading.Event()
        real_extract = content_limits.extract_zip_archive

        def slow_extract(archive_path, extract_dir, budget, **kwargs):
            try:
                for _ in range(200):
                    budget.check_deadline()
                    threading.Event().wait(0.01)
                return real_extract(archive_path, extract_dir, budget, **kwargs)
            finally:
                worker_exited.set()

        with mock.patch.object(main, "SERVERS_DIR", servers_dir), \
             mock.patch.object(content_limits, "DEFAULT_EXTRACT_DEADLINE", 0.05), \
             mock.patch.object(content_limits, "extract_zip_archive", side_effect=slow_extract):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.import_instance(file=_upload("slow.zip", zip_bytes), name="SlowWorld", eula_accepted="true"))
            self.assertEqual(ctx.exception.status_code, 504)
        self.assertTrue(worker_exited.is_set())
        self.assertEqual(os.listdir(servers_dir), [])

    def test_valid_10002_entry_jar_parses_metadata_and_caches_icon_decode(self):
        entries = {f"assets/mod/f{i}.txt": b"" for i in range(10_000)}
        entries["fabric.mod.json"] = json.dumps({"id": "bigmod", "name": "Big Mod", "version": "2.3.4", "icon": "icon.png"}).encode()
        entries["icon.png"] = _make_png_bytes((16, 16))
        jar_path = os.path.join(self.tmp.name, "bigmod-2.3.4.jar")
        with open(jar_path, "wb") as f:
            f.write(_make_zip_bytes(entries))

        with mock.patch.object(content_limits, "validate_image_bytes", wraps=content_limits.validate_image_bytes) as spy:
            meta1 = main.parse_mod_jar_metadata(jar_path)
            self.assertEqual(meta1["id"], "bigmod")
            self.assertEqual(meta1["version"], "2.3.4")
            self.assertTrue((meta1["icon_url"] or "").startswith("data:image/png;base64,"))
            self.assertEqual(spy.call_count, 1)

            # Second list load uses cached metadata and avoids re-decoding the icon
            meta2 = main.parse_mod_jar_metadata(jar_path)
            self.assertEqual(meta2, meta1)
            self.assertEqual(spy.call_count, 1)

    def test_mrpack_over_budget_error_is_surfaced_not_silently_swallowed(self):
        servers_dir = os.path.join(self.tmp.name, "servers")
        os.makedirs(servers_dir, exist_ok=True)
        oversized_mrpack = _make_zip_bytes({"modrinth.index.json": json.dumps({"files": [{"path": "mods/a.jar"}] * 50}).encode()})

        def handler(request: httpx.Request):
            if request.url.path == "/v2/version/ver1":
                return httpx.Response(200, json={
                    "id": "ver1",
                    "game_versions": ["1.21.1"],
                    "files": [{"filename": "pack.mrpack", "url": "https://cdn.modrinth.com/data/p/versions/ver1/pack.mrpack"}],
                })
            if request.url.path.endswith("pack.mrpack"):
                return httpx.Response(200, content=oversized_mrpack)
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient

        req = main.CreateInstanceRequest(
            name="OverBudgetPack",
            template="MODRINTH",
            port=25570,
            eula_accepted=True,
            modrinth_id="my-pack",
            modpack_version="ver1",
        )
        with mock.patch.object(main, "SERVERS_DIR", servers_dir), \
             mock.patch.object(content_limits, "MODPACK_MAX_METADATA_BYTES", 32), \
             mock.patch.object(main.httpx, "AsyncClient", side_effect=lambda *a, **kw: real_client(transport=transport, **{k: v for k, v in kw.items() if k != "transport"})):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main._create_instance(req))
            self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(os.listdir(servers_dir), [])

    def _server_with_two_packs(self) -> str:
        inst_dir = os.path.join(self.tmp.name, "srv")
        os.makedirs(inst_dir, exist_ok=True)
        with open(os.path.join(inst_dir, "docker-compose.yml"), "w") as f:
            f.write(
                "services:\n"
                "  mc:\n"
                "    image: itzg/minecraft-server\n"
                "    volumes:\n"
                "      - ./data:/data\n"
                "    environment:\n"
                "      - TYPE=PAPER\n"
                "      - VERSION=1.21.1\n"
                "      - RESOURCE_PACKS_MODRINTH=pack1,pack2\n"
            )
        return inst_dir

    def test_start_instance_surfaces_over_budget_resource_pack_bundle(self):
        inst_dir = self._server_with_two_packs()
        pack1_bytes = _make_zip_bytes({"assets/a.txt": b"A" * 600})
        pack2_bytes = _make_zip_bytes({"assets/b.txt": b"B" * 600})

        async def fake_dl(client, mid, mc_version, dest_path):
            with open(dest_path, "wb") as out:
                out.write(pack1_bytes if mid == "pack1" else pack2_bytes)

        with mock.patch.object(main, "SERVERS_DIR", self.tmp.name), \
             mock.patch.object(main, "get_instance_path", return_value=inst_dir), \
             mock.patch.object(main.rp, "download_pack", side_effect=fake_dl), \
             mock.patch.object(content_limits, "RESOURCE_PACK_MAX_EXPANDED_BYTES", 800):
            with self.assertRaises(main.HTTPException) as ctx:
                asyncio.run(main.start_instance("srv"))
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("Resource pack bundling failed", ctx.exception.detail)

    def test_a_bedrock_server_starts_without_java_resource_packs(self):
        inst_dir = self._server_with_two_packs()
        compose = os.path.join(inst_dir, "docker-compose.yml")
        with open(compose) as f:
            text = f.read()
        with open(compose, "w") as f:
            f.write(text.replace("itzg/minecraft-server", "itzg/minecraft-bedrock-server").replace("PAPER", "BEDROCK"))
        with mock.patch.object(main, "SERVERS_DIR", self.tmp.name), \
             mock.patch.object(main, "get_instance_path", return_value=inst_dir), \
             mock.patch.object(main.rp, "download_pack") as download, \
             mock.patch.object(main, "_back_up_before_start", return_value=None), \
             mock.patch.object(main, "bedrock_advertise_address", mock.AsyncMock(return_value=None)), \
             mock.patch.object(main.server_operations, "run", return_value=mock.Mock(returncode=0)):
            asyncio.run(main.start_instance("srv"))
        download.assert_not_called()
        with open(compose) as f:
            self.assertNotIn("RESOURCE_PACK_ID", f.read())

    def test_a_pack_with_an_unsafe_path_does_not_stop_the_server_from_starting(self):
        inst_dir = self._server_with_two_packs()

        async def fake_dl(client, mid, mc_version, dest_path):
            with open(dest_path, "wb") as out:
                out.write(_make_zip_bytes({"assets/a.txt": b"A", **({"../b.txt": b"B"} if mid == "pack2" else {})}))

        with mock.patch.object(main, "SERVERS_DIR", self.tmp.name), \
             mock.patch.object(main, "get_instance_path", return_value=inst_dir), \
             mock.patch.object(main.rp, "download_pack", side_effect=fake_dl), \
             mock.patch.object(main.rp, "upload_to_mcpacks") as upload, \
             mock.patch.object(main, "_back_up_before_start", return_value=None), \
             mock.patch.object(main.server_operations, "run", return_value=mock.Mock(returncode=0)):
            answer = asyncio.run(main.start_instance("srv"))
        self.assertIn("pack2: The pack can't be unpacked (it contains an unsafe path, ../b.txt).", answer["warning"])
        upload.assert_not_called()

    def test_rollback_read_jar_bounds_nested_jar_reads(self):
        nested_jar = _make_zip_bytes({
            "fabric.mod.json": json.dumps({"id": "nestedlib", "name": "Nested", "version": "1.0"}).encode(),
            "blob.bin": b"Z" * 4096,
        })
        outer_jar = _make_zip_bytes({
            "fabric.mod.json": json.dumps({"id": "outermod", "name": "Outer", "version": "1.0"}).encode(),
            "META-INF/jars/nested.jar": nested_jar,
        })
        # Within budget -> extracts nested provides
        ok_info = rollback.read_jar(outer_jar, "outer-1.0.jar")
        self.assertEqual(ok_info["id"], "outermod")
        self.assertIn("nestedlib", ok_info["provides"])

        # Tight nested jar budget -> skips over-budget nested jar without failing outer metadata
        with mock.patch.object(content_limits, "ROLLBACK_NESTED_JAR_MAX_BYTES", 64):
            bounded_info = rollback.read_jar(outer_jar, "outer-1.0.jar")
        self.assertEqual(bounded_info["id"], "outermod")
        self.assertNotIn("nestedlib", bounded_info["provides"])

    def test_memory_advice_bounds_fallback_stream_and_range_reads(self):
        # Fallback GET without Content-Length streaming past budget is rejected without full buffering
        class _SyncStream(httpx.SyncByteStream):
            def __iter__(self):
                for _ in range(10):
                    yield b"B" * 100

        def handler(request: httpx.Request):
            if request.url.path == "/big":
                return httpx.Response(200, stream=_SyncStream())
            if request.url.path == "/range":
                return httpx.Response(206, content=b"R" * 100)
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        with httpx.Client(transport=transport) as client:
            with self.assertRaises(content_limits.ContentLimitError) as ctx:
                memory_advice._stream_download_sync(client, "https://example.test/big", max_bytes=250, deadline_seconds=10.0)
            self.assertEqual(ctx.exception.status_code, 413)

            rf = memory_advice.RangeFile(client, "https://example.test/range", size=1000, max_total_bytes=150, max_requests=2)
            buf = bytearray(100)
            self.assertEqual(rf.readinto(buf), 100)
            with self.assertRaises(content_limits.ContentLimitError) as rctx:
                rf.readinto(buf)
            self.assertEqual(rctx.exception.status_code, 413)


if __name__ == "__main__":
    unittest.main()
