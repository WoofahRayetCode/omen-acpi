# Patch variants

The stock variants answer two different questions. The first asks whether the
reference firmware's existing discrete-GPU power-off path can be invoked during
S5 shutdown. The second asks whether two out-of-bounds reads in `WQBZ` can be
prevented while preserving the method's original zero-terminated copy.

The S5 transformation is common to `s5` and `combined`. The WQBZ transformation is
present only in Combined; it is not treated as part of the shutdown root cause.
An experimental third variant, `s5-vfio`, exists for VFIO/Looking Glass hosts.

The repository applies these rules to a DSDT extracted locally from the target
machine. It does not distribute an HP firmware table or a compiled AML file.

All variants require the exact original structural anchors from the reference
firmware and fail closed if their expected occurrence counts differ.

## The firmware path used by the S5 change

When ACPI prepares an orderly S5 transition, `_PTS` receives `Arg0 == 5`. In the
reference SSDT, `PEGP._PS3()` reaches the GPU power resource only through the
branch guarded by `OMPR == 0x03`. That branch calls `PG00._OFF()`.

The intended sequence is therefore not an arbitrary pair of ACPI operations:

```text
_PTS(5) → OMPR = 3 → PEGP._PS3() → PG00._OFF()
```

The names have distinct roles:

| Name | Role in the reference firmware |
| --- | --- |
| `_PTS(5)` | system method executed while preparing the S5 soft-off state |
| `PEGP` | ACPI device representing the discrete GPU |
| `OMPR` | firmware variable tested by `PEGP._PS3()`; the relevant branch requires `0x03` |
| `PEGP._PS3()` | firmware device-power method that contains the guarded call to the power resource |
| `PG00._OFF()` | power-resource method whose body performs the GPU power-off sequence when its own guards pass |
| `NVDE` | one guard read by `PG00._OFF()`; stock `s5`/`combined` do not write it; experimental `s5-vfio` does |

## `s5`: NVIDIA S5 power-off

OEM revision: `0x0107200A`

The S5-only variant extends `_PTS` after the original firmware preparation calls
and only when `Arg0 == 5`. The inserted operations are:

```asl
If (LEqual (Arg0, 0x05))
{
    If (CondRefOf (\_SB.PCI0.GPP0.PEGP.OMPR))
    {
        If (CondRefOf (\_SB.PCI0.GPP0.PEGP._PS3))
        {
            Store (0x03, \_SB.PCI0.GPP0.PEGP.OMPR)
            \_SB.PCI0.GPP0.PEGP._PS3 ()
        }
    }
}
```

This is intentionally identical to the operation sequence in the original
machine-tested standalone installers. It preserves the firmware's `_PS3` guard
and power-resource path, does not write `NVDE`, does not call `PG00._OFF()`
directly, and does not change suspend or runtime power management.

The `CondRefOf` checks preserve the call only when both referenced objects are
available at runtime. Before compilation, the builder separately requires the
exact reference headers, `_PTS` structure and occurrence counts; these runtime
guards are not used as a substitute for structural verification.

## `combined`: S5 plus WQBZ buffer bounds

OEM revision: `0x0107200B`

The combined variant includes the complete S5 transformation above and also
changes exactly two loops in `WQBZ`. The original loops test a buffer element
before proving that `Local5` is within the `BF01` buffer:

- `BF01` is the source buffer;
- `Local5` is the method-local source index;
- `Local1` is the destination index;
- `Local3` holds the current byte before it is stored in `N005`.

They are ordinary AML method-local variables. In particular, `Local5` is not a
register, a pointer stored elsewhere or part of the error message.

```asl
While (LNotEqual (DerefOf (Index (BF01, Local5)), Zero))
{
    Store (DerefOf (Index (BF01, Local5)), Local3)
    Store (Local3, Index (N005, Local1))
    Increment (Local5)
    Increment (Local1)
}
```

The bounded form checks `Local5 < SizeOf(BF01)` first and preserves the original
zero-terminated behaviour:

```asl
While (LLess (Local5, SizeOf (BF01)))
{
    If (LEqual (DerefOf (Index (BF01, Local5)), Zero))
    {
        Break
    }

    Store (DerefOf (Index (BF01, Local5)), Local3)
    Store (Local3, Index (N005, Local1))
    Increment (Local5)
    Increment (Local1)
}
```

This prevents the observed `AE_AML_BUFFER_LIMIT` access at index `0x32` of a
`0x32`-byte buffer: the last valid index is `0x31`. Checking
`Local5 < SizeOf(BF01)` before dereferencing makes the valid range explicit,
while the inner zero test retains the original termination rule. The WQBZ
change is independent of the shutdown fix; the combined variant exists so both
corrections can be tested together without misrepresenting them as one root
cause.

## What the builder proves before packaging

