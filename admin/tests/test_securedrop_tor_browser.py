import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "bin/securedrop-tor-browser"
SOURCE_ONION = "a" * 56 + ".onion"
JOURNALIST_ONION = "b" * 56 + ".onion"
DOCS = {
    "Title": "SecureDrop Documentation",
    "URL": "http://dftlffjdogaragaxkc6jqxpo77s7rrngimyoq7uuq3clowhmttblcoyd.onion",
    "Placement": "toolbar",
}


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    (tmp_path / ".config/securedrop-admin").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "torbrowser-launcher"
    # Records its arguments and tor env vars
    stub.write_text(
        '#!/bin/sh\necho "torbrowser-launcher $@"\n'
        'echo "$TOR_PROVIDER $TOR_SOCKS_HOST $TOR_SOCKS_PORT"\n'
    )
    stub.chmod(0o755)
    return {**os.environ, "HOME": str(tmp_path), "PATH": f"{bindir}:{os.environ['PATH']}"}


def configure(env: dict[str, str], source: str | None, journalist: str | None) -> None:
    config = Path(env["HOME"]) / ".config/securedrop-admin"
    if source is not None:
        (config / "app-sourcev3-ths").write_text(f"{source}\n")
    if journalist is not None:
        (config / "app-journalist.auth_private").write_text(
            f"{journalist}:descriptor:x25519:SECRET\n"
        )


def run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], env=env, capture_output=True, text=True, check=False
    )


def policies(env: dict[str, str]) -> dict:
    path = (
        Path(env["HOME"])
        / ".local/share/torbrowser/tbb"
        / platform.machine()
        / "tor-browser/Browser/distribution/policies.json"
    )
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    return json.loads(path.read_text())["policies"]


def test_launches_torbrowser_launcher_with_system_tor(env: dict[str, str]) -> None:
    result = run(env, "--verbose")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "torbrowser-launcher --verbose",
        "none 127.0.0.1 9050",
    ]


def test_docs_bookmark_by_default(env: dict[str, str]) -> None:
    result = run(env)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert policies(env) == {"DisplayBookmarksToolbar": "always", "Bookmarks": [DOCS]}


def test_interface_bookmarks(env: dict[str, str]) -> None:
    configure(env, source=SOURCE_ONION, journalist=JOURNALIST_ONION[:56])
    result = run(env)
    assert result.returncode == 0, result.stderr
    assert policies(env)["Bookmarks"] == [
        {"Title": "Source Interface", "URL": f"http://{SOURCE_ONION}", "Placement": "toolbar"},
        {
            "Title": "Journalist Interface",
            "URL": f"http://{JOURNALIST_ONION}",
            "Placement": "toolbar",
        },
        DOCS,
    ]


def test_bookmarks_updated_on_each_launch(env: dict[str, str]) -> None:
    run(env)
    assert policies(env)["Bookmarks"] == [DOCS]
    configure(env, source=SOURCE_ONION, journalist=None)
    run(env)
    assert [b["Title"] for b in policies(env)["Bookmarks"]] == [
        "Source Interface",
        "SecureDrop Documentation",
    ]


def test_invalid_onion_is_skipped(env: dict[str, str]) -> None:
    configure(env, source="nope", journalist="tooshort")
    result = run(env)
    assert result.returncode == 0, result.stderr
    assert "could not parse a valid journalist onion" in result.stderr
    assert policies(env)["Bookmarks"] == [DOCS]
