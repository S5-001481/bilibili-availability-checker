# Bilibili Availability Checker

Minimal Python + Playwright tools for checking whether Bilibili videos appear playable from the current network and local Bilibili login state.

This project only performs normal access checks:

- No region bypass
- No VIP bypass
- No proxy or VPN
- No captcha handling
- No video downloading

Media resource requests are blocked. The result is based on the video page, player area visibility, and visible restriction messages.

## Install

Ubuntu / WSL:

```bash
cd /home/zhang/projects/bilibili-availability-checker
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH=0 python -m playwright install chromium
python -m playwright install-deps chromium
```

If `.venv` already exists, start from `source .venv/bin/activate`.

## Login

The first visible run opens Bilibili and waits for manual login. After login, do not close the browser window. Return to the terminal and press Enter.

Login state is stored locally in `user_data/`. Do not commit it; `.gitignore` excludes it.

## Check TV Ranking

Ubuntu / WSL:

```bash
source .venv/bin/activate
python check_rank.py
```

Default ranking page:

```text
https://www.bilibili.com/v/popular/rank/tv?from_spmid=666.8.hotlist.more
```

After login state is saved, headless mode is available:

```bash
python check_rank.py --headless
```

Check only the first 10 candidates:

```bash
python check_rank.py --limit 10
```

Skip the manual login pause:

```bash
python check_rank.py --no-login-prompt
```

## Results

Results are written to `results.csv`:

- `rank`
- `title`
- `url`
- `status`
- `evidence`
- `checked_at`

Statuses:

- `can_play`: video page opens and the player area appears or starts loading
- `geo_blocked`: region or copyright restriction text appears
- `vip_required`: VIP is required and the current account cannot play it
- `login_required`: login is required
- `not_found`: page is gone or does not exist
- `unknown`: cannot determine

The checker runs sequentially, never concurrently, and sleeps 2-5 seconds between videos.

## CSV Link Check

The older CSV checker is still available:

```bash
python check_bilibili.py --input bilibili_links.csv --output results.csv
```