The transformation is accepted only when the source contains the expected
reference header, one target `_PTS` body and exactly two original WQBZ loops in
the `WQBZ` method. The builder then checks that:

1. the S5 operations occur once, inside `_PTS`, and in the required order;
2. S5-only retains the two original WQBZ loops;
3. Combined replaces exactly those two loops and no lookalike outside `WQBZ`;
4. the selected variant and OEM revision agree;
5. `iasl` produces an AML table with the expected header and checksum;
6. decompiling that AML reconstructs the required operations and loop
   semantics.

These are structural and round-trip guarantees about the generated table. The
real-hardware observations and their limits are recorded separately in
[`../docs/validation.md`](../docs/validation.md).

## `s5-vfio`: experimental VFIO / Looking Glass path

OEM revision: `0x0107200C`

This variant is for hosts that keep the discrete NVIDIA GPU permanently bound to
`vfio-pci` (Looking Glass / GPU passthrough). In that configuration the host
NVIDIA driver never runs, so it never arms `NVDE`, and the stock S5 sequence
reaches `PG00._OFF()` only to return immediately.

`s5-vfio` keeps the S5-only WQBZ behaviour and inserts one extra store before
`OMPR` / `_PS3`:

```asl
Store (One, NVDE)
Store (0x03, \_SB.PCI0.GPP0.PEGP.OMPR)
\_SB.PCI0.GPP0.PEGP._PS3 ()
```

It does not call `PG00._OFF()` directly, does not change suspend/runtime PM, and
does not claim to satisfy the second `_OFF` guard (`GSTA()`). Treat it as an
experimental Limine entry only.

On 2026-09-05 a VFIO/Looking Glass host in the same DMI family
(`8E35` / BIOS `F.13`, RTX 5060 Max-Q permanently on `vfio-pci`) booted the
managed `s5-vfio` entry (`0x0107200C`) and shut down cleanly; the chassis felt
cool afterward. That is a practical observation only and is recorded in
[`../docs/validation.md`](../docs/validation.md).

## SystemCMOS on Linux 7.3.6

The [SystemCMOS kernel patch](systemcmos-per-device-linux-7.3.6.patch) addresses
a failed time read on the HP OMEN 16-ap0053dx, board `8E35`, BIOS `F.13`.
The firmware exposes the primary CMOS clock under `\_SB.PCI0.SBRG.RTC0`
and the `VRTC` SystemCMOS region under `\TAAD`. Linux 7.3.6 uses a single
flag to skip subsequent handler registrations. The patch asks ACPICA to install
the handler on each matching device. ACPICA can report that the identical
handler is already attached there. The patch accepts that result and retains
error handling for a conflicting handler.

### Apply and build

From the toolkit checkout or the installed documentation directory
(`/usr/local/share/doc/omen-acpi-fix`), set `kernel_tree` to a prepared Linux
7.3.6 source directory. Set the path to the patch before changing directories.

```bash
kernel_tree=/path/to/linux-7.3.6
rtc_patch=$(realpath patches/systemcmos-per-device-linux-7.3.6.patch)
git -C "$kernel_tree" apply --check "$rtc_patch" &&
    git -C "$kernel_tree" apply "$rtc_patch"
```

For a CachyOS package build, apply the patch during the kernel recipe's
`prepare()` step after unpacking the sources. Use a distinct package name
and kernel release so the test kernel has its own modules directory and
boot entry. Build matching external modules such as NVIDIA for that release.
The included [packaging overlay](../packaging/kernel/README.md) prepares the
matching `linux-cachyos-systemcmos` and
`linux-cachyos-systemcmos-headers` split packages from an upstream CachyOS
`linux-cachyos` recipe.
For the first test, boot the test kernel with the stock DSDT. After installing
the patched kernel package and the Combined variant, run
`omen-acpi refresh combined`. Select **zz-OMEN ACPI Combined + SystemCMOS**
to boot its kernel and matching initramfs with the Combined early ACPI image.
The ordinary Combined and Combined LTS entries use their respective kernels.

### Enable DKMS modules

DKMS needs a prepared kernel build tree for the exact kernel release it is
building against. When packaging `linux-cachyos-systemcmos`, also build and
install its matching headers package (for example,
`linux-cachyos-systemcmos-headers`). Install that package alongside the kernel
and DKMS modules; the stock `linux-cachyos-headers` package is not a substitute.
The headers package must provide
`/usr/lib/modules/<kernel-release>/build`, including the configured and
generated headers for that kernel. Build the kernel and headers from the same
source, configuration, toolchain settings and `LOCALVERSION`.

If the kernel uses `CONFIG_MODVERSIONS`, the build tree must also include the
`Module.symvers` generated by the full build. `make modules_prepare` alone does
not generate it. Keep the kernel and headers packages version-locked together
so a kernel update cannot leave DKMS pointing at stale build files.

