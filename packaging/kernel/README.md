# SystemCMOS kernel packaging recipe

The kernel recipe is intentionally an overlay on CachyOS's
`linux-cachyos` package recipe. That keeps its source, configuration, compiler,
module signing and package-maintenance logic current without copying the full
upstream PKGBUILD into this repository.

Start with the matching `linux-cachyos` package directory for the Linux version
being tested. The directory must contain its `PKGBUILD`, `config` and any other
local source files required by that recipe. From the toolkit checkout, run:

```bash
python3 packaging/kernel/prepare-systemcmos.py \
  /path/to/linux-cachyos \
  /path/to/output/linux-cachyos-systemcmos
cd /path/to/output/linux-cachyos-systemcmos
makepkg -s
```

The generator refuses to reuse an existing output directory. It copies the
upstream recipe, renames the split packages to `linux-cachyos-systemcmos` and
`linux-cachyos-systemcmos-headers`, applies
`systemcmos-per-device-linux-7.3.6.patch`, and merges
`systemcmos-storage.config` into the CachyOS config.

The CachyOS headers packaging path is retained. It installs the configured and
generated kernel files, `Module.symvers`, tool binaries and headers below
`/usr/lib/modules/<kernel-release>/build`. The generated headers package depends
on the exact matching SystemCMOS kernel package version, so install both
artifacts in the same Pacman transaction:

```bash
sudo pacman -U \
  linux-cachyos-systemcmos-<pkgver>-<pkgrel>-x86_64.pkg.tar.zst \
  linux-cachyos-systemcmos-headers-<pkgver>-<pkgrel>-x86_64.pkg.tar.zst
```

Install any DKMS packages after the kernel and headers packages are present.
The `linux-cachyos` and `linux-cachyos-systemcmos` packages intentionally
coexist, so the normal stock entries remain available for recovery. Follow the
[verification commands](../../patches/README.md#enable-dkms-modules) after
booting the custom kernel.

The overlay verifies the expected CachyOS PKGBUILD anchors before changing
anything. If CachyOS restructures its recipe, update the overlay rather than
silently producing an incomplete kernel or headers package.
