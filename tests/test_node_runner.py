import json

import pytest

from node_runner import cli

ALL_FILES = ["linux-x64", "linux-arm64", "osx-x64-tar", "osx-arm64-tar",
             "win-x64-zip", "win-arm64-zip"]


def rel(version, lts=False, files=None):
    return {"version": "v" + version, "lts": lts, "files": files or ALL_FILES}


RELEASES = [
    rel("22.1.0", "Jod"), rel("21.7.0"), rel("20.11.0", "Iron"),
    rel("18.19.0", "Hydrogen"), rel("18.2.1"), rel("16.20.2", "Gallium"),
]


@pytest.fixture(autouse=True)
def linux_x64(monkeypatch):
    monkeypatch.setattr(cli, "detect_platform", lambda: ("linux", "x64"))
    monkeypatch.setattr(cli, "ASSUME_YES", True)


@pytest.mark.parametrize("spec,expected", [
    ("18", [(18, 19, 0), (18, 2, 1)]),
    ("^18.2.0", [(18, 19, 0), (18, 2, 1)]),
    ("~18.2", [(18, 2, 1)]),
    ("18.19.0", [(18, 19, 0)]),
    (">=20", [(22, 1, 0), (21, 7, 0), (20, 11, 0)]),
    (">=16 <19", [(18, 19, 0), (18, 2, 1), (16, 20, 2)]),
    ("16 || 20", [(20, 11, 0), (16, 20, 2)]),
    ("16 - 18", [(18, 19, 0), (18, 2, 1), (16, 20, 2)]),
])
def test_ranges(spec, expected):
    versions = [cli.parse_ver(r["version"]) for r in RELEASES]
    rng = cli.parse_range(spec)
    assert [v for v in versions if cli.satisfies(v, rng)] == expected


def test_unparseable_range_raises():
    with pytest.raises(ValueError):
        cli.parse_range("lts/*")


def test_narrow_range_picks_latest_match():
    assert cli.resolve_version("^18.2.0", RELEASES)["version"] == "v18.19.0"


def test_wide_range_suggests_latest_lts_match():
    assert cli.resolve_version(">=16", RELEASES)["version"] == "v22.1.0"


def test_missing_range_suggests_latest_lts():
    assert cli.resolve_version(None, RELEASES)["version"] == "v22.1.0"


def test_forced_version():
    assert cli.resolve_version(None, RELEASES, "18.2.1")["version"] == "v18.2.1"


def test_release_target_linux_and_windows(monkeypatch):
    r = rel("20.11.0")
    assert cli.release_target(r) == ("node-v20.11.0-linux-x64", ".tar.gz")
    monkeypatch.setattr(cli, "detect_platform", lambda: ("win", "x64"))
    assert cli.release_target(r) == ("node-v20.11.0-win-x64", ".zip")


def test_old_node_on_apple_silicon_falls_back_to_x64(monkeypatch):
    monkeypatch.setattr(cli, "detect_platform", lambda: ("darwin", "arm64"))
    old = rel("14.21.3", files=["osx-x64-tar"])
    assert cli.release_target(old) == ("node-v14.21.3-darwin-x64", ".tar.gz")


def test_missing_package_json_exits(tmp_path):
    with pytest.raises(SystemExit):
        cli.read_package_json(tmp_path)


def test_read_package_json(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"engines": {"node": "18"}}))
    assert cli.read_package_json(tmp_path)["engines"]["node"] == "18"


@pytest.fixture
def installer(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "NPM_CACHE_DIR", tmp_path / "cache")
    return cli.Installer(tmp_path, tmp_path / "bin")


def test_peer_conflict_fix(installer):
    msg = installer.apply_next_fix("npm error code ERESOLVE could not resolve")
    assert "--legacy-peer-deps" in installer.extra_args
    assert "legacy-peer-deps" in msg


def test_engine_fix(installer):
    installer.apply_next_fix("npm warn EBADENGINE Unsupported engine")
    assert installer.env_over["npm_config_engine_strict"] == "false"


def test_git_ssh_fix(installer):
    installer.apply_next_fix("Permission denied (publickey) git ls-remote")
    assert installer.env_over["GIT_CONFIG_COUNT"] == "2"


def test_permission_fix_removes_node_modules(installer):
    nm = installer.project / "node_modules"
    nm.mkdir()
    installer.apply_next_fix("npm error EACCES: permission denied")
    assert not nm.exists()
    assert installer.env_over["npm_config_cache"].endswith("cache")


def test_fix_is_not_repeated(installer):
    installer.apply_next_fix("ERESOLVE")
    installer.apply_next_fix("ERESOLVE")
    assert installer.extra_args.count("--legacy-peer-deps") == 1


def test_generic_ladder_for_unknown_errors(installer, monkeypatch):
    monkeypatch.setattr(installer, "fx_cache_clean", lambda: "cleaned cache")
    (installer.project / "node_modules").mkdir()
    (installer.project / "package-lock.json").write_text("{}")
    steps = [installer.apply_next_fix("something odd") for _ in range(4)]
    assert "cleaned cache" in steps[0]
    assert "node_modules" in steps[1]
    assert "legacy-peer-deps" in steps[2]
    assert "package-lock.json" in steps[3]
    assert (installer.project / "package-lock.json.node-runner.bak").exists()
