# Node Runner - instructions for AI coding assistants

Node Runner is a Python CLI (standard library only, Python 3.8+) that reads a
Node.js project's `package.json`, downloads the matching Node.js build into
`~/.node-runner/versions/`, runs `npm install` with a self-fixing retry loop,
then runs a script (dev/build/other).

This file is the single source of truth for every AI tool (Codex, Cursor,
GitHub Copilot, Gemini CLI, Claude Code, Aider, Windsurf, ...). Tool-specific
files (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`,
`.cursor/rules/`) only point here. Edit this file, not the adapters.

## A. Using Node Runner to set up or run a Node.js project

Use it when a Node project needs a specific Node version, or `npm install` fails.
Always run it NON-INTERACTIVELY; an agent cannot answer prompts.

```bash
# installed:   node-runner ...
# from source: python src/node_runner/cli.py ...

node-runner <project_path> --yes --install-only        # install packages only
node-runner <project_path> --yes --run dev             # install, then npm run dev
node-runner <project_path> --yes --run build           # install, then npm run build
node-runner <project_path> --node-version 18.19.0 --install-only   # force a version
```

Rules:
1. Read the project's `package.json` first (`engines.node`, `scripts`). Pick the
   script yourself; never use the interactive menu (running without `--run` or
   `--install-only` opens it).
2. Tell the user which Node version was chosen. For wide or missing ranges,
   `--yes` accepts the latest matching LTS.
3. `--run dev` starts a long-running server. Run it in the background or tell
   the user, so you do not block on it.
4. Do NOT disable SSL checks, switch npm registries, or use `--ignore-scripts`
   on your own. Node Runner asks before doing these; in non-interactive runs
   the answer is "no". Report the failure and ask the user.
5. If the install still fails, read the newest log in `~/.node-runner/logs/`
   and summarise the real cause. Do not loop forever.
6. If a `package-lock.json.node-runner.bak` file appears, Node Runner removed the
   lockfile during a fix. Tell the user.
7. Node Runner cannot install compilers (Visual Studio Build Tools, Xcode CLI
   tools, build-essential). If native builds fail, tell the user what to install.
8. It uses npm only (no yarn or pnpm yet). Never run it with sudo.

## B. Working on this repository

Layout:
```
src/node_runner/cli.py            the whole program
tests/                            pytest suite
skills/node-runner/               Claude skill (SKILL.md + bundled script copy)
docs/make_demo.py                 generates docs/demo.gif (needs Pillow, dev only)
```

Commands:
```bash
pip install -e . pytest
pytest -q
```

Conventions:
- The tool must stay standard-library only and Python 3.8 compatible
  (`from __future__ import annotations` is used; avoid `match`, `X | Y` at runtime).
- It must work on Windows, macOS and Linux; use `pathlib`, never hard-code `/`.
- `skills/node-runner/scripts/node_runner.py` must be an exact copy of
  `src/node_runner/cli.py`. After changing the CLI, run:
  `cp src/node_runner/cli.py skills/node-runner/scripts/node_runner.py`
  (a test fails if they differ).
- New auto-fix: add an `fx_*` method to `Installer`, one entry in
  `Installer.targeted()` with the error regex, and a test in
  `tests/test_node_runner.py`. Any fix that weakens security (SSL, registry,
  skipping scripts) must ask the user first.
- Do not edit `docs/demo.gif` by hand; change `docs/make_demo.py` and re-run it.
- Do not commit `__pycache__/`, `.pytest_cache/` or `node_modules/`.
