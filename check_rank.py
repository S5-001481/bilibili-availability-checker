#!/usr/bin/env python3
import argparse
import asyncio
import csv
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

from check_bilibili import (
    LinkItem,
    async_playwright,
    block_media,
    check_url,
    maybe_wait_for_manual_login,
    short_evidence,
)


DEFAULT_RANK_URL = "https://www.bilibili.com/v/popular/rank/tv?from_spmid=666.8.hotlist.more"
OUTPUT_FIELDS = ["rank", "title", "url", "status", "evidence", "checked_at"]
TARGET_CLOSED_TEXT = "Target page, context or browser has been closed"


@dataclass
class RankedVideo:
    rank: int
    title: str
    url: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check Bilibili TV ranking videos from the current network and login state."
    )
    parser.add_argument("--rank-url", default=DEFAULT_RANK_URL, help="Bilibili ranking page URL.")
    parser.add_argument("--output", default="results.csv", help="Output CSV path.")
    parser.add_argument(
        "--user-data-dir",
        default="user_data",
        help="Local Playwright profile directory used to keep login state.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without showing the browser. Use after login state is saved.",
    )
    parser.add_argument(
        "--no-login-prompt",
        action="store_true",
        help="Skip the manual login pause in visible browser mode.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Maximum videos to check; 0 means all found.")
    parser.add_argument("--timeout-ms", type=int, default=45000, help="Navigation timeout per page.")
    return parser.parse_args()


def normalize_video_url(url: str) -> str | None:
    if not url:
        return None
    absolute = urljoin("https://www.bilibili.com", url)
    parsed = urlparse(absolute)
    if "bilibili.com" not in parsed.netloc:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0] != "video":
        return None
    video_id = parts[1]
    if not (video_id.startswith("BV") or video_id.startswith("av")):
        return None
    return f"https://www.bilibili.com/video/{video_id}"


def clean_title(title: str) -> str:
    return " ".join((title or "").split())


def unique_videos(raw_items: list[dict], limit: int) -> list[RankedVideo]:
    videos: list[RankedVideo] = []
    seen: set[str] = set()
    for raw in raw_items:
        url = normalize_video_url(str(raw.get("url") or ""))
        if not url or url in seen:
            continue
        seen.add(url)
        title = clean_title(str(raw.get("title") or ""))
        videos.append(RankedVideo(rank=len(videos) + 1, title=title, url=url))
        if limit and len(videos) >= limit:
            break
    return videos


async def collect_from_rank_page(context, rank_url: str, timeout_ms: int, limit: int) -> list[RankedVideo]:
    page = await context.new_page()
    page.set_default_timeout(timeout_ms)
    await page.set_viewport_size({"width": 1365, "height": 900})
    try:
        await page.goto(rank_url, wait_until="domcontentloaded", timeout=timeout_ms)
        await page.wait_for_timeout(5000)
        for _ in range(3):
            await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
            await page.wait_for_timeout(1200)

        raw_items = await page.evaluate(
            """
            () => {
              const itemSelector = [
                '.rank-item',
                '[class*="rank-item"]',
                '[class*="rank"]',
                'li',
                '.video-card',
                '[class*="video-card"]'
              ].join(',');

              return Array.from(document.querySelectorAll('a[href]'))
                .map((anchor) => {
                  const href = anchor.href || anchor.getAttribute('href') || '';
                  if (!/[/]video[/](BV|av)/.test(href)) return null;

                  const item = anchor.closest(itemSelector);
                  const titleNode = item
                    ? item.querySelector('a.title, .title, [class*="title"]')
                    : null;
                  const title = [
                    anchor.getAttribute('title'),
                    titleNode ? titleNode.textContent : '',
                    anchor.textContent,
                    anchor.getAttribute('aria-label')
                  ].find((value) => value && value.trim());

                  return { title: title || '', url: href };
                })
                .filter(Boolean);
            }
            """
        )
        return unique_videos(raw_items, limit)
    finally:
        await page.close()


def api_items_from_payload(payload) -> list[dict]:
    if isinstance(payload, dict):
        data = payload.get("data", payload)
        if isinstance(data, dict):
            for key in ("list", "items", "result"):
                value = data.get(key)
                if isinstance(value, list):
                    return value
        if isinstance(data, list):
            return data
    return []


