#!/usr/bin/env python3
import argparse
import asyncio
import csv
import os
import random
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")

try:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright
except ImportError:
    PlaywrightTimeoutError = TimeoutError
    async_playwright = None


OUTPUT_FIELDS = ["title", "url", "status", "evidence", "checked_at"]

PLAYER_SELECTORS = [
    "#bilibili-player",
    ".bpx-player-container",
    ".bpx-player-primary-area",
    ".bpx-player-video-area",
    ".bilibili-player-video",
    ".player-wrap",
    ".player-module",
    "video",
]

GEO_BLOCK_PHRASES = [
    "所在地区无法观看",
    "地区无法观看",
    "该地区不可观看",
    "区域限制",
    "地区限制",
    "版权限制",
    "因版权原因",
    "由于版权",
    "应版权方要求",
    "仅限中国大陆地区",
]

VIP_PHRASES = [
    "大会员专享",
    "会员专享",
    "开通大会员",
    "需要大会员",
    "成为大会员",
    "大会员抢先看",
    "会员抢先看",
    "试看结束",
]

LOGIN_PHRASES = [
    "请先登录",
    "请登录后",
    "登录后观看",
    "登录即可观看",
    "需要登录",
]

NOT_FOUND_PHRASES = [
    "视频不见了",
    "稿件不存在",
    "稿件已删除",
    "页面不存在",
    "内容不存在",
    "无法找到该页面",
    "404 Not Found",
]

CAPTCHA_PHRASES = [
    "验证码",
    "安全验证",
    "请完成验证",
    "滑动验证",
]

BLOCKED_MEDIA_URL_PARTS = [
    ".m4s",
    ".mp4",
    ".flv",
    ".m3u8",
]


@dataclass
class LinkItem:
    url: str
    row_number: int


@dataclass
class CheckResult:
    title: str
    url: str
    status: str
    evidence: str
    checked_at: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check whether Bilibili pages appear playable from the current network."
    )
    parser.add_argument("--input", default="bilibili_links.csv", help="Input CSV path.")
    parser.add_argument("--output", default="results.csv", help="Output CSV path.")
    parser.add_argument(
        "--user-data-dir",
        default="user_data",
        help="Local Playwright profile directory used to keep login state.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without showing the browser. Do this only after login state is saved.",
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="Open Bilibili home first and wait for manual login before checking links.",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=45000,
        help="Navigation timeout per page.",
    )
    return parser.parse_args()


def read_links(input_path: Path) -> list[LinkItem]:
    if not input_path.exists():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")

    with input_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames:
            raise ValueError("Input CSV has no header row.")

        field_map = {field.strip().lower(): field for field in reader.fieldnames if field}
        url_field = field_map.get("url")
        if not url_field:
            raise ValueError("Input CSV must include a url column.")

        links: list[LinkItem] = []
        for row_number, row in enumerate(reader, start=2):
            url = (row.get(url_field) or "").strip()
            if url:
                links.append(LinkItem(url=url, row_number=row_number))
        return links


def checked_at() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compact_text(text: str, limit: int = 5000) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def find_phrase(text: str, phrases: list[str]) -> str | None:
    for phrase in phrases:
        if phrase in text:
            return phrase
    return None


def short_evidence(text: str, limit: int = 180) -> str:
    text = compact_text(text, limit=limit + 20)
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


async def block_media(route) -> None:
    request = route.request
    url = request.url.lower()
    if request.resource_type == "media" or any(part in url for part in BLOCKED_MEDIA_URL_PARTS):
        await route.abort()
        return
    await route.continue_()


async def safe_title(page) -> str:
    try:
        return short_evidence(await page.title(), limit=120)
    except Exception:
        return ""


async def visible_body_text(page) -> str:
    try:
        return compact_text(await page.locator("body").inner_text(timeout=5000))
    except Exception:
        return ""


async def first_visible_selector(page) -> str | None:
    for selector in PLAYER_SELECTORS:
        locator = page.locator(selector).first
        try:
            if await locator.is_visible(timeout=1200):
                return selector
        except Exception:
            continue
    return None


