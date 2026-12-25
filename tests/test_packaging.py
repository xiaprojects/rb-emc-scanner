# This file is part of RB.
#
# Copyright (C) 2026 XIAPROJECTS SRL
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, version 3.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""The DEB and the OTA package, built from this tree. Rules: rb-platform docs/packaging.md."""

import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from rbemc import __version__

ROOT = Path(__file__).resolve().parents[1]
NUMBER = (ROOT / "ota" / "rbemcscanner.version").read_text().strip()

pytestmark = pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="needs dpkg-deb")


def run(*command, cwd=None, env=None):
    return subprocess.run([str(c) for c in command], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist")
    deb = Path(run(ROOT / "packaging" / "build_deb.sh", out).splitlines()[-1])
    return deb, Path(run(ROOT / "ota" / "build_ota.sh", deb, out))


@pytest.fixture(scope="module")
def ota_files(built):
    with tarfile.open(built[1]) as tar:
        return {m.name: m for m in tar.getmembers()}


@pytest.fixture
def copy(tmp_path):
    """The parts of the tree that the build reads, free to be broken."""
    for name in ("rbemc", "ota", "packaging"):
        shutil.copytree(ROOT / name, tmp_path / name)
    return tmp_path


def refused(*command):
    result = subprocess.run([str(c) for c in command], capture_output=True, text=True)
    assert result.returncode != 0
    return result.stderr


def test_file_names(built):
    deb, ota = built
    assert deb.name == f"rb-emc-scanner-{__version__}-all.deb"
    assert re.fullmatch(rf"rbemcscanner-{NUMBER}-\d{{8}}\.tgz", ota.name)


def test_the_ota_number_is_one_whole_number():
    assert re.fullmatch(r"[0-9]+", NUMBER)


def test_control(built):
    assert run("dpkg-deb", "-f", built[0], "Version") == __version__
    assert run("dpkg-deb", "-f", built[0], "Architecture") == "all"
    depends = run("dpkg-deb", "-f", built[0], "Depends")
    assert all(p in depends for p in ("python3-numpy", "python3-jsonschema", "rtl-sdr"))


def test_both_packages_hold_every_file_of_the_program(built, ota_files):
    source = {f"opt/addons/rb-emc-scanner/{p.relative_to(ROOT)}"
              for p in (ROOT / "rbemc").rglob("*")
              if p.suffix in (".py", ".json") or p.parent.name == "web"}
    assert {f"opt/addons/rb-emc-scanner/rbemc/web/{n}"
            for n in ("index.html", "app.js", "style.css")} <= source
    assert source <= set(ota_files)
    extra = {"usr/bin/rbemc", "opt/stratux/rbemcscanner.version",
             "usr/share/doc/rb-emc-scanner/copyright"}
    assert set(ota_files) == source | extra
    listing = run("dpkg-deb", "-c", built[0]).splitlines()
    assert {x.split(maxsplit=5)[5][2:] for x in listing if x[0] != "d"} == set(ota_files)


def test_the_files_belong_to_root(built, ota_files):
    assert all(x.split()[1] == "root/root" for x in run("dpkg-deb", "-c", built[0]).splitlines())
    assert all((m.uid, m.gid) == (0, 0) for m in ota_files.values())


def test_the_ota_package_has_no_folders_and_no_settings(ota_files):
    assert all(m.isfile() for m in ota_files.values())
    assert not [n for n in ota_files if n.startswith(("boot/", "/")) or "settings" in n]


def test_the_installed_program_runs_from_any_folder(built, tmp_path):
    run("dpkg-deb", "-x", built[0], tmp_path / "root")
    launcher = (tmp_path / "root/usr/bin/rbemc").read_text()
    arguments = re.search(r"exec /usr/bin/python3 (.*) \"\$@\"", launcher).group(1).split()
    trap = tmp_path / "here"
    trap.mkdir()
    (trap / "json.py").write_text("raise SystemExit('the wrong json')")
    import sys
    env = os.environ | {"PYTHONPATH": str(tmp_path / "root/opt/addons/rb-emc-scanner")}
    out = run(sys.executable, *arguments, "--version", cwd=trap, env=env)
    assert out == f"rb-emc-scanner {__version__}"
    assert not list((tmp_path / "root").rglob("__pycache__"))


def test_a_number_that_is_not_whole_is_refused(built, copy):
    (copy / "ota" / "rbemcscanner.version").write_text("0.1.0\n")
    assert "not a whole number" in refused(copy / "ota" / "build_ota.sh", built[0], copy)


def test_a_deb_with_another_number_is_refused(built, copy):
    (copy / "ota" / "rbemcscanner.version").write_text(f"{int(NUMBER) + 1}\n")
    assert "ota/ has" in refused(copy / "ota" / "build_ota.sh", built[0], copy)


def test_a_release_tag_must_match_the_program(copy):
    git = ("git", "-C", copy, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
           "-c", "commit.gpgsign=false")
    run("git", "init", "-q", copy)
    run(*git, "commit", "-q", "--allow-empty", "-m", "x")
    run(*git, "tag", "v99.0")
    assert "tagged v99.0" in refused(copy / "packaging" / "build_deb.sh", copy / "out")
    run(*git, "tag", f"v{__version__}")
    run(copy / "packaging" / "build_deb.sh", copy / "out")


def test_ci_builds_both_on_every_branch():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert 'branches: ["**"]' in ci and "paths" not in ci
    assert "packaging/build_deb.sh" in ci and "ota/build_ota.sh" in ci
    assert "if-no-files-found: error" in ci
