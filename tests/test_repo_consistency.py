"""Guards against drift between the CLI, the bundled skill copy and AI adapter files."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_bytes().replace(b"\r\n", b"\n")


def test_skill_script_is_exact_copy_of_cli():
    assert read("src/node_runner/cli.py") == read("skills/node-runner/scripts/node_runner.py"), (
        "Run: cp src/node_runner/cli.py skills/node-runner/scripts/node_runner.py"
    )


def test_adapters_point_to_agents_md():
    assert (ROOT / "AGENTS.md").is_file()
    for rel in ["CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md",
                ".cursor/rules/node-runner.mdc"]:
        assert b"AGENTS.md" in read(rel), f"{rel} must reference AGENTS.md"


def test_cursor_rule_has_frontmatter():
    text = read(".cursor/rules/node-runner.mdc")
    assert text.startswith(b"---\n") and b"\n---\n" in text[4:]
    assert b"description:" in text


def test_agents_md_documents_non_interactive_flags():
    text = read("AGENTS.md")
    for flag in (b"--yes", b"--install-only", b"--run"):
        assert flag in text
