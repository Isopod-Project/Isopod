import os
import shutil
import zipfile
import httpx
import json
import hashlib
import tempfile
import asyncio
from typing import Optional

from . import content_limits
from .published_files import MismatchError, PublishedFile

# Constants
MCPACKS_API_URL = "https://mcpacks.dev/api/v1/packs"


class PackError(RuntimeError):
    """Why a pack couldn't be downloaded."""


async def find_pack_file(client: httpx.AsyncClient, pack_id: str, mc_version: str) -> dict:
    """Modrinth's entry for the pack's newest file for this Minecraft version ("" for any), or else its newest file."""
    print(f"  Resolving {pack_id} for MC {mc_version or 'any'}...")
    # Don't filter by loader: most resource packs have no loader tag
    for params in ([{"game_versions": json.dumps([mc_version])}] if mc_version else []) + [None]:
        res = await client.get(f"https://api.modrinth.com/v2/project/{pack_id}/version", params=params)
        if res.status_code == 404:
            raise PackError("Modrinth doesn't have it.")
        if res.status_code != 200:
            raise PackError(f"Modrinth answered with an error ({res.status_code}).")
        versions = res.json()
        files = versions[0].get("files") or [] if versions else []
        if files:
            return next((f for f in files if f.get("primary")), files[0])
    raise PackError("Modrinth has no file for it.")


async def download_pack(client: httpx.AsyncClient, pack_id: str, mc_version: str, dest_path: str) -> None:
    """Download a pack and check it against Modrinth's hash. Raises PackError, and then dest_path stays as it was."""
    try:
        file = await find_pack_file(client, pack_id, mc_version)
        await content_limits.stream_download_to_file(
            client,
            file["url"],
            dest_path,
            max_bytes=content_limits.MAX_RESOURCE_PACK_DOWNLOAD_BYTES,
            deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
            follow_redirects=True,
            label="The download",
            published=PublishedFile.modrinth(file),
        )
    except (content_limits.ContentLimitError, MismatchError) as e:
        raise PackError(str(e)) from e
    except httpx.HTTPError as e:
        raise PackError("The connection to Modrinth failed.") from e
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise PackError("Modrinth's answer couldn't be read.") from e


MACOS_EXTRAS = "__MACOSX/"  # what macOS adds to a zip next to the real files


def _pack_root(names: list, overlays_of) -> str:
    """The folder in the zip that holds the pack: "" or, in some downloads, a folder such as "My Pack/".
    overlays_of(name) reads the folders with files for other Minecraft versions from a pack.mcmeta."""
    files = [n for n in names if not n.endswith("/") and not n.startswith(MACOS_EXTRAS)]
    # Every folder with an assets folder in it, those nearest to the top first and then in the order of the zip
    with_assets = sorted(dict.fromkeys(n[:i] for n in files for i in [("/" + n).find("/assets/")] if i >= 0), key=lambda f: f.count("/"))
    described = sorted((n for n in files if n.split("/")[-1] == "pack.mcmeta"), key=lambda n: n.count("/"))
    for name in described:
        folder = name[:-len("pack.mcmeta")]
        if folder in with_assets or any(f"{folder}{overlay}/" in with_assets for overlay in overlays_of(name)):
            return folder
    # A pack.mcmeta next to the folder with the pack, or none at all
    folder = with_assets[0] if with_assets else ""
    for overlay in overlays_of(described[0]) if described else []:
        if f"/{folder}".endswith(f"/{overlay}/"):
            return folder[:-len(f"{overlay}/")]
    return folder


def _plan_unpacking(zip_ref: zipfile.ZipFile, target_dir: str, budget: content_limits.ArchiveBudget) -> list:
    """Where each entry of a pack goes, as (entry, path, whether it's a folder), decided before anything is written (#219).

    Every kind of pack goes through this one check. A pack with an entry that would land outside target_dir,
    or with a link, is refused as a whole: no real pack has those."""
    # Some Windows programs write "assets\\minecraft"
    entries = [(info, info.filename.replace("\\", "/")) for info in zip_ref.infolist()]
    by_name = {name: info for info, name in entries}

    def overlays_of(name: str) -> list:
        try:
            data = content_limits.read_zip_member(zip_ref, by_name[name], budget, max_bytes=1024 * 1024)
            return [entry["directory"] for entry in json.loads(data.decode("utf-8-sig"))["overlays"]["entries"]]
        except content_limits.ContentLimitError:
            raise
        except (ValueError, KeyError, TypeError, RuntimeError, zipfile.BadZipFile):
            return []  # It has none, or Minecraft couldn't read them either

    pack_root = _pack_root([name for _, name in entries], overlays_of)
    # Next to the pack's folder, if it has none itself: the one nearest to the top
    outside = {}
    for name in sorted(by_name, key=lambda n: n.count("/")):
        base = name.split("/")[-1]
        if base in ("pack.mcmeta", "pack.png") and pack_root + base not in by_name and not name.startswith(MACOS_EXTRAS):
            outside.setdefault(base, name)
    plan = []
    for info, name in entries:
        if content_limits.is_zip_symlink(info):
            raise ValueError(f"it contains a symbolic link, {name}")
        if name.startswith(pack_root):
            inner = name[len(pack_root):]
        else:
            # Anything else next to the pack's folder isn't part of the pack
            inner = next((base for base, source in outside.items() if source == name), "")
        for path in (name, inner):
            named = set(path.split("/")) - {"", "."}
            if "\0" in info.orig_filename or (named and content_limits.safe_extract_target(target_dir, path) is None):
                raise ValueError(f"it contains an unsafe path, {name}")
        target = content_limits.safe_extract_target(target_dir, inner)
        if target and not inner.startswith(MACOS_EXTRAS):
            plan.append((info, target, name.endswith("/")))
    return plan


