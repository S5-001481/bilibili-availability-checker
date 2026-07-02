# Codex Context

## Project

B站海外可看性筛选工具，用 Python + Playwright 检测当前日本网络环境下 B站链接是否显示播放器或限制提示。

## Scope

- 只做正常页面访问检测。
- 不绕过地区限制。
- 不破解大会员。
- 不使用代理。
- 不处理验证码。
- 不下载视频。

## Current Implementation

- `check_bilibili.py` 读取 `bilibili_links.csv` 的 `url` 列，串行打开每个链接。
- Playwright 使用本地持久化 profile：`user_data/`。
- 第一次运行或使用 `--login` 时，允许用户在浏览器中手动登录。
- 媒体资源请求会被阻断，避免下载视频内容。
- 检测结果写入 `results.csv`，字段包括 `title`、`url`、`status`、`evidence`、`checked_at`。
- 每个链接之间随机等待 2-5 秒，不并发请求。

## Next Useful Steps

- 安装依赖：`python -m pip install -r requirements.txt`。
- 安装 Chromium：`python -m playwright install chromium`。
- 准备本地 `bilibili_links.csv`。
- 运行 `python check_bilibili.py --login` 完成首次登录和检测。


## Ranking Tool

- `check_rank.py` opens the Bilibili TV ranking page and collects candidate video titles and links.
- If page extraction finds no video links, it falls back to Bilibili ranking metadata endpoints for `rid=11` candidates.
- Final availability is still checked by opening each video page in Playwright with the local `user_data/` login profile.
- Results are written to `results.csv` with `rank`, `title`, `url`, `status`, `evidence`, and `checked_at`.
- The checker is sequential and sleeps 2-5 seconds between videos.


## Browser close handling

- If the user closes the Playwright browser during the manual login pause, `check_rank.py` now exits with a clear message instead of raising `TargetClosedError` during cleanup.
- Users should keep the browser open after login and press Enter in the terminal to continue the ranking check.


## Login page lifecycle

- The manual login page is intentionally kept open after the user presses Enter.
- Closing the only visible page in Playwright persistent Chromium can close the whole browser window, so `maybe_wait_for_manual_login` no longer calls `page.close()`.
