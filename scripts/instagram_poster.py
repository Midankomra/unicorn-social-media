#!/usr/bin/env python3
"""Official Meta Instagram Graph API publisher and insights fetcher.

Supports:
- Single image posts
- Reels (with container polling)
- Carousels (2-10 items)
- Account insights lookup
- Safe --dry-run mode (no credentials or network calls required)

Note: The Instagram Graph API requires publicly reachable HTTPS URLs for
image_url and video_url (it does not accept direct local file uploads).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urljoin


def load_env_if_available() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv()
        return
    except ImportError:
        pass
    for env_path in (Path(__file__).resolve().parent.parent / ".env", Path.home() / ".env"):
        if not env_path.exists():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def get_token_and_version() -> tuple[str, str]:
    access_token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    api_version = os.getenv("IG_API_VERSION", "v27.0").strip() or "v27.0"
    if not access_token:
        raise RuntimeError(
            "Missing IG_ACCESS_TOKEN. Save it via the credential prompt or .env."
        )
    return access_token, api_version


def get_config() -> tuple[str, str, str]:
    ig_user_id = os.getenv("IG_USER_ID", "").strip()
    access_token, api_version = get_token_and_version()
    if not ig_user_id:
        raise RuntimeError(
            "Missing IG_USER_ID. Run with --discover to fetch it from /me/assigned_instagram_accounts."
        )
    return ig_user_id, access_token, api_version


def resolve_media_url(path_or_url: str, *, upload_local: bool = False, dry_run: bool = False) -> str:
    value = path_or_url.strip()
    if value.startswith("https://") or value.startswith("http://"):
        return value
    if upload_local:
        import media_host  # type: ignore

        uploaded = media_host.upload_media(value, dry_run=dry_run)
        if dry_run:
            provider = uploaded.get("provider", "host").upper()
            return f"<{provider}:{uploaded['resource_type']}>/{Path(value).name}"
        secure_url = str(uploaded.get("secure_url") or "")
        if not secure_url:
            raise RuntimeError(f"Media upload returned no secure_url for {value}")
        return secure_url
    base = os.getenv("PUBLIC_MEDIA_BASE_URL", "").strip()
    if not base:
        return f"<PUBLIC_MEDIA_BASE_URL>/{value.lstrip('/')}"
    return urljoin(base.rstrip("/") + "/", value.lstrip("/"))


def _api_request(
    method: str,
    url: str,
    *,
    access_token: str | None = None,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if params:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urllib.parse.urlencode(params)}"
    body_bytes = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    headers = {"Accept": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    if body_bytes is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body_bytes, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(raw)
            raise RuntimeError(f"Instagram API error ({exc.code}): {json.dumps(err_json, indent=2)}") from exc
        except ValueError:
            raise RuntimeError(f"Instagram API error ({exc.code}): {raw[:300]}") from exc
    if "error" in parsed:
        raise RuntimeError(f"Instagram API error: {json.dumps(parsed, indent=2)}")
    return parsed


def _wait_for_container(
    container_id: str,
    access_token: str,
    api_version: str,
    poll_interval: int = 5,
    timeout_seconds: int = 300,
) -> None:
    status_url = f"https://graph.facebook.com/{api_version}/{container_id}"
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        data = _api_request(
            "GET",
            status_url,
            access_token=access_token,
            params={"fields": "status_code,status"},
        )
        code = data.get("status_code")
        if code == "FINISHED":
            return
        if code in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Instagram media container failed: {json.dumps(data)}")
        time.sleep(poll_interval)
    raise TimeoutError(f"Timed out waiting for Instagram container {container_id} to finish processing.")


def publish_media(
    *,
    media_type: str,
    media_urls: list[str],
    caption: str,
    cover_url: str | None = None,
    upload_local: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Create and publish an image, reel, or carousel via Instagram Graph API."""
    resolved_urls = [
        resolve_media_url(u, upload_local=upload_local, dry_run=dry_run)
        for u in media_urls
        if u.strip()
    ]
    if not resolved_urls:
        raise ValueError("At least one media URL or path is required.")
    if media_type == "carousel" and not (2 <= len(resolved_urls) <= 10):
        raise ValueError("Carousels require between 2 and 10 media items.")

    resolved_cover = (
        resolve_media_url(cover_url, upload_local=upload_local, dry_run=dry_run)
        if cover_url
        else None
    )

    if dry_run:
        payload: dict[str, Any] = {
            "mode": "dry_run",
            "platform": "instagram",
            "media_type": media_type,
            "media_urls": resolved_urls,
            "cover_url": resolved_cover,
            "caption": caption,
        }
        print(json.dumps(payload, indent=2))
        return payload

    ig_user_id, access_token, api_version = get_config()
    base = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    if media_type == "image":
        container = _api_request(
            "POST",
            f"{base}/media",
            access_token=access_token,
            data={
                "image_url": resolved_urls[0],
                "caption": caption,
            },
        )
        creation_id = container["id"]

    elif media_type == "reel":
        form: dict[str, str] = {
            "media_type": "REELS",
            "video_url": resolved_urls[0],
            "caption": caption,
            "share_to_feed": "true",
        }
        if resolved_cover:
            form["cover_url"] = resolved_cover
        container = _api_request("POST", f"{base}/media", access_token=access_token, data=form)
        creation_id = container["id"]
        _wait_for_container(creation_id, access_token, api_version)

    elif media_type == "carousel":
        child_ids: list[str] = []
        for url in resolved_urls:
            is_video = url.lower().split("?")[0].endswith((".mp4", ".mov"))
            child_data: dict[str, str] = {
                "is_carousel_item": "true",
            }
            if is_video:
                child_data["media_type"] = "VIDEO"
                child_data["video_url"] = url
            else:
                child_data["image_url"] = url
            child = _api_request("POST", f"{base}/media", access_token=access_token, data=child_data)
            child_id = child["id"]
            if is_video:
                _wait_for_container(child_id, access_token, api_version)
            child_ids.append(child_id)

        container = _api_request(
            "POST",
            f"{base}/media",
            access_token=access_token,
            data={
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
            },
        )
        creation_id = container["id"]
    else:
        raise ValueError(f"Unsupported Instagram media type: {media_type}")

    published = _api_request(
        "POST",
        f"{base}/media_publish",
        access_token=access_token,
        data={"creation_id": creation_id},
    )
    return {"creation_id": creation_id, "published_id": published.get("id")}