def merge_resource_packs(
    zip_paths,
    output_path,
    *,
    budget: Optional[content_limits.ArchiveBudget] = None,
):
    """Merge multiple resource pack ZIPs into a single bundle under one shared aggregate budget (#222)."""
    print(f"  Merging {len(zip_paths)} packs...")
    shared_budget = budget or content_limits.ArchiveBudget(
        max_members=content_limits.RESOURCE_PACK_MAX_MEMBERS,
        max_member_bytes=content_limits.RESOURCE_PACK_MAX_MEMBER_BYTES,
        max_total_bytes=content_limits.RESOURCE_PACK_MAX_EXPANDED_BYTES,
        deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE,
        label="Resource pack bundle",
    )
    tmp_output = content_limits._part_path(output_path)
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            # Process from BACK to FRONT (lowest priority first, so high priority overwrites)
            for path in reversed(zip_paths):
                shared_budget.check_deadline()
                if not os.path.exists(path):
                    continue
                base_name = os.path.basename(path)
                try:
                    with zipfile.ZipFile(path, 'r') as zip_ref:
                        for info in zip_ref.infolist():
                            shared_budget.count_member(info)
                        print(f"    -> Unpacking {base_name}")
                        for info, target, is_folder in _plan_unpacking(zip_ref, temp_dir, shared_budget):
                            if is_folder:
                                os.makedirs(target, exist_ok=True)
                            else:
                                content_limits.extract_zip_member(zip_ref, info, target, shared_budget)
                except content_limits.ContentLimitError:
                    raise
                except Exception as e:
                    # Leaving it out would give players a bundle that silently misses a pack
                    raise PackError(f"{os.path.splitext(base_name)[0]}: The pack can't be unpacked ({e}).") from e

            # Ensure a basic pack.mcmeta exists
            mcmeta_path = os.path.join(temp_dir, "pack.mcmeta")
            if not os.path.exists(mcmeta_path):
                with open(mcmeta_path, "w") as f:
                    json.dump({
                        "pack": {
                            "pack_format": 34,
                            "description": "Isopod Combined Resource Pack"
                        }
                    }, f)

            # Zip it back up into a temp file before replacing output_path atomically
            os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
            with zipfile.ZipFile(tmp_output, 'w', zipfile.ZIP_DEFLATED) as zip_out:
                for root, dirs, files in os.walk(temp_dir):
                    for file in files:
                        shared_budget.check_deadline()
                        full_path = os.path.join(root, file)
                        rel_path = os.path.relpath(full_path, temp_dir)
                        zip_out.write(full_path, rel_path)

            shared_budget.begin_commit()
            os.replace(tmp_output, output_path)
            tmp_output = None
            shared_budget.mark_committed()
            size = os.path.getsize(output_path)
            print(f"  Bundle created: {output_path} ({size} bytes)")
    finally:
        content_limits._cleanup_quietly(tmp_output)


async def upload_to_mcpacks(zip_path: str):
    """Upload a ZIP file to MCPacks and return (public_url, sha1_hash)."""
    print(f"  Uploading bundle to MCPacks (Global Access)...")
    async with httpx.AsyncClient(timeout=60.0) as client:
        with open(zip_path, "rb") as f:
            # MCPacks API expects 'file' field name
            files = {"file": ("bundle.zip", f, "application/zip")}
            res = await client.post(MCPACKS_API_URL, files=files)

            print(f"  MCPacks HTTP {res.status_code}")
            if res.status_code in (200, 201):
                try:
                    data = res.json()
                    # Actual MCPacks response: {"success": true, "data": {"download_url": "...", "sha1": "..."}}
                    if data.get("success") and "data" in data:
                        inner = data["data"]
                        url = inner.get("download_url")
                        sha = inner.get("sha1")
                        if url and sha:
                            return url, sha
                    
                    # Fallback for alternative response formats
                    url = data.get("download_url") or data.get("url")
                    sha = data.get("sha1") or data.get("hash")
                    return url, sha
                except Exception as e:
                    print(f"  ERROR: Failed to parse MCPacks JSON: {e} | Body: {res.text[:200]}")
            else:
                print(f"  UPLOAD FAILED: {res.text[:200]}")
            return None, None


def get_file_sha1(path: str):
    """Calculate SHA-1 hash of a file."""
    # Minecraft verifies resource packs by SHA-1; this is a checksum, not a security use
    sha1 = hashlib.sha1(usedforsecurity=False)
    with open(path, "rb") as f:
        while True:
            data = f.read(65536)
            if not data:
                break
            sha1.update(data)
    return sha1.hexdigest()
