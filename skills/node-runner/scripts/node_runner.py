#!/usr/bin/env python3
"""
Node Runner - a Node.js version switcher agent.

What it does
  1. Reads package.json and finds the Node version it needs (engines.node).
  2. Downloads that Node.js build for your OS/CPU from https://nodejs.org/dist/
     into a common folder (~/.node-runner/versions), verifies its checksum and
     extracts it. Nothing is installed globally; your system Node is untouched.
  3. Runs `npm install` with that Node. If it fails, it reads the error, applies
     a fix and retries. After every 5 failed attempts it asks whether to go on.
  4. Asks what to run: dev, build, or any other script from package.json.

Usage
  node-runner                            # use the current folder
  node-runner path/to/project
  node-runner --node-version 18.19.0
  node-runner --yes                      # accept the suggested Node version
  node-runner --run dev                  # install, then run `npm run dev`
  node-runner --install-only             # install only, no prompt

Requires only Python 3.8+ (standard library, no pip packages).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

DIST = "https://nodejs.org/dist"
HOME_DIR = Path.home() / ".node-runner"
VERSIONS_DIR = HOME_DIR / "versions"      # common folder for all Node versions
NPM_CACHE_DIR = HOME_DIR / "npm-cache"
LOG_DIR = HOME_DIR / "logs"
ASK_EVERY = 5                             # ask "continue?" after this many failures
OFFICIAL_REGISTRY = "https://registry.npmjs.org/"

ASSUME_YES = False


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def say(msg: str = "") -> None:
    print(msg, flush=True)


def step(msg: str) -> None:
    say(f"\n=== {msg}")


def ask(prompt: str, default: str = "") -> str:
    try:
        answer = input(prompt).strip()
    except EOFError:
        return default
    return answer or default


def ask_yes(prompt: str, default: bool = False) -> bool:
    hint = "Y/n" if default else "y/N"
    answer = ask(f"{prompt} [{hint}]: ", "").lower()
    if not answer:
        return default
    return answer in ("y", "yes")


def rmtree(path: Path) -> None:
    def onerror(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except Exception:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=onerror)


# --------------------------------------------------------------------------- #
# Minimal semver range support (npm style) - no external packages needed
# --------------------------------------------------------------------------- #
def parse_ver(s: str):
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", s.strip())
    if not m:
        raise ValueError(s)
    return tuple(int(x) for x in m.groups())


def _partial(s: str):
    s = s.strip().lstrip("v=").split("-")[0].split("+")[0]
    nums = []
    for p in s.split(".")[:3]:
        if p in ("", "x", "X", "*"):
            nums.append(None)
        elif p.isdigit():
            nums.append(int(p))
        else:
            raise ValueError(s)
    while len(nums) < 3:
        nums.append(None)
    for i in range(3):  # once a wildcard appears, everything after is a wildcard
        if nums[i] is None:
            nums[i:] = [None] * (3 - i)
            break
    return tuple(nums)


def _fill(p):
    return tuple(x or 0 for x in p)


def _bump(p):
    major, minor, patch = p
    if minor is None:
        return (major + 1, 0, 0)
    if patch is None:
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


def _desugar(token: str):
    m = re.match(r"^(\^|~>?|>=|<=|>|<|=)?(.+)$", token.strip())
    if not m:
        raise ValueError(token)
    op, rest = m.group(1) or "=", m.group(2)
    p = _partial(rest)
    if p[0] is None:                      # "*" / "x"
        return [("<", (0, 0, 0))] if op == "<" else []
    lo = _fill(p)
    if op == "=":
        return [(">=", lo), ("<", _bump(p))]
    if op == "^":
        major, minor, patch = p
        if major > 0 or minor is None:
            hi = (major + 1, 0, 0)
        elif minor > 0 or patch is None:
            hi = (0, minor + 1, 0)
        else:
            hi = (0, 0, patch + 1)
        return [(">=", lo), ("<", hi)]
    if op in ("~", "~>"):
        hi = (p[0] + 1, 0, 0) if p[1] is None else (p[0], p[1] + 1, 0)
        return [(">=", lo), ("<", hi)]
    if op == ">=":
        return [(">=", lo)]
    if op == ">":
        return [(">=", _bump(p))] if p[2] is None else [(">", lo)]
    if op == "<":
        return [("<", lo)]
    if op == "<=":
        return [("<", _bump(p))] if p[2] is None else [("<=", lo)]
    raise ValueError(token)


def parse_range(spec: str):
    spec = spec.strip()
    spec = re.sub(r"(\S+)\s+-\s+(\S+)", r">=\1 <=\2", spec)       # hyphen ranges
    spec = re.sub(r"(>=|<=|>|<|=|\^|~>?)\s+", r"\1", spec)        # ">= 16" -> ">=16"
    sets = []
    for part in spec.split("||"):
        comps = []
        for token in part.split():
            comps.extend(_desugar(token))
        sets.append(comps)
    return sets


def satisfies(ver, rng) -> bool:
    ops = {
        ">=": lambda a, b: a >= b,
        ">": lambda a, b: a > b,
        "<=": lambda a, b: a <= b,
        "<": lambda a, b: a < b,
    }
    return any(all(ops[op](ver, v) for op, v in comps) for comps in rng)


# --------------------------------------------------------------------------- #
# Platform detection
# --------------------------------------------------------------------------- #
def detect_platform():
    machine = platform.machine().lower()
    arch = {
        "x86_64": "x64", "amd64": "x64",
        "arm64": "arm64", "aarch64": "arm64",
        "armv7l": "armv7l",
        "i386": "x86", "i686": "x86", "x86": "x86",
    }.get(machine)
    if arch is None:
        sys.exit(f"Unsupported CPU architecture: {machine}")
    if sys.platform.startswith("win"):
        return "win", arch
    if sys.platform == "darwin":
        return "darwin", arch
    if sys.platform.startswith("linux"):
        return "linux", arch
    sys.exit(f"Unsupported OS: {sys.platform}")


def release_target(release: dict):
    """Return (archive_filename_without_ext, extension) for this machine, or None."""
    osname, arch = detect_platform()
    files = set(release.get("files", []))
    v = release["version"]
    if osname == "win":
        if f"win-{arch}-zip" not in files:
            return None
        return f"node-{v}-win-{arch}", ".zip"
    if osname == "darwin":
        for a in ([arch, "x64"] if arch == "arm64" else [arch]):  # old Node: Rosetta
            if f"osx-{a}-tar" in files:
                return f"node-{v}-darwin-{a}", ".tar.gz"
        return None
    if arch == "x86" or f"linux-{arch}" not in files:
        return None
    return f"node-{v}-linux-{arch}", ".tar.gz"


# --------------------------------------------------------------------------- #
# Step 1: decide which Node version to use
# --------------------------------------------------------------------------- #
def http_get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "node-runner"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def read_package_json(project: Path) -> dict:
    pkg = project / "package.json"
    if not pkg.is_file():
        sys.exit(f"No package.json found in {project}")
    try:
        return json.loads(pkg.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"package.json is not valid JSON: {exc}")


def project_node_spec(project: Path, package: dict):
    """Use engines.node first, then a numeric version from a project file."""
    spec = (package.get("engines") or {}).get("node")
    say(f"engines.node: {spec or '(not set)'}")
    if spec:
        return spec

    for name in (".nvmrc", ".node-version"):
        path = project / name
        if not path.is_file():
            continue
        try:
            value = path.read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError):
            say(f"Could not read {name}; trying the next version source.")
            continue
        if re.fullmatch(r"v?[0-9]+(?:\.[0-9]+){0,2}", value):
            spec = value[1:] if value.startswith("v") else value
            say(f"Reading {name}: {spec}")
            return spec
        say(f"Ignoring {name}: use a numeric Node version.")
    return None


def resolve_version(spec, releases, forced=None):
    avail = []
    for r in releases:
        try:
            if release_target(r):
                avail.append((parse_ver(r["version"]), r))
        except ValueError:
            continue
    avail.sort(key=lambda x: x[0], reverse=True)
    by_ver = {r["version"].lstrip("v"): r for _, r in avail}

    if forced:
        r = by_ver.get(forced.lstrip("v"))
        if not r:
            sys.exit(f"Node {forced} is not available for this OS/CPU.")
        return r

    reason = None
    candidates = avail
    if not spec:
        reason = "package.json has no engines.node"
    else:
        try:
            rng = parse_range(spec)
            matches = [(v, r) for v, r in avail if satisfies(v, rng)]
            if not matches:
                reason = f'no Node release matches "{spec}"'
            else:
                exact = re.fullmatch(r"=?v?\d+\.\d+\.\d+", spec.strip())
                if exact or len({v[0] for v, _ in matches}) == 1:
                    return matches[0][1]          # narrow range: latest match
                reason = f'engines.node "{spec}" allows several major versions'
                candidates = matches
        except ValueError:
            reason = f'could not understand engines.node "{spec}"'

    # Wide / missing range -> let the user confirm.
    say(f"\nNeed your confirmation: {reason}.")
    options, seen = [], set()
    for v, r in candidates:
        if v[0] in seen:
            continue
        seen.add(v[0])
        options.append(r)
        if len(options) == 6:
            break
    default_idx = next((i for i, r in enumerate(options) if r.get("lts")), 0)
    for i, r in enumerate(options, 1):
        tag = f" (LTS {r['lts']})" if r.get("lts") else ""
        mark = "  <- suggested" if i - 1 == default_idx else ""
        say(f"  {i}) {r['version'].lstrip('v')}{tag}{mark}")
    if ASSUME_YES:
        return options[default_idx]
    while True:
        ans = ask(f"Press Enter for {default_idx + 1}, pick a number, or type a version: ",
                  str(default_idx + 1))
        if ans.isdigit() and 1 <= int(ans) <= len(options):
            return options[int(ans) - 1]
        if ans.lstrip("v") in by_ver:
            return by_ver[ans.lstrip("v")]
        say("  Not a valid choice, try again.")


# --------------------------------------------------------------------------- #
# Step 2: download + extract into the common folder
# --------------------------------------------------------------------------- #
def download(url: str, dest: Path) -> None:
    last = None
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "node-runner"})
            with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        print(f"\r  {done * 100 // total:3d}%  {done / 1e6:6.1f} / {total / 1e6:.1f} MB",
                              end="", flush=True)
            print()
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            say(f"\n  download attempt {attempt} failed: {exc}")
            time.sleep(2 * attempt)
    sys.exit(f"Could not download {url}: {last}")


def ensure_node(release: dict) -> Path:
    stem, ext = release_target(release)
    home = VERSIONS_DIR / stem
    marker = home / ".node-runner-complete"
    if marker.exists():
        say(f"Node {release['version']} already downloaded: {home}")
        return home

    VERSIONS_DIR.mkdir(parents=True, exist_ok=True)
    rmtree(home)
    archive = stem + ext
    url = f"{DIST}/{release['version']}/{archive}"
    say(f"Downloading {url}")
    with tempfile.TemporaryDirectory(dir=VERSIONS_DIR, prefix=".tmp-") as tmp:
        tmp_path = Path(tmp)
        file_path = tmp_path / archive
        download(url, file_path)

        # Verify checksum against the official SHASUMS256.txt
        try:
            sums = http_get(f"{DIST}/{release['version']}/SHASUMS256.txt").decode()
            expected = next((l.split()[0] for l in sums.splitlines()
                             if l.strip().endswith(archive)), None)
            if expected:
                h = hashlib.sha256()
                with open(file_path, "rb") as f:
                    for block in iter(lambda: f.read(1 << 20), b""):
                        h.update(block)
                if h.hexdigest() != expected:
                    sys.exit("Checksum mismatch - download is corrupted. Please re-run.")
                say("  checksum OK")
        except Exception as exc:  # noqa: BLE001
            say(f"  (could not verify checksum: {exc})")

        say("Extracting...")
        out = tmp_path / "out"
        out.mkdir()
        if ext == ".zip":
            with zipfile.ZipFile(file_path) as z:
                z.extractall(out)
        else:
            with tarfile.open(file_path, "r:gz") as t:
                if hasattr(tarfile, "data_filter"):
                    t.extractall(out, filter="data")
                else:
                    t.extractall(out)
        inner = out / stem
        if not inner.is_dir():
            inner = next(p for p in out.iterdir() if p.is_dir())
        shutil.move(str(inner), str(home))
    marker.write_text(release["version"])
    say(f"Installed to {home}")
    return home


def node_bin_dir(home: Path) -> Path:
    return home if sys.platform.startswith("win") else home / "bin"


def make_env(bin_dir: Path, extra: dict | None = None) -> dict:
    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["npm_config_update_notifier"] = "false"
    env["npm_config_fund"] = "false"
    if extra:
        env.update(extra)
    return env


def run_capture(cmd, cwd, env) -> tuple[int, str]:
    """Run a command, stream its output live and also return it as text."""
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace")
    chunks, size = [], 0
    try:
        for line in proc.stdout:
            print(line, end="", flush=True)
            chunks.append(line)
            size += len(line)
            while size > 300_000 and chunks:     # keep memory bounded
                size -= len(chunks.pop(0))
    except KeyboardInterrupt:
        proc.terminate()
        raise
    proc.wait()
    return proc.returncode, "".join(chunks)


# --------------------------------------------------------------------------- #
# Step 3: npm install with a self-fixing retry loop
# --------------------------------------------------------------------------- #
NATIVE_HINT = {
    "win": "Install 'Visual Studio Build Tools' (C++ workload), then re-run.",
    "darwin": "Run `xcode-select --install` to get the compiler tools, then re-run.",
    "linux": "Install build tools, e.g. `sudo apt install build-essential python3 make g++`, then re-run.",
}


class Installer:
    def __init__(self, project: Path, bin_dir: Path):
        self.project = project
        self.bin_dir = bin_dir
        self.npm = shutil.which("npm", path=str(bin_dir)) or str(bin_dir / "npm")
        self.extra_args: list[str] = []
        self.env_over: dict[str, str] = {}
        self.applied: set[str] = set()
        self.native_hint_shown = False

    # -- environment / commands ------------------------------------------- #
    def env(self) -> dict:
        return make_env(self.bin_dir, self.env_over)

    def npm_quiet(self, *args) -> str:
        try:
            r = subprocess.run([self.npm, *args], cwd=str(self.project), env=self.env(),
                               capture_output=True, text=True, errors="replace")
            return (r.stdout or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    # -- individual fixes: return a description, or None if not applicable -- #
    def fx_cache_clean(self):
        say("  running: npm cache clean --force")
        try:
            subprocess.run([self.npm, "cache", "clean", "--force"], cwd=str(self.project),
                           env=self.env(), capture_output=True)
        except OSError:
            pass
        return "cleaned the npm cache"

    def fx_rm_node_modules(self):
        nm = self.project / "node_modules"
        if not nm.exists():
            return None
        rmtree(nm)
        return "deleted node_modules"

    def fx_legacy_peer(self):
        self.extra_args.append("--legacy-peer-deps")
        return "added --legacy-peer-deps (relaxes peer dependency conflicts)"

    def fx_force(self):
        self.extra_args.append("--force")
        return "added --force"

    def fx_rm_lockfile(self):
        lock = self.project / "package-lock.json"
        if not lock.exists():
            return None
        backup = self.project / "package-lock.json.node-runner.bak"
        shutil.copy2(lock, backup)
        lock.unlink()
        return f"removed package-lock.json (backup: {backup.name})"

    def fx_engine(self):
        self.env_over["npm_config_engine_strict"] = "false"
        return "disabled strict engine checking"

    def fx_perm(self):
        NPM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.env_over["npm_config_cache"] = str(NPM_CACHE_DIR)
        rmtree(self.project / "node_modules")
        return f"switched to a fresh npm cache at {NPM_CACHE_DIR} and deleted node_modules"

    def fx_partial(self):
        self.fx_cache_clean()
        rmtree(self.project / "node_modules")
        return "cleaned npm cache and deleted node_modules (corrupt/partial install)"

    def fx_network(self):
        self.env_over.update({
            "npm_config_fetch_retries": "8",
            "npm_config_fetch_retry_mintimeout": "20000",
            "npm_config_fetch_retry_maxtimeout": "120000",
            "npm_config_fetch_timeout": "300000",
        })
        say("  waiting 10s before retrying (network problem)...")
        time.sleep(10)
        return "increased npm network retries/timeouts"

    def fx_registry(self):
        current = self.npm_quiet("config", "get", "registry")
        if "registry.npmjs.org" in current or not current:
            return None
        if not ask_yes(f"  Your npm registry is {current}. Try the official npm registry for this run?"):
            return None
        self.env_over["npm_config_registry"] = OFFICIAL_REGISTRY
        return "using the official npm registry for this run"

    def fx_ssl(self):
        if not ask_yes("  SSL certificate error. Disable strict SSL for this run only? (less secure)"):
            return None
        self.env_over["npm_config_strict_ssl"] = "false"
        return "disabled strict SSL for this run"

    def fx_git(self):
        self.env_over.update({
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "url.https://github.com/.insteadOf",
            "GIT_CONFIG_VALUE_0": "ssh://git@github.com/",
            "GIT_CONFIG_KEY_1": "url.https://github.com/.insteadOf",
            "GIT_CONFIG_VALUE_1": "git@github.com:",
        })
        return "rewriting git SSH URLs to HTTPS for this run"

    def fx_native_python(self):
        self.env_over["npm_config_python"] = sys.executable
        self._native_hint()
        return f"pointed node-gyp at Python ({sys.executable})"

    def fx_native_skip(self):
        self._native_hint()
        if not ask_yes("  Native build keeps failing. Retry with --ignore-scripts "
                       "(skips build scripts; some packages may not work)?"):
            return None
        self.extra_args.append("--ignore-scripts")
        return "added --ignore-scripts"

    def fx_disk(self):
        say("  The disk is full. Free some space, then press Enter to retry (or type q to quit).")
        if ask("  > ", "").lower() == "q":
            raise SystemExit(1)
        return "waited for disk space"

    def _native_hint(self):
        if not self.native_hint_shown:
            self.native_hint_shown = True
            say("  Hint: " + NATIVE_HINT[detect_platform()[0]])

    # -- error pattern -> ordered list of targeted fixes ------------------- #
    def targeted(self):
        return [
            ("disk", r"ENOSPC|no space left", self.fx_disk),
            ("ssl", r"SELF_SIGNED_CERT|UNABLE_TO_VERIFY_LEAF_SIGNATURE|CERT_HAS_EXPIRED|unable to get local issuer", self.fx_ssl),
            ("git", r"git@github|Permission denied \(publickey\)|ssh://|git ls-remote|Host key verification failed|git clone", self.fx_git),
            ("peer", r"ERESOLVE|Could not resolve dependency|peer dep", self.fx_legacy_peer),
            ("engine", r"EBADENGINE|Unsupported engine", self.fx_engine),
            ("perm", r"EACCES|EPERM|operation not permitted", self.fx_perm),
            ("partial", r"ENOTEMPTY|EBUSY|EEXIST|ENOENT|EINTEGRITY|TAR_ENTRY|Unexpected end of JSON|Cannot read propert(y|ies) of null|tarball", self.fx_partial),
            ("registry", r"E404|E401|E403|ENOTFOUND|ECONNREFUSED|getaddrinfo", self.fx_registry),
            ("network", r"ENOTFOUND|ETIMEDOUT|ECONNRESET|ECONNREFUSED|EAI_AGAIN|ESOCKETTIMEDOUT|socket hang up|FETCH_ERROR|network", self.fx_network),
            ("native_python", r"node-gyp|gyp ERR|MSBuild|Visual Studio|Could not find any Python|python.*not found|make: not found|g\+\+|cc: not found|prebuild-install|node-pre-gyp", self.fx_native_python),
            ("native_skip", r"node-gyp|gyp ERR|MSBuild|Visual Studio|Could not find any Python|make: not found|g\+\+|cc: not found|prebuild-install|node-pre-gyp", self.fx_native_skip),
        ]

    def generic(self):
        return [
            ("g_cache", self.fx_cache_clean),
            ("g_nm", self.fx_rm_node_modules),
            ("g_peer", self.fx_legacy_peer),
            ("g_lock", self.fx_rm_lockfile),
            ("g_force", self.fx_force),
        ]

    def apply_next_fix(self, output: str) -> str:
        for name, pattern, fn in self.targeted():
            if name in self.applied or not re.search(pattern, output, re.I):
                continue
            self.applied.add(name)
            if name == "legacy_peer" or name == "peer":
                self.applied.add("g_peer")
            desc = fn()
            if desc:
                return f"[{name}] {desc}"
        for name, fn in self.generic():
            if name in self.applied:
                continue
            self.applied.add(name)
            if name == "g_peer" and "--legacy-peer-deps" in self.extra_args:
                continue
            if name == "g_force" and "--force" in self.extra_args:
                continue
            desc = fn()
            if desc:
                return f"[generic] {desc}"
        # Everything tried once: reset the cheap ones and wait a bit.
        self.applied -= {"g_cache", "g_nm"}
        say("  all standard fixes tried; waiting 15s and starting a clean pass...")
        time.sleep(15)
        return "[generic] retrying with a clean slate"

    # -- main loop -------------------------------------------------------- #
    def run(self) -> bool:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_file = LOG_DIR / f"npm-install-{int(time.time())}.log"
        failures = 0
        while True:
            cmd = [self.npm, "install", *self.extra_args]
            step(f"npm install (attempt {failures + 1})  ->  {' '.join(cmd[1:])}")
            rc, out = run_capture(cmd, self.project, self.env())
            if rc == 0:
                say("\nPackages installed successfully.")
                return True
            failures += 1
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(f"\n===== attempt {failures} (exit {rc}) =====\n{out}\n")
            say(f"\nInstall failed (exit code {rc}). Analysing the error...")
            if failures % ASK_EVERY == 0:
                say(f"{failures} attempts failed. Full log: {log_file}")
                if not ask_yes("Keep trying?", default=sys.stdin.isatty()):
                    return False
            say("Fix: " + self.apply_next_fix(out))


# --------------------------------------------------------------------------- #
# Step 4: choose what to run
# --------------------------------------------------------------------------- #
def run_script_menu(project: Path, scripts: dict, bin_dir: Path, npm: str) -> None:
    dev = next((s for s in ("dev", "start:dev", "develop", "serve", "start") if s in scripts), None)
    build = "build" if "build" in scripts else None
    env = make_env(bin_dir)
    while True:
        step("What do you want to run?")
        say(f"  1) Dev server   {f'(npm run {dev})' if dev else '(no dev script found)'}")
        say(f"  2) Create build {f'(npm run {build})' if build else '(no build script found)'}")
        say("  3) Other (list all scripts)")
        say("  4) Exit")
        choice = ask("Choose 1-4: ", "4")
        name = None
        if choice == "1" and dev:
            name = dev
        elif choice == "2" and build:
            name = build
        elif choice == "3":
            names = list(scripts)
            if not names:
                say("  package.json has no scripts.")
                continue
            for i, n in enumerate(names, 1):
                say(f"  {i}) {n:<18} {scripts[n]}")
            pick = ask("Script number (Enter to go back): ", "")
            if pick.isdigit() and 1 <= int(pick) <= len(names):
                name = names[int(pick) - 1]
        elif choice == "4":
            return
        if not name:
            say("  Not available, choose again.")
            continue
        say(f"\n> npm run {name}   (Ctrl+C to stop)\n")
        try:
            subprocess.call([npm, "run", name], cwd=str(project), env=env)
        except KeyboardInterrupt:
            say("\nStopped.")
        if not ask_yes("\nRun something else?", default=False):
            return


# --------------------------------------------------------------------------- #
def main() -> None:
    global ASSUME_YES
    ap = argparse.ArgumentParser(description="Node Runner - per-project Node.js switcher agent")
    ap.add_argument("path", nargs="?", default=".", help="project folder (default: current)")
    ap.add_argument("--node-version", help="force a specific Node version, e.g. 18.19.0")
    ap.add_argument("--yes", action="store_true", help="accept the suggested Node version without asking")
    ap.add_argument("--run", metavar="SCRIPT", help="after install, run this package.json script and exit")
    ap.add_argument("--install-only", action="store_true", help="install packages and exit (no run prompt)")
    args = ap.parse_args()
    ASSUME_YES = args.yes

    project = Path(args.path).resolve()
    say("Node Runner")
    say(f"Project: {project}")

    step("Reading package.json")
    pkg = read_package_json(project)
    spec = project_node_spec(project, pkg)

    step("Finding a matching Node.js release")
    try:
        releases = json.loads(http_get(f"{DIST}/index.json"))
    except Exception as exc:  # noqa: BLE001
        sys.exit(f"Could not reach {DIST}/index.json: {exc}")
    release = resolve_version(spec, releases, args.node_version)
    say(f"Selected Node {release['version']}")

    step("Preparing Node.js")
    home = ensure_node(release)
    bin_dir = node_bin_dir(home)
    r = subprocess.run([shutil.which("node", path=str(bin_dir)) or str(bin_dir / "node"), "--version"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Downloaded Node does not run on this machine: {r.stderr.strip()}")
    say(f"node {r.stdout.strip()} ready at {bin_dir}")

    installer = Installer(project, bin_dir)
    try:
        ok = installer.run()
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
    if not ok:
        sys.exit("Stopped before the install succeeded.")

    pkg = read_package_json(project)  # re-read: it may have changed
    if args.install_only:
        say("Done (install only).")
        return
    if args.run:
        if args.run not in (pkg.get("scripts") or {}):
            sys.exit(f'package.json has no script named "{args.run}"')
        say(f"\n> npm run {args.run}\n")
        sys.exit(subprocess.call([installer.npm, "run", args.run], cwd=str(project),
                                 env=make_env(bin_dir)))
    run_script_menu(project, pkg.get("scripts") or {}, bin_dir, installer.npm)


if __name__ == "__main__":
    main()
