"""Fail on undeclared source, stale tracked files, or package entry-point drift."""

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/atrium_client"
LAYOUT = json.loads((ROOT / "source-layout.json").read_text(encoding="utf-8"))
ERRORS = []


def check_set(label, actual, expected):
    extra = sorted(actual - expected)
    missing = sorted(expected - actual)
    if extra or missing:
        ERRORS.append(f"{label}: undeclared={extra}, missing={missing}")


modules = set(LAYOUT["package_modules"])
resources = set(LAYOUT["package_resources"])
tests = set(LAYOUT["test_modules"])
check_set("package modules", {p.name for p in PACKAGE.glob("*.py")}, modules)
check_set("package resources", {p.name for p in PACKAGE.glob("*.mjs")}, resources)
check_set("test modules", {p.name for p in (ROOT / "tests").glob("test_*.py")}, tests)

expected = set(LAYOUT["repository_files"])
expected |= {f"src/atrium_client/{name}" for name in modules | resources}
expected |= {f"tests/{name}" for name in tests}
tracked = set(subprocess.check_output(["git", "ls-files", "--cached"], cwd=ROOT,
                                      text=True).splitlines())
check_set("tracked files", tracked, expected)

project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
version_match = re.search(r'^__version__ = "([^"]+)"$', (PACKAGE / "__init__.py").read_text(), re.M)
if not version_match or version_match.group(1) != project["project"]["version"]:
    ERRORS.append("Package version differs from pyproject.toml")

if project["project"]["scripts"].get("atrium") != "atrium_client.cli:main":
    ERRORS.append("CLI entry point is not the canonical client CLI")
if set(project["tool"]["setuptools"]["package-data"].get("atrium_client", [])) != resources:
    ERRORS.append("Packaged resources do not match source-layout.json")

for relative in tracked:
    path = ROOT / relative
    if path.suffix not in {".py", ".mjs", ".md", ".toml", ".json", ".yml"}:
        continue
    content = path.read_text(encoding="utf-8", errors="replace")
    if re.search(r"[A-Za-z]:[/\\](?:Users|workspace)[/\\]", content, re.I):
        ERRORS.append(f"machine-specific path in {relative}")

if ERRORS:
    print("Source boundary check failed:\n" + "\n".join(f"- {error}" for error in ERRORS),
          file=sys.stderr)
    sys.exit(1)
print(f"Source boundary check passed: {len(modules)} modules, "
      f"{len(resources)} resource, {len(tests)} test files")