async def classify_page(page, response) -> tuple[str, str]:
    text = await visible_body_text(page)

    if response and response.status in {404, 410}:
        return "not_found", f"HTTP {response.status}"

    phrase = find_phrase(text, NOT_FOUND_PHRASES)
    if phrase:
        return "not_found", f"matched page text: {phrase}"

    phrase = find_phrase(text, GEO_BLOCK_PHRASES)
    if phrase:
        return "geo_blocked", f"matched page text: {phrase}"

    phrase = find_phrase(text, VIP_PHRASES)
    if phrase:
        return "vip_required", f"matched page text: {phrase}"

    phrase = find_phrase(text, LOGIN_PHRASES)
    if phrase:
        return "login_required", f"matched page text: {phrase}"

    phrase = find_phrase(text, CAPTCHA_PHRASES)
    if phrase:
        return "unknown", f"verification prompt detected: {phrase}; not handled"

    selector = await first_visible_selector(page)
    if selector:
        return "can_play", f"player area visible via selector {selector}; media requests blocked"

    return "unknown", "no known restriction text or player area detected"


async def check_url(context, item: LinkItem, timeout_ms: int) -> CheckResult:
    page = await context.new_page()
    page.set_default_timeout(timeout_ms)
    await page.set_viewport_size({"width": 1365, "height": 768})

    try:
        response = await page.goto(item.url, wait_until="domcontentloaded", timeout=timeout_ms)
        await page.wait_for_timeout(3500)
        status, evidence = await classify_page(page, response)
        title = await safe_title(page)
    except PlaywrightTimeoutError:
        title = await safe_title(page)
        status = "unknown"
        evidence = "navigation timed out"
    except Exception as exc:
        title = await safe_title(page)
        status = "unknown"
        evidence = short_evidence(f"{type(exc).__name__}: {exc}", limit=180)
    finally:
        await page.close()

    return CheckResult(
        title=title,
        url=item.url,
        status=status,
        evidence=evidence,
        checked_at=checked_at(),
    )


def should_wait_for_login(profile_was_empty: bool, force_login: bool, headless: bool) -> bool:
    if headless:
        return False
    if force_login:
        return True
    return profile_was_empty


async def maybe_wait_for_manual_login(
    context, args: argparse.Namespace, profile_was_empty: bool
) -> None:
    if not should_wait_for_login(profile_was_empty, args.login, args.headless):
        return

    page = context.pages[0] if context.pages else await context.new_page()
    page.set_default_timeout(args.timeout_ms)
    await page.goto("https://www.bilibili.com/", wait_until="domcontentloaded", timeout=args.timeout_ms)
    print("已打开 B站首页。请在浏览器中手动登录；完成后回到终端按 Enter 继续。")
    print("如果不想登录，也可以直接按 Enter，脚本会继续用当前状态检测。")
    await asyncio.to_thread(input, "登录完成后按 Enter：")
    # Keep the login page open. In visible persistent Chromium, closing the only
    # page can close the whole browser window before the later checks run.


async def run() -> int:
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    user_data_dir = Path(args.user_data_dir)
    profile_was_empty = not user_data_dir.exists() or not any(user_data_dir.iterdir())

    links = read_links(input_path)
    if not links:
        with output_path.open("w", encoding="utf-8", newline="") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=OUTPUT_FIELDS)
            writer.writeheader()
        print(f"未找到可检测链接，已写出空结果文件：{output_path}")
        return 0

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
            await maybe_wait_for_manual_login(context, args, profile_was_empty)

            with output_path.open("w", encoding="utf-8", newline="") as output_file:
                writer = csv.DictWriter(output_file, fieldnames=OUTPUT_FIELDS)
                writer.writeheader()

                for index, item in enumerate(links, start=1):
                    result = await check_url(context, item, args.timeout_ms)
                    writer.writerow(result.__dict__)
                    output_file.flush()
                    print(f"[{index}/{len(links)}] row {item.row_number}: {result.status}")

                    if index < len(links):
                        delay = random.uniform(2, 5)
                        await asyncio.sleep(delay)
        finally:
            await context.close()

    print(f"检测完成，结果已写入：{output_path}")
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(run()))


if __name__ == "__main__":
    main()