def raw_item_from_api(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    title = clean_title(str(item.get("title") or item.get("name") or ""))
    bvid = item.get("bvid") or item.get("bvid_str")
    aid = item.get("aid") or item.get("id")
    url = item.get("url") or item.get("short_link") or item.get("short_link_v2") or ""
    if not url:
        if bvid:
            url = f"https://www.bilibili.com/video/{bvid}"
        elif aid:
            url = f"https://www.bilibili.com/video/av{aid}"
    if not url:
        return None
    return {"title": title, "url": url}


async def collect_from_rank_api(context, limit: int) -> list[RankedVideo]:
    endpoints = [
        "https://api.bilibili.com/x/web-interface/ranking/v2?rid=11&type=all",
        "https://api.bilibili.com/x/web-interface/ranking/region?rid=11&day=3",
        "https://api.bilibili.com/x/web-interface/ranking?rid=11&day=3",
    ]

    for endpoint in endpoints:
        try:
            response = await context.request.get(
                endpoint,
                headers={
                    "Referer": DEFAULT_RANK_URL,
                    "Origin": "https://www.bilibili.com",
                },
                timeout=20000,
            )
            if not response.ok:
                continue
            payload = await response.json()
        except Exception:
            continue

        raw_items = [raw_item_from_api(item) for item in api_items_from_payload(payload)]
        videos = unique_videos([item for item in raw_items if item], limit)
        if videos:
            return videos
    return []


async def collect_ranked_videos(context, args: argparse.Namespace) -> list[RankedVideo]:
    videos = await collect_from_rank_page(context, args.rank_url, args.timeout_ms, args.limit)
    if videos:
        print(f"Collected {len(videos)} candidate videos from the ranking page.")
        return videos

    print("No candidates found on the page; trying Bilibili ranking API for rid=11.")
    videos = await collect_from_rank_api(context, args.limit)
    if videos:
        print(f"Collected {len(videos)} candidate videos from the ranking API.")
    return videos


def browser_was_closed(exc: Exception) -> bool:
    return TARGET_CLOSED_TEXT in str(exc)


async def close_context_quietly(context) -> None:
    try:
        await context.close()
    except Exception as exc:
        if not browser_was_closed(exc):
            raise


async def run() -> int:
    args = parse_args()
    args.login = not args.no_login_prompt
    output_path = Path(args.output)
    user_data_dir = Path(args.user_data_dir)
    profile_was_empty = not user_data_dir.exists() or not any(user_data_dir.iterdir())

    if async_playwright is None:
        print("Playwright is not installed. Run: python -m pip install -r requirements.txt", file=sys.stderr)
        return 2

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=args.headless,
            locale="ja-JP",
            timezone_id="Asia/Tokyo",
        )
        await context.route("**/*", block_media)

        try:
            if args.headless and not args.no_login_prompt:
                print("Headless mode will not pause for manual login; make sure user_data/ is already logged in.")
            await maybe_wait_for_manual_login(context, args, profile_was_empty)

            videos = await collect_ranked_videos(context, args)
            if not videos:
                print("No candidate videos found; cannot continue.", file=sys.stderr)
                return 1

            with output_path.open("w", encoding="utf-8", newline="") as output_file:
                writer = csv.DictWriter(output_file, fieldnames=OUTPUT_FIELDS)
                writer.writeheader()

                for index, video in enumerate(videos, start=1):
                    result = await check_url(context, LinkItem(url=video.url, row_number=video.rank), args.timeout_ms)
                    writer.writerow(
                        {
                            "rank": video.rank,
                            "title": video.title or result.title,
                            "url": video.url,
                            "status": result.status,
                            "evidence": short_evidence(result.evidence),
                            "checked_at": result.checked_at,
                        }
                    )
                    output_file.flush()
                    print(f"[{index}/{len(videos)}] rank {video.rank}: {result.status}")

                    if index < len(videos):
                        await asyncio.sleep(random.uniform(2, 5))
        except Exception as exc:
            if browser_was_closed(exc):
                print(
                    "Browser was closed before the check finished. "
                    "Please rerun the script, keep the browser open after login, then press Enter in the terminal.",
                    file=sys.stderr,
                )
                return 1
            raise
        finally:
            await close_context_quietly(context)

    print(f"Done. Results written to: {output_path}")
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(run()))


if __name__ == "__main__":
    main()
