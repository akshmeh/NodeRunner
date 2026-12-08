# Node Runner

> A per-project **Node.js version switcher agent**. It reads the Node version a project needs, downloads exactly that build, installs your packages with a **self-healing retry loop**, and then runs your dev or build script.

No global installs. No `nvm` or shell setup. Your system Node is never touched. Standard library only.

## Why

Cloning a project and getting `npm install` to work often means: wrong Node version, a peer-dependency conflict, a stale cache, a missing compiler, a flaky registry. Node Runner automates that loop: **detect → download → install → diagnose → fix → retry**.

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

- **Version resolution** – own semver-range engine (`18`, `^18.2.0`, `~18.2`, `>=16 <20`, `16 || 18`, `16 - 18`, `x`-ranges). Narrow ranges resolve automatically; wide or missing ranges prompt you, with the latest LTS suggested.
- **Cross-platform** – Windows (`.zip`), macOS and Linux (`.tar.gz`); x64, arm64 and armv7l. Old Node on Apple Silicon falls back to x64.
- **Safe downloads** – retries, progress bar, and checksum verification against the official `SHASUMS256.txt`.
- **Shared version cache** – every project reuses `~/.node-runner/versions/`.
- **Error-aware auto-fix loop** – matches npm's error output and applies targeted fixes, then falls back to a generic ladder:

| Detected problem | Fix applied |
| --- | --- |
| `ERESOLVE` / peer conflicts | `--legacy-peer-deps` |
| `EBADENGINE` | disable strict engine check |
| `EACCES` / `EPERM` | fresh npm cache + clean `node_modules` |
| corrupt cache / partial install (`EINTEGRITY`, `ENOTEMPTY`, …) | `npm cache clean --force` + delete `node_modules` |
| network errors (`ETIMEDOUT`, `ENOTFOUND`, …) | more retries/timeouts + wait |
| registry errors (`E404`, `E401`, …) | offer the official registry (asks first) |
| SSL certificate errors | offer to disable strict SSL for this run (asks first) |
| git over SSH failing | rewrite `git@github.com:` / `ssh://` URLs to HTTPS |
| `node-gyp` / compiler errors | point node-gyp at Python, show OS-specific build-tool hint, optionally `--ignore-scripts` (asks first) |
| disk full (`ENOSPC`) | pause until space is freed |
| anything else | cache clean → delete `node_modules` → `--legacy-peer-deps` → remove lockfile (backed up) → `--force` |

- **Human in the loop** – after every 5 failed attempts it asks whether to keep going. Logs go to `~/.node-runner/logs/`.
- **Finish menu** – run `dev` or `build`, or pick any script from `package.json`.

## Install

```bash
pip install git+https://github.com/akshmeh/node-runner.git
```

or run it directly (no install needed):

```bash
python src/node_runner/cli.py
```

Requires Python 3.8+.

## Usage

```bash
node-runner                          # current folder, interactive
node-runner path/to/project
node-runner --node-version 18.19.0   # skip detection
node-runner --yes                    # accept the suggested Node version
node-runner --run dev                # install, then `npm run dev`
node-runner --install-only           # install packages and exit
```

## Use as a Claude skill

The repo also ships an agent skill in [`skills/node-runner`](skills/node-runner). Copy that folder to your skills directory, for example:

```bash
cp -r skills/node-runner ~/.claude/skills/
```

Claude can then set up a Node project with the right version on request, using the non-interactive flags (`--yes --install-only`, `--run <script>`).

## Project layout

```
src/node_runner/cli.py           main program
tests/test_node_runner.py        unit tests (semver, platform, fix engine)
skills/node-runner/              Claude skill (SKILL.md + bundled script)
.github/workflows/ci.yml         tests on Linux, macOS and Windows
```

## Development

```bash
pip install -e . pytest
pytest
```

Note: `skills/node-runner/scripts/node_runner.py` is a copy of `src/node_runner/cli.py` so the skill is self-contained. Re-copy it after changing the CLI.

## Limitations / roadmap

- npm only (yarn/pnpm support planned)
- `.nvmrc` / `.node-version` fallback planned
- It can't install system compilers, only tell you what to install

## License

MIT, see [LICENSE](LICENSE).
