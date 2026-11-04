#!/usr/bin/env python3
"""mason-doctor - check and repair the mason store(s) used by Neovim.

Discovers every Neovim mason store under ~/.local/share/*/mason (e.g. nvim,
nvim-general) and verifies, per installed package:

  * integrity  - npm packages have node_modules, pypi packages have venv
  * symlinks   - every bin/ and share/ link recorded in the receipt resolves
  * hygiene    - no stale (dangling, unowned) links, no dirs without a receipt

COMMANDS
  check   report problems (default)
  fix     relink what is relinkable, reinstall what is broken
  reset   reinstall every installed package

Broken packages are reinstalled through a headless nvim (`:MasonInstall`),
waiting on the per-profile mason.log for the result.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

VERSION = "1.0.0"
SCRIPT_NAME = os.path.basename(sys.argv[0]) or "mason-doctor"

# === Colors ===
if sys.stdout.isatty():
    RED = "\033[0;31m"
    GREEN = "\033[0;32m"
    YELLOW = "\033[1;33m"
    BLUE = "\033[0;34m"
    CYAN = "\033[0;36m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RESET = "\033[0m"
else:
    RED = GREEN = YELLOW = BLUE = CYAN = BOLD = DIM = RESET = ""


def info(msg):
    print(f"{BLUE}::{RESET} {msg}")


def warn(msg):
    print(f"{YELLOW}⚠{RESET}  {msg}")


def error(msg):
    print(f"{RED}✗{RESET}  {msg}", file=sys.stderr)


def success(msg):
    print(f"{GREEN}✓{RESET}  {msg}")


HOME = Path.home()
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share"))
STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local" / "state"))


def pretty(path) -> str:
    s = str(path)
    h = str(HOME)
    if s == h:
        return "~"
    if s.startswith(h + os.sep):
        return "~" + s[len(h):]
    return s


# === Discovery / inspection ===

def resolve_nvim():
    candidate = os.environ.get("NVIM_BIN") or shutil.which("nvim")
    if candidate:
        return candidate
    for fallback in (HOME / ".local/share/mise/shims/nvim", HOME / ".local/bin/nvim"):
        if os.access(fallback, os.X_OK):
            return str(fallback)
    return None


def discover_profiles():
    profiles = []
    if DATA_HOME.is_dir():
        for d in sorted(DATA_HOME.glob("*/mason")):
            if (d / "packages").is_dir() or (d / "bin").is_dir():
                profiles.append(d.parent.name)
    return profiles


def read_receipt(pkg_dir: Path):
    try:
        return json.loads((pkg_dir / "mason-receipt.json").read_text())
    except Exception:
        return None


def link_ok(link: Path, target: Path) -> bool:
    return (
        link.is_symlink()
        and target.exists()
        and os.path.realpath(link) == os.path.realpath(target)
    )


def source_kind(receipt) -> str:
    src = (receipt.get("source") or {}).get("id") or ""
    if "pkg:npm/" in src:
        return "npm"
    if "pkg:pypi/" in src:
        return "pypi"
    return "other"


def scan(mason: Path) -> dict:
    packages_dir = mason / "packages"
    bin_dir = mason / "bin"
    share_dir = mason / "share"

    sr = {
        "mason": mason,
        "bin_dir": bin_dir,
        "share_dir": share_dir,
        "installed": [],   # names with a receipt
        "dirs": {},        # name -> package dir
        "kinds": {},       # name -> npm|pypi|other
        "links": {},       # name -> {"bin": [(name, rel)], "share": [(dst, rel)]}
        "issues": {},      # name -> [issue, ...]
        "relink": {},      # name -> [(kind, link_name, rel)]
        "stale": [],       # dangling links not owned by an installed package
        "orphans": [],     # (name, dir) without a receipt
    }

    receipted = {}
    if packages_dir.is_dir():
        for pkg_dir in sorted(packages_dir.iterdir()):
            if not pkg_dir.is_dir():
                continue
            receipt = read_receipt(pkg_dir)
            if receipt is None:
                sr["orphans"].append((pkg_dir.name, pkg_dir))
                continue
            receipted[pkg_dir.name] = (pkg_dir, receipt)
            sr["installed"].append(pkg_dir.name)
            sr["dirs"][pkg_dir.name] = pkg_dir
            sr["kinds"][pkg_dir.name] = source_kind(receipt)
            links = receipt.get("links") or {}
            sr["links"][pkg_dir.name] = {
                "bin": list((links.get("bin") or {}).items()),
                "share": list((links.get("share") or {}).items()),
            }

    # integrity + broken targets
    for name, (pkg_dir, _receipt) in receipted.items():
        issues = []
        if sr["kinds"][name] == "npm" and not (pkg_dir / "node_modules").is_dir():
            issues.append("integrity:missing node_modules")
        if sr["kinds"][name] == "pypi" and not (pkg_dir / "venv").is_dir():
            issues.append("integrity:missing venv")
        for bname, rel in sr["links"][name]["bin"]:
            if not (pkg_dir / rel).exists():
                issues.append(f"bin:{bname}")
        for dst, rel in sr["links"][name]["share"]:
            if not (pkg_dir / rel).exists():
                issues.append(f"share:{dst}")
        if issues:
            sr["issues"][name] = issues

    # relinkable (files intact, links wrong/missing)
    for name, (pkg_dir, _receipt) in receipted.items():
        if name in sr["issues"]:
            continue
        bad = []
        for bname, rel in sr["links"][name]["bin"]:
            if not link_ok(bin_dir / bname, pkg_dir / rel):
                bad.append(("bin", bname, rel))
        for dst, rel in sr["links"][name]["share"]:
            if not link_ok(share_dir / dst, pkg_dir / rel):
                bad.append(("share", dst, rel))
        if bad:
            sr["relink"][name] = bad

    def owner_pkg(link: Path):
        marker = "/packages/"
        try:
            raw = os.readlink(link)
        except OSError:
            return None
        if marker in raw:
            return raw.split(marker, 1)[1].split("/", 1)[0]
        resolved = os.path.realpath(link)
        if marker in resolved:
            return resolved.split(marker, 1)[1].split("/", 1)[0]
        return None

    for base in (bin_dir, share_dir):
        if not base.is_dir():
            continue
        for root, dirs, files in os.walk(base):
            for entry in list(dirs) + list(files):
                p = Path(root) / entry
                if p.is_symlink() and not p.exists():
                    owner = owner_pkg(p)
                    if owner is None or owner not in receipted:
                        sr["stale"].append(p)

    return sr


def build_plan(sr: dict, scope: str) -> dict:
    if scope == "all":
        targets = sorted(sr["installed"])
    else:
        targets = sorted(n for n in sr["installed"] if n in sr["issues"])

    plan = {"rm_pkgs": [], "rm_links": [], "relinks": [], "installs": []}
    for name in targets:
        plan["rm_pkgs"].append((name, sr["dirs"][name]))
        for bname, _rel in sr["links"][name]["bin"]:
            plan["rm_links"].append(sr["bin_dir"] / bname)
        for dst, _rel in sr["links"][name]["share"]:
            plan["rm_links"].append(sr["share_dir"] / dst)
        plan["installs"].append((name, sr["kinds"][name]))

    if scope != "all":
        for name in sorted(sr["relink"]):
            for kind, lname, rel in sr["relink"][name]:
                link = (sr["bin_dir"] if kind == "bin" else sr["share_dir"]) / lname
                target = sr["dirs"][name] / rel
                plan["relinks"].append((link, target, os.path.relpath(target, start=link.parent)))

    for p in sr["stale"]:
        plan["rm_links"].append(p)
    for name, pdir in sr["orphans"]:
        plan["rm_pkgs"].append((name, pdir))
    return plan


# === Reporting ===

def print_check(app: str, sr: dict, verbose: bool) -> bool:
    installed = len(sr["installed"])
    broken = len(sr["issues"])
    relinkable = len(sr["relink"])
    stale = len(sr["stale"])
    orphan = len(sr["orphans"])

    print()
    info(f"profile {BOLD}{app}{RESET}  {DIM}{pretty(sr['mason'])}{RESET}")
    print(
        f"    installed: {installed}    broken: {RED}{broken}{RESET}    "
        f"relinkable: {relinkable}    stale links: {stale}    incomplete: {orphan}"
    )
    for name in sorted(sr["issues"]):
        detail = "; ".join(sr["issues"][name])
        print(f"    {RED}✗{RESET} reinstall:  {name}  {DIM}({detail}){RESET}")
    for name in sorted(sr["relink"]):
        detail = "; ".join(f"{k}:{n}" for k, n, _ in sr["relink"][name])
        print(f"    {YELLOW}→{RESET} relink:     {name}  {DIM}({detail}){RESET}")
    for p in sr["stale"]:
        print(f"    {YELLOW}⚠{RESET} stale link: {pretty(p)}")
    for name, pdir in sr["orphans"]:
        print(f"    {YELLOW}⚠{RESET} incomplete package dir: {name}  {DIM}({pretty(pdir)}){RESET}")

    if verbose:
        for name in sorted(sr["installed"]):
            if name not in sr["issues"] and name not in sr["relink"]:
                print(f"    {GREEN}✓{RESET} {name}")

    if broken + relinkable + stale + orphan == 0:
        success(f"all {installed} package(s) healthy")
        return True
    return False


# === Installing ===

def terminate(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def run_installs(app: str, names, timeout: int, nvim_bin: str) -> bool:
    if not names:
        return True
    log_path = STATE_HOME / app / "mason.log"
    start_line = 0
    if log_path.exists():
        start_line = len(log_path.read_text(errors="replace").splitlines())

    lua = "vim.cmd('MasonInstall %s')" % " ".join(names)
    info(f"asking nvim to install: {CYAN}{' '.join(names)}{RESET}")

    env = {**os.environ, "NVIM_APPNAME": app}
    proc = subprocess.Popen(
        [nvim_bin, "--headless", f"+lua {lua}", f"+sleep {timeout}", "+qa!"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    failed = 0
    try:
        deadline = time.monotonic() + timeout
        while True:
            text = ""
            if log_path.exists():
                lines = log_path.read_text(errors="replace").splitlines()
                text = "\n".join(lines[start_line:])
            done = 0
            failed = 0
            for name in names:
                if f"Installation succeeded for Package(name={name})" in text:
                    done += 1
                elif f"Installation failed for Package(name={name})" in text:
                    done += 1
                    failed += 1
            if done >= len(names):
                break
            if time.monotonic() > deadline:
                warn(f"timed out waiting for installs — see {pretty(log_path)}")
                break
            time.sleep(2)
    finally:
        terminate(proc)

    if failed:
        warn(f"{failed} install(s) failed — see {pretty(log_path)}")
        return False
    return True


# === Repair ===

def run_fix(app: str, sr: dict, scope: str, ns, nvim_bin) -> bool:
    plan = build_plan(sr, scope)
    n_actions = (
        len(plan["rm_pkgs"]) + len(plan["rm_links"])
        + len(plan["relinks"]) + len(plan["installs"])
    )
    if n_actions == 0:
        print()
        success(f"profile {BOLD}{app}{RESET}: nothing to repair")
        return True

    if plan["installs"] and not ns.dry_run:
        if not nvim_bin:
            error("nvim not found — required to reinstall packages.")
            return False
        if any(kind == "npm" for _n, kind in plan["installs"]):
            npm = shutil.which("npm")
            if npm is None or subprocess.run(
                [npm, "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ).returncode != 0:
                error("npm is broken — fix node first (e.g. 'mise install node --force').")
                return False

    print()
    info(
        f"profile {BOLD}{app}{RESET}: repairing "
        f"({len(plan['installs'])} reinstall, {len(plan['relinks'])} relink, "
        f"{len(plan['rm_links'])} link cleanup, {len(plan['rm_pkgs'])} dir cleanup)"
    )

    if ns.dry_run:
        for _name, path in plan["rm_pkgs"]:
            print(f"    {DIM}[plan]{RESET} remove package dir: {pretty(path)}")
        for link in plan["rm_links"]:
            print(f"    {DIM}[plan]{RESET} remove link:        {pretty(link)}")
        for link, _target, _rel in plan["relinks"]:
            print(f"    {DIM}[plan]{RESET} relink:             {pretty(link)}")
        for name, _kind in plan["installs"]:
            print(f"    {DIM}[plan]{RESET} reinstall:          {name}")
        return False

    for _name, path in plan["rm_pkgs"]:
        try:
            shutil.rmtree(path)
        except OSError as exc:
            warn(f"could not remove {pretty(path)}: {exc}")
        else:
            success(f"removed: {pretty(path)}")
    for link in plan["rm_links"]:
        try:
            link.unlink(missing_ok=True)
        except OSError as exc:
            warn(f"could not remove {pretty(link)}: {exc}")
    for link, _target, rel in plan["relinks"]:
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            link.unlink(missing_ok=True)
        except OSError:
            pass
        link.symlink_to(rel)
        success(f"relinked: {pretty(link)}")

    run_installs(app, [n for n, _k in plan["installs"]], ns.timeout, nvim_bin)

    if not print_check(app, scan(sr["mason"]), ns.verbose):
        warn(f"profile {BOLD}{app}{RESET} still has issues.")
        return False
    success(f"profile {BOLD}{app}{RESET}: repaired")
    return True


# === CLI ===

def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog=SCRIPT_NAME,
        description="Check and repair the mason store(s) used by Neovim.",
        epilog=(
            "examples:\n"
            f"  {SCRIPT_NAME}                      check all profiles\n"
            f"  {SCRIPT_NAME} check nvim-general   check one profile\n"
            f"  {SCRIPT_NAME} fix --dry-run        preview repairs\n"
            f"  {SCRIPT_NAME} fix                  repair broken packages\n"
            f"  {SCRIPT_NAME} reset -y             full reinstall, no prompt\n"
            "\n"
            "exit status: 0 healthy / repaired, 1 issues found or repair incomplete\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "args", nargs="*", metavar="[COMMAND] [PROFILE...]",
        help="COMMAND: check (default) | fix | reset; PROFILE: store name under ~/.local/share",
    )
    parser.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    parser.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt for reset")
    parser.add_argument("-v", "--verbose", action="store_true", help="list every package in check output")
    parser.add_argument(
        "--timeout", type=int, default=600, metavar="SEC",
        help="max seconds to wait for a reinstall batch (default: 600)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    ns, extras = parser.parse_known_args(argv)
    bad = [x for x in extras if x.startswith("-")]
    if bad:
        parser.error("unrecognized arguments: %s" % " ".join(bad))
    ns.args = list(ns.args) + [x for x in extras if not x.startswith("-")]
    return ns


def confirm(prompt: str) -> bool:
    try:
        with open("/dev/tty") as tty:
            tty.write(prompt)
            tty.flush()
            answer = tty.readline().strip().lower()
    except OSError:
        return False
    return answer in ("y", "yes")


def main(argv=None) -> int:
    ns = parse_args(argv if argv is not None else sys.argv[1:])
    if ns.timeout <= 0:
        error("--timeout must be a positive number of seconds.")
        return 1

    command = "check"
    items = list(ns.args)
    cmd_tokens = [x for x in items if x in ("check", "fix", "reset")]
    if len(cmd_tokens) == 1:
        command = cmd_tokens[0]
        items.remove(command)
    elif len(cmd_tokens) > 1:
        error("specify only one command (got: %s)" % ", ".join(cmd_tokens))
        return 1
    profile_filter = items

    nvim_bin = resolve_nvim()

    all_profiles = discover_profiles()
    if not all_profiles:
        error(f"no mason profiles found under {pretty(DATA_HOME)}/*/mason")
        return 1

    profiles = all_profiles
    if profile_filter:
        profiles = []
        for wanted in profile_filter:
            if wanted not in all_profiles:
                error(f"profile '{wanted}' not found (available: {', '.join(all_profiles)})")
                return 1
            profiles.append(wanted)

    if command == "reset" and not ns.dry_run and not ns.yes:
        print()
        warn(
            f"{BOLD}reset{RESET} will remove and reinstall every mason package in: "
            f"{CYAN}{' '.join(profiles)}{RESET}"
        )
        if not confirm("    Continue? [y/N] "):
            print()
            info("aborted, nothing was changed")
            return 0

    exit_code = 0
    found_issues = False
    for app in profiles:
        mason = DATA_HOME / app / "mason"
        sr = scan(mason)
        if command == "check":
            if not print_check(app, sr, ns.verbose):
                exit_code = 1
                found_issues = True
        else:
            scope = "all" if command == "reset" else "issues"
            if not run_fix(app, sr, scope, ns, nvim_bin):
                exit_code = 1

    if command == "check" and found_issues:
        print()
        info(f"run '{SCRIPT_NAME} fix' to repair")

    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print()
        warn("Interrupted.")
        sys.exit(130)
