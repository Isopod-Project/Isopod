import os
import shutil
import zipfile
import httpx
import json
import hashlib
import tempfile
import asyncio
from typing import List, Dict, Optional

from . import content_limits

# Constants
MCPACKS_API_URL = "https://mcpacks.dev/api/v1/packs"


async def _fetch_pack_url(client: httpx.AsyncClient, pack_id: str, provider: str, mc_version: str):
    """Try to find a download URL for a specific pack + MC version combo."""
    if provider == 'modrinth':
        try:
            # Don't filter by loader — most resource packs have no loader tag
            res = await client.get(
                f"https://api.modrinth.com/v2/project/{pack_id}/version",
                params={"game_versions": f'["{mc_version}"]'}
            )
            if res.status_code == 200:
                data = res.json()
                if data and len(data) > 0:
                    files = data[0].get("files", [])
                    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
                    if primary:
                        return primary["url"]
        except Exception as e:
            print(f"  [modrinth] Error fetching {pack_id} for {mc_version}: {e}")

    return None


async def get_latest_version_url(client: httpx.AsyncClient, provider: str, pack_id: str, mc_version: str):
    """
    Fetch the download URL for a pack. Tries the exact MC version first,
    then falls back to latest version.
    """
    print(f"  Resolving {provider}/{pack_id} for MC {mc_version}...")
    url = await _fetch_pack_url(client, pack_id, provider, mc_version)
    if url:
        print(f"    -> Found for {mc_version}")
        return url

    # Fallback: try without version filter (get latest release)
    if provider == 'modrinth':
        try:
            res = await client.get(
                f"https://api.modrinth.com/v2/project/{pack_id}/version",
            )
            if res.status_code == 200:
                data = res.json()
                if data and len(data) > 0:
                    files = data[0].get("files", [])
                    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
                    if primary:
                        print(f"    -> Using latest available version (no version filter)")
                        return primary["url"]
        except Exception as e:
            print(f"    -> Fallback failed: {e}")

    return None


async def download_file(
    client: httpx.AsyncClient,
    url: str,
    dest_path: str,
    *,
    max_bytes: Optional[int] = None,
    deadline_seconds: Optional[float] = None,
    raise_on_limit: bool = False,
):
    """Download a resource pack file with a transfer budget and cleanup on failure (#222)."""
    print(f"  Downloading {url}...")
    effective_max = content_limits.MAX_RESOURCE_PACK_DOWNLOAD_BYTES if max_bytes is None else max_bytes
    effective_deadline = content_limits.DEFAULT_DOWNLOAD_DEADLINE if deadline_seconds is None else deadline_seconds
    try:
        size = await content_limits.stream_download_to_file(
            client,
            url,
            dest_path,
            max_bytes=effective_max,
            deadline_seconds=effective_deadline,
            follow_redirects=True,
            label="Resource pack download",
        )
        print(f"    -> Saved ({size} bytes)")
        return True
    except content_limits.ContentLimitError as e:
        print(f"    -> FAILED ({e})")
        if raise_on_limit:
            raise
        return False


def _inside(root: str, rel_path: str) -> Optional[str]:
    """root/rel_path, or None when the path would land outside root (zip slip)."""
    return content_limits.safe_extract_target(root, rel_path)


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
                        infos = zip_ref.infolist()
                        for info in infos:
                            shared_budget.count_member(info)
                            if content_limits.is_zip_symlink(info):
                                raise content_limits.ContentLimitError(
                                    f"Resource pack '{base_name}' contains a symbolic link ({info.filename}).",
                                    status_code=400,
                                )

                        # Detect nested folder structure (common in some downloads)
                        assets_root = ""
                        for info in infos:
                            name = info.filename
                            if "assets/" in name and not name.startswith("assets/"):
                                assets_root = name.split("assets/")[0]
                                break

                        if assets_root:
                            print(f"    -> Unpacking nested '{assets_root}' from {base_name}")
                            for member in infos:
                                if member.filename.startswith(assets_root):
                                    rel_path = member.filename[len(assets_root):]
                                    if not rel_path:
                                        continue
                                    target = _inside(temp_dir, rel_path)
                                    if target is None:
                                        print(f"    -> Skipping unsafe path {member.filename!r} in {base_name}")
                                        continue
                                    if member.is_dir():
                                        os.makedirs(target, exist_ok=True)
                                    else:
                                        content_limits.extract_zip_member(zip_ref, member, target, shared_budget)
                                elif any(member.filename.endswith(x) for x in ["pack.mcmeta", "pack.png"]):
                                    target = _inside(temp_dir, os.path.basename(member.filename))
                                    if target is not None and not member.is_dir():
                                        content_limits.extract_zip_member(zip_ref, member, target, shared_budget)
                        else:
                            print(f"    -> Unpacking root assets from {base_name}")
                            for member in infos:
                                target = _inside(temp_dir, member.filename)
                                if target is None:
                                    print(f"    -> Skipping unsafe path {member.filename!r} in {base_name}")
                                    continue
                                if member.is_dir():
                                    os.makedirs(target, exist_ok=True)
                                else:
                                    content_limits.extract_zip_member(zip_ref, member, target, shared_budget)
                except content_limits.ContentLimitError:
                    raise
                except Exception as e:
                    print(f"    -> Error unpacking {path}: {e}")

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