After installing the matching headers and a DKMS module, check the build tree
and build the module for the running kernel:

```bash
kernel_release=$(uname -r)
build_dir="/usr/lib/modules/$kernel_release/build"
test -f "$build_dir/Makefile"
test "$(make -s -C "$build_dir" kernelrelease)" = "$kernel_release"
dkms status
sudo dkms autoinstall -k "$kernel_release"
dkms status
```

The module should show as installed for that exact release. For a different
installed kernel, use its release string instead of `uname -r`. DKMS hooks
normally rebuild modules when a kernel package is installed; confirm the
matching headers are installed before relying on that automatic build. This
toolkit installs its own ACPI/boot-management files, not the custom kernel,
headers or third-party modules.

### Enable external Windows drives

After choosing the base configuration and running any configuration trimming
step, merge [the storage fragment](systemcmos-storage.config) before building.
It enables USB mass storage and UAS plus native NTFS (NTFS3) and exFAT as
loadable modules. Use the same toolchain settings as the kernel build. For
the LLVM CachyOS build, run the following from the toolkit checkout:

```bash
storage_config=$(realpath patches/systemcmos-storage.config)
(
    set -e
    cd "$kernel_tree"
    scripts/kconfig/merge_config.sh -m .config "$storage_config"
    make LLVM=1 LOCALVERSION= olddefconfig
    while IFS= read -r setting; do
        grep -Fx -- "$setting" .config
    done < "$storage_config"
)
```

After booting the rebuilt SystemCMOS kernel, connect the drive and run
`lsblk -o PATH,TRAN,SIZE,FSTYPE,LABEL,MOUNTPOINTS`. For an initial read-only
check, identify the external partition by its size and label, then run
`udisksctl mount --options ro --block-device /dev/sdXN` with its actual path.

### Check future stock kernels

On board 8E35, the Pacman refresh hook inventories installed standard and LTS
kernels. A new image or BIOS version starts as **awaiting verification**.
On a stock boot the systemd service checks the running release against the
installed image and the original DSDT revision. It reads the ACPI clock and
examines kernel messages emitted during the read. Run `omen-acpi doctor` to
see results by release, or `journalctl -b -u omen-acpi-systemcmos.service`
for the boot check.

**Clock works** means the device returned a plausible time. **Patch review
needed** means the read failed with an I/O error and reproduced the VRTC and
`_GRT` diagnostics. **Inconclusive** covers other failures and is retried on
the next eligible boot. Kernel rebuilding remains a manual decision. Boot the
ordinary stock kernel you want to evaluate, even when a patched Combined
entry is available.

### Verify on the test boot

```bash
uname -r
cat /sys/bus/platform/devices/ACPI000E:00/time
cat /sys/class/rtc/rtc0/time
journalctl -b -k --no-pager | grep -E 'SystemCMOS|TAAD|registered as rtc'
```

On November 30, 2026, the unpatched CachyOS 7.3.6-3 kernel logged a missing
handler for `VRTC` during boot. Stock LTS 6.18.65-1 reproduced the error on
an explicit read of the ACPI device's time attribute. On the separately built
`7.3.6-3-cachyos-systemcmos` kernel, the same read returned a valid timestamp,
the primary clock remained readable, both RTCs registered, and the kernel log
showed no SystemCMOS or TAAD errors. This hardware check covered clock reads
on one machine. Wake alarms, suspend/resume and an LTS kernel patch remain
untested. To return to the previous kernel, select its stock boot entry.

## NVIDIA open kernel modules 620.73.04

The [tested driver patch](nvidia-620.73.04-pshare-ppmd.patch) initializes the
firmware sensor counters before processing the first PowerShare status update.
A shared limit notification can request a platform power mode (PPMD) read
even when only a target temperature is available. The driver skips that read
when the firmware capability mask is valid, omits PPMD, and no override is
active. A failed read otherwise retains its assertion and logs the capability
mask for diagnosis.

Apply the cumulative patch once to clean NVIDIA open module sources for
620.73.04. From the toolkit checkout or its installed documentation directory:

```bash
nv_tree=/path/to/NVIDIA-kernel-module-source-620.73.04
nv_patch=$(realpath patches/nvidia-620.73.04-pshare-ppmd.patch)
git -C "$nv_tree" apply --check "$nv_patch" &&
    git -C "$nv_tree" apply "$nv_patch"
```

Build and install the matching NVIDIA modules for the target kernel and boot
the paired entry. Check the installed package, GPU telemetry and boot journal:

```bash
pacman -Q linux-cachyos-systemcmos
nvidia-smi
journalctl -b -k --no-pager | grep -Ei 'PPMD read failed|failed to get (target temp|platform power mode) from SBIOS|NVRM:.*Xid'
```

The tested `7.3.6-3.3` package returned GPU telemetry and the journal filter
printed no matches.
