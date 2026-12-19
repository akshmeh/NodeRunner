---
name: node-runner
description: Use this skill when a Node.js project needs a specific Node version that may differ from the one installed, or when `npm install` fails and needs automatic diagnosing and fixing. It reads engines.node from package.json, downloads that exact Node.js build into ~/.node-runner/versions without touching the system Node, installs packages with a self-healing retry loop, then runs a dev or build script. Trigger on requests like "run this project with the right Node version", "switch Node version for this repo", "npm install keeps failing", or "set up this Node project".
---

# Node Runner

Runs a Node.js project with the exact Node version its `package.json` asks for.

## When to use
- The user wants a Node project installed or started and the local Node may not match `engines.node`.
- `npm install` fails (ERESOLVE, EACCES, node-gyp, network, corrupt cache, ...) and should be retried with fixes.

## How to run
The script is `scripts/node_runner.py` (Python 3.8+, standard library only). Run it from a terminal.
Always use non-interactive flags, because an agent cannot answer prompts:

```bash
# Install packages only
python scripts/node_runner.py <project_path> --yes --install-only

# Install, then run a script from package.json
python scripts/node_runner.py <project_path> --yes --run dev
python scripts/node_runner.py <project_path> --yes --run build

# Force a version
python scripts/node_runner.py <project_path> --node-version 18.19.0 --install-only
```

If `scripts` in package.json is unknown, read `package.json` first and choose the script yourself.
Without `--run` or `--install-only` the tool shows an interactive menu, which is only suitable when the user is at the terminal.

## What it does
1. Reads `engines.node`, falling back to a numeric `.nvmrc` or `.node-version`, and resolves it against https://nodejs.org/dist/index.json.
   - Narrow range (one major version, or an exact version): uses the latest match.
   - Wide, missing or unparseable range: suggests the latest LTS match (`--yes` accepts it). Tell the user which version was chosen.
2. Downloads the build for the current OS and CPU, verifies the SHA-256 checksum, and extracts it to `~/.node-runner/versions/`. Existing downloads are reused.
3. Runs `npm install` with that Node on PATH, reads each failure and applies a fix before retrying (peer-dependency conflicts, permissions, corrupt cache, network, registry, SSL, git SSH, native builds, full disk).
4. Runs the requested script.

## Behaviour to respect
- Disabling strict SSL, switching registry, or `--ignore-scripts` need the user's consent. In non-interactive runs these are declined automatically; report that to the user instead of forcing them.
- If native compilation fails, the tool prints which build tools to install (Visual Studio Build Tools, Xcode CLI tools, or build-essential). It cannot install them itself. Tell the user.
- A removed `package-lock.json` is backed up as `package-lock.json.node-runner.bak`. Mention it if it happens.
- Install logs are saved in `~/.node-runner/logs/`; read them if the install ultimately fails.
- It uses npm only, not yarn or pnpm.
