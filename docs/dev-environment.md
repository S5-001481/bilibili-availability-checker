# Development Environment

## Canonical Location

Ubuntu / WSL path:

```bash
/home/zhang/projects/bilibili-availability-checker
```

Windows UNC view:

```text
\\wsl$\Ubuntu-24.04\home\zhang\projects\bilibili-availability-checker
```

Use the WSL path for development commands.

## Current State

- Runtime target: WSL Ubuntu.
- Shell used by Codex app: PowerShell launching WSL commands.
- Python: project-local `.venv` exists.
- `.venv` Python version checked on 2026-06-29: Python 3.12.3.
- This directory was not a Git repository when the initial implementation was created.
- Git repository initialized on 2026-07-02 with main as the initial branch.
- GitHub remote created on 2026-07-02: https://github.com/S5-001481/bilibili-availability-checker
- Playwright Python package and Chromium were installed on 2026-06-29.
- Playwright browsers are installed inside the project `.venv` using `PLAYWRIGHT_BROWSERS_PATH=0`.
- `python -m playwright install-deps chromium` was run on Ubuntu to install Chromium system libraries.

## Setup

Ubuntu / WSL:

```bash
cd /home/zhang/projects/bilibili-availability-checker
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
PLAYWRIGHT_BROWSERS_PATH=0 python -m playwright install chromium
```

Do not install packages into system Python and do not use Windows `node_modules` or Windows project copies for this project.
