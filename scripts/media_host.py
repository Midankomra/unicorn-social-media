#!/usr/bin/env python3
"""Upload local images and videos to public HTTPS hosting for Instagram Graph API.

Supports two providers:
  1. github (default when MEDIA_HOST=github or GITHUB_MEDIA_REPO is set):
       Uses the connected `gh` CLI to push media files to a public GitHub repo
       and returns the raw.githubusercontent.com HTTPS URL. Free & zero setup!
       Env: GITHUB_MEDIA_REPO=owner/repo, GITHUB_MEDIA_BRANCH=main
  2. cloudinary:
       Uploads images or videos via Cloudinary (unsigned preset or signed API).
       Env: CLOUDINARY_CLOUD_NAME + CLOUDINARY_UPLOAD_PRESET (or API_KEY/SECRET)

Usage:
  python3 scripts/media_host.py assets/unicorn_avatar.jpg
  python3 scripts/media_host.py assets/instagram_reel_cover.jpg --provider github
  python3 scripts/media_host.py assets/post_001.mp4 --provider cloudinary --dry-run
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import mimetypes
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent


def load_env_if_present() -> None:
    for env_path in (ROOT_DIR / ".env", Path.home() / ".env"):
        if not env_path.exists():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _resolve_path(local_path: str | Path) -> Path:
    path = Path(local_path)
    if not path.is_absolute():
        candidate = ROOT_DIR / path
        if candidate.exists():
            path = candidate
    if not path.exists():
        raise FileNotFoundError(f"Media file not found: {path}")
    return path


def _detect_resource_type(file_path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(file_path))
    if mime and mime.startswith("video/"):
        return "video"
    if file_path.suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"}:
        return "video"
    return "image"


def _build_multipart(fields: dict[str, str], file_field: str, file_path: Path) -> tuple[bytes, str]:
    boundary = f"----SocialHub{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        chunks.append(f"{value}\r\n".encode("utf-8"))

    mime_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
    chunks.append(f"--{boundary}\r\n".encode("utf-8"))
    chunks.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{file_path.name}"\r\n'.encode("utf-8")
    )
    chunks.append(f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8"))
    chunks.append(file_path.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _sign_params(params: dict[str, str], api_secret: str) -> str:
    serialized = "&".join(f"{k}={params[k]}" for k in sorted(params))
    return hashlib.sha1(f"{serialized}{api_secret}".encode("utf-8")).hexdigest()


def upload_to_github(
    local_path: str | Path,
    *,
    folder: str = "assets",
    dry_run: bool = False,
) -> dict[str, Any]:
    path = _resolve_path(local_path)
    repo = os.getenv("GITHUB_MEDIA_REPO", "").strip()
    branch = os.getenv("GITHUB_MEDIA_BRANCH", "main").strip() or "main"
    if not repo:
        raise RuntimeError("Missing GITHUB_MEDIA_REPO (e.g., Midankomra/unicorn-social-media).")

    remote_path = f"{folder.strip('/')}/{path.name}" if folder.strip("/") else path.name
    raw_url = f"https://raw.githubusercontent.com/{repo}/{branch}/{remote_path}"
    resource_type = _detect_resource_type(path)

    if dry_run:
        return {
            "mode": "dry_run",
            "provider": "github",
            "repo": repo,
            "branch": branch,
            "remote_path": remote_path,
            "secure_url": raw_url,
            "resource_type": resource_type,
            "size_bytes": path.stat().st_size,
        }

    # Check if file already exists so we can pass its SHA for updates.
    existing_sha: str | None = None
    check = subprocess.run(
        ["gh", "api", f"repos/{repo}/contents/{remote_path}?ref={branch}", "--jq", ".sha"],
        capture_output=True,
        text=True,
        check=False,
    )
    if check.returncode == 0 and check.stdout.strip() and not check.stdout.strip().startswith("{"):
        existing_sha = check.stdout.strip()

    payload: dict[str, Any] = {
        "message": f"Upload {path.name}",
        "branch": branch,
        "content": base64.b64encode(path.read_bytes()).decode("ascii"),
    }
    if existing_sha:
        payload["sha"] = existing_sha

    put = subprocess.run(
        ["gh", "api", "-X", "PUT", f"repos/{repo}/contents/{remote_path}", "--input", "-", "--jq", ".content.download_url"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    if put.returncode != 0:
        raise RuntimeError(f"GitHub upload failed: {put.stderr.strip() or put.stdout.strip()}")

    download_url = put.stdout.strip() or raw_url
    return {
        "provider": "github",
        "repo": repo,
        "remote_path": remote_path,
        "secure_url": download_url,
        "resource_type": resource_type,
        "bytes": path.stat().st_size,
    }


def upload_to_cloudinary(
    local_path: str | Path,
    *,
    folder: str = "unicorn876999",
    dry_run: bool = False,
) -> dict[str, Any]:
    path = _resolve_path(local_path)
    resource_type = _detect_resource_type(path)
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    upload_preset = os.getenv("CLOUDINARY_UPLOAD_PRESET", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    mode = "unsigned" if upload_preset else ("signed" if (api_key and api_secret) else "unconfigured")

    if dry_run:
        return {
            "mode": "dry_run",
            "provider": "cloudinary",
            "auth_mode": mode,
            "endpoint": f"https://api.cloudinary.com/v1_1/{cloud_name or '<CLOUD_NAME>'}/{resource_type}/upload",
            "file": str(path),
            "size_bytes": path.stat().st_size,
            "resource_type": resource_type,
            "folder": folder,
        }

    if not cloud_name:
        raise RuntimeError("Missing CLOUDINARY_CLOUD_NAME. Add it in Settings > Environments (or .env).")

    fields: dict[str, str] = {"folder": folder}
    if upload_preset:
        fields["upload_preset"] = upload_preset
    elif api_key and api_secret:
        sign_fields = {"folder": folder, "timestamp": str(int(time.time()))}
        fields.update(sign_fields)
        fields["api_key"] = api_key
        fields["signature"] = _sign_params(sign_fields, api_secret)
    else:
        raise RuntimeError(
            "Set either CLOUDINARY_UPLOAD_PRESET (unsigned, recommended) or "
            "both CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET (signed)."
        )

    url = f"https://api.cloudinary.com/v1_1/{cloud_name}/{resource_type}/upload"
    body, content_type = _build_multipart(fields, "file", path)
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": content_type, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Cloudinary upload failed ({exc.code}): {detail[:400]}") from exc

    return {
        "provider": "cloudinary",
        "secure_url": data.get("secure_url"),
        "public_id": data.get("public_id"),
        "resource_type": data.get("resource_type"),
        "bytes": data.get("bytes"),
        "format": data.get("format"),
    }


def upload_media(
    local_path: str | Path,
    *,
    provider: str | None = None,
    folder: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    chosen = (provider or os.getenv("MEDIA_HOST", "")).strip().lower()
    if not chosen:
        chosen = "github" if os.getenv("GITHUB_MEDIA_REPO", "").strip() else "cloudinary"

    if chosen == "github":
        return upload_to_github(local_path, folder=folder or "assets", dry_run=dry_run)
    if chosen == "cloudinary":
        return upload_to_cloudinary(local_path, folder=folder or "unicorn876999", dry_run=dry_run)
    raise ValueError(f"Unknown media host provider: {chosen}")


def main() -> int:
    load_env_if_present()
    parser = argparse.ArgumentParser(description="Upload media to public HTTPS hosting for Instagram")
    parser.add_argument("file", help="Path to local image or video file")
    parser.add_argument("--provider", choices=["github", "cloudinary"], help="Override MEDIA_HOST")
    parser.add_argument("--folder", help="Target folder path in repo/bucket")
    parser.add_argument("--dry-run", action="store_true", help="Preview upload without sending data")
    args = parser.parse_args()
    try:
        result = upload_media(args.file, provider=args.provider, folder=args.folder, dry_run=args.dry_run)
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
