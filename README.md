# TodoHarvest

![License](https://img.shields.io/badge/license-MIT-green) ![Python](https://img.shields.io/badge/python-3.8%2B-blue) ![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey)

> Collects every TODO, FIXME, HACK and XXX across many repos into one list.

TodoHarvest walks a root folder, finds the git repositories inside it, and gathers every `TODO`, `FIXME`, `HACK` and `XXX` comment into a single list. Each item has a file and line number. You can add the author and date from `git blame`.

## Overview

Point it at a folder that holds your projects. It skips folders you never want to search, such as `.git`, `node_modules`, `target` and `build`, and it skips binary files. You choose text, Markdown or JSON output, and you can filter by tag or by repo.

## Features

- Finds `TODO`, `FIXME`, `HACK` and `XXX` (upper case, whole word)
- Scans every git repo under one or more root folders, nested repos included
- Treats the root as one repo when it holds no repo inside
- Skips `.git`, `node_modules`, `target`, `build`, `dist`, virtualenvs and other build folders, binary files and files over 1 MB
- Shows `repo/path:line`, the tag and the comment text, plus an `(owner)` written like `TODO(sam)`
- `--blame` adds the author and date for each line from `git blame` (use it on repos you trust)
- Text, Markdown (checklist grouped by repo) or JSON output
- Filters by tag (`--tag`) and by repo name (`--repo`)
- Python standard library only

## Usage

```bash
python3 todoharvest.py ~/code                          # text list
python3 todoharvest.py ~/code -f markdown > todos.md   # Markdown checklist
python3 todoharvest.py ~/code -f json                  # JSON
python3 todoharvest.py ~/code --tag FIXME,HACK         # only these tags
python3 todoharvest.py ~/code --repo api --repo web    # repos whose name contains api or web
python3 todoharvest.py ~/code --blame                  # add author and date
python3 todoharvest.py ~/code --exclude vendor         # skip one more folder name
```

Example output:

```
api/src/db.py:42: [FIXME] close the connection on error  (Dana 2026-03-14)
web/app/page.tsx:7: [TODO] add loading state  (@sam)

2 items across 2 repos (1 TODO, 1 FIXME)
```

`--blame` runs `git blame` on `HEAD`, so it reads committed data only. It turns off hooks, fsmonitor, external diff tools, textconv, attribute filters and every network transport, so it never fetches. Partial clones, and repos whose `.git` is a link to another folder, get no blame. Lines that changed since `HEAD` show the author `uncommitted`, and untracked files show no author. It still reads the repo's own git data, so use it only on repos you trust.

Only regular files are scanned. Symlinks, pipes and devices are skipped. Control characters, bidi marks and zero-width characters in names and comment text are escaped before printing.

A tag counts when it is followed by a space, a colon, an owner in brackets or the end of the line, so placeholders such as `XXX-XXX-XXXX` or `"XXX",` are ignored. Any folder that holds a `pyvenv.cfg` (a Python virtualenv, whatever its name), `site-packages` and `.pnpm-store` are skipped too.

`todoharvest.py --version` prints the version. The script is executable, so `./todoharvest.py ~/code` works.

Exit codes: `0` on success (also when nothing is found), `1` when a root is not a folder, `2` for bad arguments, an unknown tag or `--max-size` below 1, `130` after Ctrl-C.

Speed: a tree of about 1.3 million files and 500 git repos takes about 40 seconds. Narrow it with `--repo` or `--exclude`.

Run the tests:

```bash
python3 -m unittest discover -s tests
```

## Requirements

- Python 3.8 or newer
- Git (only for `--blame`)

## Tech Stack

- Python 3 (standard library only)
- `unittest` for tests

## License

MIT © 2026 Sudarshan Kishor Chaudhari (SudarshanTechLabs) — see [LICENSE](LICENSE).

---

## About

I'm Sudarshan Kishor Chaudhari, a Senior Quality Engineer, Test Automation specialist, and AI systems builder based in Bangkok, Thailand.

I have 13+ years of experience in software quality engineering, working across SaaS, fintech, gaming, web, mobile, cloud, and digital signage platforms. My background combines hands-on test automation with QA leadership, test strategy, CI/CD, release quality, production investigation, and cross-platform validation.

Alongside my professional QA career, I run [SudarshanTechLabs](https://sudarshantechlabs.com/), my independent engineering and product lab where I design, build, test, and ship software across Android, web, AI, cybersecurity, developer tooling, and cross-platform applications.

### What I work on

- ⚙️ **Quality Engineering & Test Automation** — Playwright, Selenium, Cypress, Appium, API testing, automation frameworks, end-to-end testing, CI/CD, release gates, GitHub Actions, risk-based testing, and production validation
- 🤖 **AI Systems & Automation** — AI agents, multi-agent orchestration, MCP servers, AI-assisted QA, prompt tooling, developer workflows, automation systems, and Claude Code plugins
- 📱 **Mobile & Cross-Platform Applications** — Android applications built with Kotlin and Jetpack Compose, Google Play releases, automated build and publishing pipelines, and cross-platform development spanning iOS, web, Windows, and macOS
- 🌐 **Web Applications & Platforms** — Full-stack applications using Next.js, TypeScript, Firebase, Cloudflare, REST APIs, and modern web infrastructure
- 🛠️ **Developer Tooling & CLI Engineering** — Rust, Python, TypeScript, CLI utilities, multi-repository tooling, build automation, release tooling, and engineering productivity systems
- 🛡️ **Cybersecurity & Observability** — Threat detection, log analysis, security auditing, vulnerability assessment, monitoring, and security-focused developer tools
- 📺 **Digital Signage & Device Platforms** — Content validation, playback testing, device compatibility, production investigation, monitoring, and QA across diverse hardware and operating-system environments

My work sits at the intersection of quality engineering, automation, AI, and software development. I approach products with a QA mindset from the beginning: understanding failure modes, designing for testability, automating repetitive work, and building release confidence into the engineering process.

Through SudarshanTechLabs, I also build products and tools from idea to production, covering architecture, development, testing, CI/CD, release automation, monitoring, and ongoing maintenance.

🌐 [sudarshantechlabs.com](https://sudarshantechlabs.com/) · 💼 [LinkedIn](https://linkedin.com/in/sudarshan-chaudhari) · 🐙 [GitHub](https://github.com/SUDARSHANCHAUDHARI) · ✉️ [sunny.sudarshan@gmail.com](mailto:sunny.sudarshan@gmail.com)
