#!/usr/bin/env python3

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "packaging/kernel/prepare-systemcmos.py"


UPSTREAM_PKGBUILD = """\
pkgbase="linux-$_pkgsuffix"
pkgver=7.3.6
pkgrel=3
source=("config")
b2sums=("SKIP")

_package-headers() {
    pkgdesc="Headers"
    depends=(
      "${pkgbase}")
}

prepare() {
    cp ../config .config
    make prepare
}
"""


class KernelPackagingTest(unittest.TestCase):
    def test_generates_split_package_overlay(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            upstream = work / "upstream"
            output = work / "output"
            upstream.mkdir()
            (upstream / "PKGBUILD").write_text(UPSTREAM_PKGBUILD)
            (upstream / "config").write_text("# upstream config\n")

            result = subprocess.run(
                [sys.executable, str(GENERATOR), str(upstream), str(output)],
                text=True,
                capture_output=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            pkgbuild = (output / "PKGBUILD").read_text()
            self.assertIn('pkgbase="linux-cachyos-systemcmos"', pkgbuild)
            self.assertIn(
                '"${pkgbase}=${_kernver}"', pkgbuild
            )
            self.assertIn(
                "scripts/kconfig/merge_config.sh -m .config "
                "../systemcmos-storage.config",
                pkgbuild,
            )
            self.assertIn("systemcmos-per-device-linux-7.3.6.patch", pkgbuild)
            self.assertIn("systemcmos-storage.config", pkgbuild)
            self.assertGreater(
                pkgbuild.index("# OMEN ACPI SystemCMOS overlay"),
                pkgbuild.index('b2sums=("SKIP")'),
            )

            for relative in (
                "patches/systemcmos-per-device-linux-7.3.6.patch",
                "patches/systemcmos-storage.config",
            ):
                source = ROOT / relative
                copied = output / source.name
                digest = hashlib.blake2b(source.read_bytes()).hexdigest()
                self.assertIn(digest, pkgbuild)
                self.assertEqual(copied.read_bytes(), source.read_bytes())

    def test_refuses_unrecognized_recipe(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            upstream = work / "upstream"
            upstream.mkdir()
            (upstream / "PKGBUILD").write_text("pkgbase=unknown\n")

            result = subprocess.run(
                [
                    sys.executable,
                    str(GENERATOR),
                    str(upstream),
                    str(work / "output"),
                ],
                text=True,
                capture_output=True,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("pkgbase assignment", result.stderr)
            self.assertFalse((work / "output").exists())


if __name__ == "__main__":
    unittest.main()
