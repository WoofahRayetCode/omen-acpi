#!/usr/bin/env python3
#
# Copyright (C) 2026 Paolo De Marinis
# SPDX-License-Identifier: GPL-3.0-or-later

"""Prepare a CachyOS kernel recipe for the SystemCMOS split packages."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import sys


PKGBASE = "linux-cachyos-systemcmos"
PKGVER_HEADER_DEPENDENCY = '"${pkgbase}=${_kernver}"'
SOURCE_FILES = (
    Path("patches/systemcmos-per-device-linux-7.3.6.patch"),
    Path("patches/systemcmos-storage.config"),
)


def replace_once(source: str, old: str, new: str, description: str) -> str:
    count = source.count(old)
    if count != 1:
        raise ValueError(
            f"expected exactly one {description} in the upstream PKGBUILD, found {count}"
        )
    return source.replace(old, new, 1)


def replace_headers_dependency(recipe: str) -> str:
    pattern = r'(?m)^(\s+)"\$\{pkgbase\}"\)'
    replacement = rf'\g<1>{PKGVER_HEADER_DEPENDENCY})'
    recipe, count = re.subn(pattern, replacement, recipe)
    if count != 1:
        raise ValueError(
            "expected exactly one headers package dependency in the upstream "
            f"PKGBUILD, found {count}"
        )
    return recipe


def prepare(upstream: Path, output: Path, repository: Path) -> None:
    upstream = upstream.resolve()
    output = output.resolve()
    repository = repository.resolve()

    pkgbuild = upstream / "PKGBUILD"
    if not pkgbuild.is_file() or pkgbuild.is_symlink():
        raise ValueError(f"{pkgbuild} is missing or unsafe")
    if output == upstream or upstream in output.parents:
        raise ValueError("output must not be inside the upstream recipe")
    if output.exists():
        raise ValueError(f"output already exists: {output}")

    recipe = pkgbuild.read_text(encoding="utf-8")
    recipe = replace_once(
        recipe,
        'pkgbase="linux-$_pkgsuffix"',
        f'pkgbase="{PKGBASE}"',
        "CachyOS pkgbase assignment",
    )
    recipe = replace_once(
        recipe,
        "    cp ../config .config",
        "    cp ../config .config\n"
        "    scripts/kconfig/merge_config.sh -m .config "
        "../systemcmos-storage.config",
        "configuration copy",
    )
    recipe = replace_headers_dependency(recipe)
    insertion = """\

# OMEN ACPI SystemCMOS overlay
source+=(
    "systemcmos-per-device-linux-7.3.6.patch"
    "systemcmos-storage.config"
)
b2sums+=(
    "{patch_b2sum}"
    "{storage_b2sum}"
)
"""
    if "# OMEN ACPI SystemCMOS overlay" in recipe:
        raise ValueError("the upstream recipe already contains the SystemCMOS overlay")
    if "prepare() {" not in recipe or "b2sums=(" not in recipe:
        raise ValueError("could not find the expected upstream PKGBUILD variables")

    copied_files: dict[Path, str] = {}
    for relative in SOURCE_FILES:
        source = repository / relative
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"{source} is missing or unsafe")
        copied_files[source] = hashlib.blake2b(source.read_bytes()).hexdigest()

    overlay = insertion.format(
        patch_b2sum=copied_files[repository / SOURCE_FILES[0]],
        storage_b2sum=copied_files[repository / SOURCE_FILES[1]],
    )
    recipe = recipe.rstrip() + "\n" + overlay

    output.mkdir(parents=True)
    try:
        unsafe_symlink = next(
            (path for path in upstream.rglob("*") if path.is_symlink()), None
        )
        if unsafe_symlink is not None:
            raise ValueError(f"upstream recipe contains unsafe symlink: {unsafe_symlink}")
        for entry in upstream.iterdir():
            destination = output / entry.name
            if entry.is_dir():
                shutil.copytree(entry, destination, symlinks=False)
            else:
                shutil.copy2(entry, destination)

        (output / "PKGBUILD").write_text(recipe, encoding="utf-8")
        for relative in SOURCE_FILES:
            shutil.copy2(repository / relative, output / relative.name)
        shutil.copy2(Path(__file__).with_name("README.md"), output / "OMEN-README.md")
    except BaseException:
        shutil.rmtree(output)
        raise


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create a linux-cachyos-systemcmos split-package recipe from an "
            "upstream CachyOS linux-cachyos recipe."
        )
    )
    parser.add_argument(
        "upstream", type=Path, help="directory containing CachyOS PKGBUILD and config"
    )
    parser.add_argument("output", type=Path, help="new output recipe directory")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repository = Path(__file__).resolve().parents[2]
    try:
        prepare(args.upstream, args.output, repository)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(
        f"prepared {PKGBASE} and {PKGBASE}-headers recipe in {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
