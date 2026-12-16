"""Stage only a pinned, already downloaded FoloToy tree in a new directory."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent
SPRITES = ROOT.parents[1] / "device" / "Sprout" / "sprites.h"
SPRITES_SHA256 = "6b7d9e3f00ade5fd106085fc455fde71c531d568cbf5cf137847864936c5586f"
PIN = "e9e6d5bfc2b7312144dd8b302e2e93e014837ebf"
BOARD = Path("main/boards/folotoy/ai-passport")
BLOBS = {
    "board/README.md": "87789f27cd2c3751d3fec23a0d22c850dc8b0a9a",
    "board/ai_passport_board.cc": "281780c9032457bff094dbfa60bebd32ff1da3c0",
    "board/config.h": "adf7e07fdd35b632d15d63721d99dc3c41c9ceab",
    "board/config.json": "967e209daf8922a44a7b90a0f9c1a6f0422c778c",
    "board/cw2017_battery_monitor.cc": "8223ecf347b540b126347199a6ff439422d2fda3",
    "board/cw2017_battery_monitor.h": "e498a6192b11ceab166bdfbb09f5aead8ab3eeff",
    "LICENSE": "e90b55454056bdf5b7c7a48565ef7bf2893bd1e1"
}


def original_sprites():
    if SPRITES.is_symlink() or not SPRITES.is_file():
        raise ValueError("Expected the original sprites.h regular file")
    data = SPRITES.read_bytes()
    if hashlib.sha256(data).hexdigest() != SPRITES_SHA256:
        raise ValueError("Original sprites.h checksum mismatch")
    return data


def verify(root=ROOT):
    for name, digest in BLOBS.items():
        raw = (root / name).read_bytes()
        header = f"blob {len(raw)}\0".encode()
        if hashlib.sha1(header + raw).hexdigest() != digest:
            raise ValueError(f"Wrong upstream file: {name}")
    return original_sprites()


def overlay(out):
    sprites = verify()
    target = out / BOARD
    for name in BLOBS:
        path = Path(name)
        dest = out / "LICENSE" if name == "LICENSE" else target / path.name
        if dest.read_bytes() != (ROOT / name).read_bytes():
            raise ValueError(f"Upstream does not match: {name}")
    source = target / "ai_passport_board.cc"
    code = source.read_text(encoding="utf-8")
    for before, after in [
        ('#include "config.h"', '#include "config.h"\n#include "sprout_display.h"'),
        ("new SpiLcdDisplay(", "new passport::SproutDisplay("),
    ]:
        if code.count(before) != 1:
            raise ValueError(f"Expected one board hook: {before}")
        code = code.replace(before, after)
    # Never follow a pre-existing output file or symlink, even a dangling one.
    with (target / "sprites.h").open("xb") as dest:
        dest.write(sprites)
    for name in ("sprout3d.h", "sprout_display.h"):
        with (target / name).open("xb") as dest:
            dest.write((ROOT / name).read_bytes())
    source.write_text(code, encoding="utf-8")


def stage(repo, out, *, factory_profile=False, wake_word=False, vps_wss=False):
    if vps_wss and not factory_profile:
        raise ValueError("--vps-wss requires --factory-profile")
    if wake_word and not factory_profile:
        raise ValueError("--wake-word requires --factory-profile")
    repo = repo.resolve(strict=True)
    if not repo.is_dir():
        raise ValueError("Expected a local Git checkout")
    verify()
    out.mkdir(exist_ok=False)
    # No uncommitted files, existing sdkconfig, private keys or working tree
    # edits are copied. Only materialize regular files from the named commit.
    with subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", PIN],
                          stdout=subprocess.PIPE) as process:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for entry in archive:
                path = Path(entry.name)
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError("Unexpected archive path")
                if entry.isdir():
                    (out / path).mkdir(parents=True, exist_ok=True)
                elif entry.isfile():
                    with archive.extractfile(entry) as src, (out / path).open("xb") as dest:
                        shutil.copyfileobj(src, dest)
                    if entry.mode & 0o111:
                        (out / path).chmod(0o755)
                else:
                    raise ValueError(f"Unsupported archive entry: {path}")
        process.stdout.read()
        if process.wait():
            raise RuntimeError("Cannot export pinned upstream commit")
    overlay(out)
    if factory_profile:
        from factory_profile import apply_profile
        apply_profile(out)
        if wake_word:
            from wake_profile import apply_wake
            apply_wake(out)
        if vps_wss:
            from vps_profile import apply_vps
            apply_vps(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--factory-profile", action="store_true",
                        help="Stage for the 15-partition factory layout without external assets or upgrades")
    parser.add_argument("--wake-word", action="store_true",
                        help="Embed the local C3 standby wake model (requires --factory-profile)")
    parser.add_argument("--vps-wss", action="store_true",
                        help="Only use a separately provisioned WSS voice route (requires --factory-profile)")
    args = parser.parse_args()
    stage(args.upstream, args.output, factory_profile=args.factory_profile, wake_word=args.wake_word,
          vps_wss=args.vps_wss)
    print(f"Prepared {PIN}. No compilation, flash or device access.")