def discover_accounts(dry_run: bool = False) -> dict[str, Any]:
    """List Instagram professional accounts accessible to the current token."""
    if dry_run:
        payload = {
            "mode": "dry_run",
            "platform": "instagram",
            "action": "discover",
            "endpoints": ["/me/assigned_instagram_accounts", "/me/accounts"],
        }
        print(json.dumps(payload, indent=2))
        return payload

    access_token, api_version = get_token_and_version()
    base = f"https://graph.facebook.com/{api_version}"
    assigned = _api_request(
        "GET",
        f"{base}/me/assigned_instagram_accounts",
        access_token=access_token,
        params={"fields": "id,username,name"},
    )
    if assigned.get("data"):
        return assigned

    pages = _api_request(
        "GET",
        f"{base}/me/accounts",
        access_token=access_token,
        params={"fields": "id,name,instagram_business_account{id,username,name,followers_count,media_count}"},
    )
    accounts = [
        {**page["instagram_business_account"], "page_id": page["id"], "page_name": page.get("name")}
        for page in pages.get("data", [])
        if page.get("instagram_business_account")
    ]
    return {"data": accounts}


def fetch_insights(period: str = "day", dry_run: bool = False) -> dict[str, Any]:
    if dry_run:
        payload = {
            "mode": "dry_run",
            "platform": "instagram",
            "action": "insights",
            "metrics": ["reach", "profile_views", "accounts_engaged"],
            "period": period,
        }
        print(json.dumps(payload, indent=2))
        return payload

    ig_user_id, access_token, api_version = get_config()
    url = f"https://graph.facebook.com/{api_version}/{ig_user_id}/insights"
    return _api_request(
        "GET",
        url,
        access_token=access_token,
        params={
            "metric": "reach,profile_views,accounts_engaged",
            "period": period,
        },
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Instagram Graph API publisher and insights CLI")
    parser.add_argument("--type", choices=["image", "reel", "carousel"], default="reel")
    parser.add_argument("--media", help="Media URL(s) or relative path(s), separated by ';'")
    parser.add_argument("--caption", default="")
    parser.add_argument("--cover", help="Optional cover image URL/path for Reels")
    parser.add_argument("--discover", action="store_true", help="List assigned IG account IDs (Unified Login)")
    parser.add_argument("--insights", action="store_true", help="Fetch account insights instead of posting")
    parser.add_argument("--period", default="day", choices=["day", "week", "days_28"])
    parser.add_argument("--upload-local", action="store_true", help="Auto-upload local media files via Cloudinary")
    parser.add_argument("--dry-run", action="store_true", help="Preview API payload without posting")
    return parser


def main() -> int:
    load_env_if_available()
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    args = build_parser().parse_args()
    try:
        if args.discover:
            result = discover_accounts(dry_run=args.dry_run)
        elif args.insights:
            result = fetch_insights(period=args.period, dry_run=args.dry_run)
        else:
            if not args.media:
                print("Error: --media is required unless --insights or --discover is set.", file=sys.stderr)
                return 2
            urls = [item.strip() for item in args.media.split(";") if item.strip()]
            result = publish_media(
                media_type=args.type,
                media_urls=urls,
                caption=args.caption,
                cover_url=args.cover,
                upload_local=args.upload_local,
                dry_run=args.dry_run,
            )
        if not args.dry_run:
            print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
