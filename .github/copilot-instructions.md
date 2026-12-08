# Copilot instructions for Node Runner

Read `AGENTS.md` in the repository root; it is the full, authoritative guide.

Essentials:
- Python 3.8+, standard library only, cross-platform (Windows, macOS, Linux).
- Run tests with `pytest -q` before suggesting a change is done.
- After editing `src/node_runner/cli.py`, copy it to
  `skills/node-runner/scripts/node_runner.py` (a test enforces they match).
- To use the tool on a Node project, always pass non-interactive flags:
  `node-runner <path> --yes --install-only` or `--yes --run <script>`.
- Never disable SSL, change the npm registry, or add `--ignore-scripts` without
  asking the user.
