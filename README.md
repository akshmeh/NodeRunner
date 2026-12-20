<div align="center">

# Node Runner

**Run any Node.js project with the right Node version. Failed `npm install`? It diagnoses and fixes it for you.**

[![CI](https://img.shields.io/github/actions/workflow/status/akshmeh/NodeRunner/ci.yml?branch=main&label=CI)](https://github.com/akshmeh/NodeRunner/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.8%2B-blue)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)

<img src="docs/demo.gif" alt="Node Runner demo: detects the Node version, downloads it, fixes a failing npm install and starts the dev server" width="760">

</div>

---

## Why

Cloning a project and getting `npm install` to work often means a wrong Node version, a peer-dependency conflict, a stale cache, a missing compiler or a flaky registry.

Node Runner automates that loop: **detect → download → install → diagnose → fix → retry**.

- No global installs, no `nvm`, no shell setup
- Your system Node is never touched
- Python standard library only, with zero dependencies

## Quick start

```bash
# 1. Install
pipx install git+https://github.com/akshmeh/NodeRunner.git
# (or: pip install git+https://github.com/akshmeh/NodeRunner.git)

# 2. Run it inside any Node project
cd my-project
node-runner
```

Or skip installing and run the script directly:

```bash
python src/node_runner/cli.py path/to/project
```

Requires Python 3.8+.

## What happens when you run it

```
$ node-runner
Node Runner
Project: /home/me/my-project

=== Reading package.json
engines.node: >=16 <21

Need your confirmation: engines.node ">=16 <21" allows several major versions.
  1) 20.11.0 (LTS Iron)  <- suggested
  2) 18.19.0 (LTS Hydrogen)
  3) 16.20.2 (LTS Gallium)

=== Preparing Node.js
Downloading https://nodejs.org/dist/v20.11.0/node-v20.11.0-linux-x64.tar.gz
  checksum OK
node v20.11.0 ready

=== npm install (attempt 1)
npm error code ERESOLVE ...
Fix: [peer] added --legacy-peer-deps (relaxes peer dependency conflicts)

=== npm install (attempt 2)  ->  install --legacy-peer-deps
Packages installed successfully.

What do you want to run?
  1) Dev server   (npm run dev)
  2) Create build (npm run build)
  3) Other (list all scripts)
  4) Exit
```

## How it works

```
package.json ──► resolve engines.node ──► download Node from nodejs.org/dist
                        │                          │ verify SHA-256, extract
                 (wide/missing range:              ▼
                  ask to confirm)          ~/.node-runner/versions/node-vX-<os>-<arch>
                                                    │
                          ┌─────────────────────────▼───────────────┐
                          │ npm install (using that Node on PATH)   │◄─┐
                          └──────────────┬──────────────────────────┘  │
                                 fails?  │ read error → apply fix ──────┘
                                         ▼ (asks to continue every 5 failures)
                                  success ──► choose: dev │ build │ any script
```

## Features

- **Version resolution:** a built-in semver range engine (`18`, `^18.2.0`, `~18.2`, `>=16 <20`, `16 || 18`, `16 - 18`, `x` ranges). Narrow ranges resolve automatically. Wide or missing ranges prompt you, with the latest LTS suggested.
- **Cross-platform:** Windows (`.zip`), macOS and Linux (`.tar.gz`), on x64, arm64 and armv7l. Old Node versions on Apple Silicon fall back to x64.
- **Safe downloads:** retries, a progress bar, and checksum verification against the official `SHASUMS256.txt`.
- **Shared version cache:** every project reuses `~/.node-runner/versions/`.
- **Error-aware auto-fix loop:** reads npm's error output, applies a targeted fix, then falls back to a generic ladder.
- **Human in the loop:** it asks before risky changes and asks whether to continue after every 5 failed attempts. Logs go to `~/.node-runner/logs/`.
- **Finish menu:** run `dev` or `build`, or pick any script from `package.json`.

### Auto-fix reference

| Detected problem | Fix applied |
| --- | --- |
| `ERESOLVE` / peer conflicts | `--legacy-peer-deps` |
| `EBADENGINE` | disable strict engine check |
| `EACCES` / `EPERM` | fresh npm cache + clean `node_modules` |
| corrupt cache / partial install (`EINTEGRITY`, `ENOTEMPTY`, ...) | `npm cache clean --force` + delete `node_modules` |
| network errors (`ETIMEDOUT`, `ENOTFOUND`, ...) | more retries and timeouts, then wait |
| registry errors (`E404`, `E401`, ...) | offer the official registry (asks first) |
| SSL certificate errors | offer to disable strict SSL for this run (asks first) |
| git over SSH failing | rewrite `git@github.com:` and `ssh://` URLs to HTTPS |
| `node-gyp` / compiler errors | point node-gyp at Python, show an OS-specific build-tool hint, optionally `--ignore-scripts` (asks first) |
| disk full (`ENOSPC`) | pause until space is freed |
| anything else | cache clean → delete `node_modules` → `--legacy-peer-deps` → remove lockfile (backed up) → `--force` |

## Usage

```bash
node-runner                          # current folder, interactive
node-runner path/to/project
node-runner --node-version 18.19.0   # skip detection
node-runner --yes                    # accept the suggested Node version
node-runner --run dev                # install, then `npm run dev`
node-runner --install-only           # install packages and exit (good for CI)
```

| Flag | Description |
| --- | --- |
| `path` | Project folder (default: current directory) |
| `--node-version X.Y.Z` | Force a specific Node version |
| `--yes` | Accept the suggested version without asking |
| `--run SCRIPT` | After install, run that `package.json` script and exit |
| `--install-only` | Install packages and exit |

## Use as a Claude skill

This repo also ships an agent skill in [`skills/node-runner`](skills/node-runner). Copy the folder to your skills directory:

```bash
cp -r skills/node-runner ~/.claude/skills/
```

Claude can then set up a Node project with the right version on request, using the non-interactive flags (`--yes --install-only`, `--run <script>`).

## Use with other AI coding assistants

The repo includes instruction files so AI coding assistants know how to run Node Runner on a project (non-interactively) and how to work on this repository. `AGENTS.md` is the single source of truth; the other files are thin adapters that point to it.

| Assistant | File it reads |
| --- | --- |
| Codex, Aider, Windsurf, Zed and other tools that support the `AGENTS.md` convention | [`AGENTS.md`](AGENTS.md) |
| Cursor | `AGENTS.md` and [`.cursor/rules/node-runner.mdc`](.cursor/rules/node-runner.mdc) |
| GitHub Copilot | [`.github/copilot-instructions.md`](.github/copilot-instructions.md) (also supports `AGENTS.md`) |
| Gemini CLI | [`GEMINI.md`](GEMINI.md), which imports `AGENTS.md` |
| Claude Code | [`CLAUDE.md`](CLAUDE.md), which imports `AGENTS.md`, plus the [skill](skills/node-runner) |

Try it: open the repo (or any Node project with this repo's files available) in your assistant and ask *"Set up this project with Node Runner and run the dev server."*

Notes:
- These files are guidance, not enforcement; an assistant may ignore them. Which file each tool reads can change between versions, so check your tool's documentation if it does not pick them up.
- Edit `AGENTS.md` only. A test (`tests/test_repo_consistency.py`) checks that the adapters still point to it and that the skill's bundled script matches the CLI.

## Project layout

```
src/node_runner/cli.py           main program
tests/test_node_runner.py        unit tests (semver, platform, fix engine)
skills/node-runner/              Claude skill (SKILL.md + bundled script)
AGENTS.md                        instructions for AI coding assistants (source of truth)
CLAUDE.md  GEMINI.md             adapters that import AGENTS.md
.github/copilot-instructions.md  GitHub Copilot adapter
.cursor/rules/node-runner.mdc    Cursor adapter
docs/demo.gif                    demo animation (original artwork)
docs/make_demo.py                script that generates the demo GIF (needs Pillow)
.github/workflows/ci.yml         tests on Linux, macOS and Windows
```

## Contributing

Issues and pull requests are welcome. Good places to start are the items under [Roadmap](#roadmap) and any issue labelled `good first issue`.

```bash
git clone https://github.com/akshmeh/NodeRunner.git
cd NodeRunner
pip install -e . pytest
pytest
```

When you change the CLI, copy `src/node_runner/cli.py` to `skills/node-runner/scripts/node_runner.py` so the skill stays self-contained.

To regenerate the demo animation: `pip install pillow && python docs/make_demo.py`.

To add a new auto-fix, add a method to `Installer` and one entry to `Installer.targeted()` with the error pattern it matches. Add a test in `tests/test_node_runner.py`.

## Project version files

`package.json`'s `engines.node` takes precedence. If it is unset, Node Runner
checks `.nvmrc`, then `.node-version`, for a numeric version such as `20`,
`20.11.0`, or `v20.11.0`. It prints the file it used and resolves the version
using the existing release catalog. Unsupported aliases such as `lts/*` are
skipped. If neither file is usable, the existing confirmation prompt applies.

## Roadmap

- [ ] yarn and pnpm support
- [ ] `node-runner list` and `node-runner prune` to manage downloaded versions
- [ ] Publish to PyPI
- [ ] Optional `--no-color` / JSON output for scripting

## Limitations

- npm only for now
- It cannot install system compilers (Visual Studio Build Tools, Xcode CLI tools, `build-essential`); it tells you what to install
- Needs internet access to `nodejs.org` and your npm registry

## Trademarks and attribution

Node Runner is an independent open-source project. It is not affiliated with, endorsed by or sponsored by the OpenJS Foundation, npm, Inc., GitHub, Python Software Foundation or Anthropic.

- *Node.js* is a trademark of the OpenJS Foundation. Node Runner does not bundle or redistribute Node.js; it downloads official builds directly from [nodejs.org](https://nodejs.org/dist/) on your machine.
- *npm* is a trademark of npm, Inc. (GitHub). *Python* is a trademark of the Python Software Foundation. *Claude* is a trademark of Anthropic, PBC. These names are used only to describe compatibility.
- The demo animation (`docs/demo.gif`) is original artwork generated by `docs/make_demo.py`. It uses no third-party logos or screenshots.
- Badges are served by [shields.io](https://shields.io).

## License

MIT, see [LICENSE](LICENSE).

If this saved you time, a star helps other people find it.
