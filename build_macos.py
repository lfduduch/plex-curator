from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backend.config import get_app_data_dir
from backend.tray_status import create_tray_icon_image
from backend.version import APP_NAME, APP_VERSION, get_machine_arch

BUNDLE_ID = "com.plexcurator.app"
APP_BUNDLE_NAME = f"{APP_NAME}.app"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def ensure_icns_icon(output_path: Path | None = None) -> Path:
    """
    Generate a crisp multi-resolution macOS `.icns` icon.
    Uses Apple's native `iconutil` on macOS for full Retina `.iconset` fidelity,
    and falls back to Pillow's cross-platform ICNS writer otherwise.
    """
    assets_dir = ROOT / "assets"
    assets_dir.mkdir(exist_ok=True)
    icns_path = output_path or (assets_dir / "plex_curator.icns")

    if sys.platform == "darwin" and shutil.which("iconutil"):
        with tempfile.TemporaryDirectory(prefix="pc_icon_") as tmp_dir:
            iconset_dir = Path(tmp_dir) / "PlexCurator.iconset"
            iconset_dir.mkdir(parents=True, exist_ok=True)
            specs = [
                ("icon_16x16.png", 16),
                ("icon_16x16@2x.png", 32),
                ("icon_32x32.png", 32),
                ("icon_32x32@2x.png", 64),
                ("icon_128x128.png", 128),
                ("icon_128x128@2x.png", 256),
                ("icon_256x256.png", 256),
                ("icon_256x256@2x.png", 512),
                ("icon_512x512.png", 512),
                ("icon_512x512@2x.png", 1024),
            ]
            for filename, px in specs:
                img = create_tray_icon_image("idle", 0.0, size=px)
                img.save(iconset_dir / filename, format="PNG")
            subprocess.run(
                ["iconutil", "-c", "icns", str(iconset_dir), "-o", str(icns_path)],
                check=True,
            )
            return icns_path

    # Cross-platform Pillow fallback (supports standard ICNS sizes)
    img = create_tray_icon_image("idle", 0.0, size=512)
    img.save(icns_path, format="ICNS", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512)])
    return icns_path


def build_info_plist_updates(version: str = APP_VERSION) -> dict:
    """Standard macOS Menu Bar app Info.plist metadata."""
    return {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "LSUIElement": True,  # Run cleanly in Menu Bar without cluttering the Dock
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "12.0",
        "NSLocalNetworkUsageDescription": (
            "O Plex Curator precisa acessar sua rede local para conectar ao Plex Media Server."
        ),
    }


def patch_app_info_plist(app_bundle: Path, version: str = APP_VERSION) -> Path:
    plist_path = app_bundle / "Contents" / "Info.plist"
    data: dict = {}
    if plist_path.exists():
        with open(plist_path, "rb") as f:
            data = plistlib.load(f)
    data.update(build_info_plist_updates(version=version))
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    with open(plist_path, "wb") as f:
        plistlib.dump(data, f)
    return plist_path


def ensure_frontend_dist() -> Path:
    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if dist_index.exists():
        return dist_index.parent
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError(
            "frontend/dist não encontrado e `npm` não está instalado. "
            "Execute `cd frontend && npm ci && npm run build` antes de empacotar."
        )
    print("[1/6] Compilando frontend React/Vite (frontend/dist)...")
    subprocess.run([npm, "ci"], cwd=str(ROOT / "frontend"), check=True)
    subprocess.run([npm, "run", "build"], cwd=str(ROOT / "frontend"), check=True)
    if not dist_index.exists():
        raise RuntimeError("Build do frontend concluído, mas frontend/dist/index.html não foi gerado.")
    return dist_index.parent


def _create_macos_zip(app_bundle: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    ditto = shutil.which("ditto")
    if ditto:
        subprocess.run(
            [ditto, "-c", "-k", "--sequesterRsrc", "--keepParent", str(app_bundle), str(zip_path)],
            check=True,
        )
        return
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in app_bundle.rglob("*"):
            if file_path.is_file():
                rel = file_path.relative_to(app_bundle.parent)
                zf.write(file_path, rel)


def _create_macos_dmg(app_bundle: Path, dmg_path: Path, work_root: Path) -> bool:
    hdiutil = shutil.which("hdiutil")
    if not hdiutil:
        return False
    if dmg_path.exists():
        dmg_path.unlink()

    dmg_stage = work_root / "dmg_stage"
    if dmg_stage.exists():
        shutil.rmtree(dmg_stage, ignore_errors=True)
    dmg_stage.mkdir(parents=True, exist_ok=True)

    staged_app = dmg_stage / app_bundle.name
    shutil.copytree(app_bundle, staged_app, symlinks=True)
    apps_link = dmg_stage / "Applications"
    if not apps_link.exists():
        os.symlink("/Applications", apps_link)

    subprocess.run(
        [
            hdiutil,
            "create",
            "-volname",
            APP_NAME,
            "-srcfolder",
            str(dmg_stage),
            "-ov",
            "-format",
            "UDZO",
            str(dmg_path),
        ],
        check=True,
    )
    shutil.rmtree(dmg_stage, ignore_errors=True)
    return dmg_path.exists()


def _codesign_app_bundle(app_bundle: Path) -> None:
    """
    Apply ad-hoc (or Developer ID if `APPLE_CODESIGN_IDENTITY` is set) signature.
    Apple Silicon Macs require at least an ad-hoc signature to run `.app` bundles.
    """
    codesign = shutil.which("codesign")
    if not codesign:
        return
    identity = os.environ.get("APPLE_CODESIGN_IDENTITY", "-").strip() or "-"
    cmd = [codesign, "--force", "--deep", "--sign", identity]
    if identity != "-":
        cmd.extend(["--options", "runtime", "--timestamp"])
    cmd.append(str(app_bundle))
    subprocess.run(cmd, check=True)


def build() -> None:
    if sys.platform != "darwin":
        raise SystemExit(
            "build_macos.py precisa ser executado em um Mac (macOS) ou via GitHub Actions "
            "(.github/workflows/release-macos.yml) para compilar binários Mach-O (.app / .dmg)."
        )

    arch = get_machine_arch()
    print(f"=== {APP_NAME} v{APP_VERSION} — macOS Release Builder ({arch}) ===")
    frontend_dist = ensure_frontend_dist()
    icns_path = ensure_icns_icon()
    print(f"[2/6] Ícone macOS gerado em {icns_path} | Frontend pronto em {frontend_dist}")

    # Build inside ~/Library/Application Support/PlexCurator/build_work to avoid iCloud/Drive locks
    work_root = get_app_data_dir() / "build_work_macos"
    dist_work = work_root / "dist"
    build_work = work_root / "build"
    spec_work = work_root / "spec"
    for d in (dist_work, build_work, spec_work):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    pyinstaller_bin = Path(sys.executable).with_name("pyinstaller")
    if not pyinstaller_bin.exists():
        pyinstaller_bin = Path(shutil.which("pyinstaller") or "pyinstaller")

    sep = os.pathsep  # ':' on macOS
    add_data_args = [
        "--add-data", f"{frontend_dist}{sep}frontend/dist",
        "--add-data", f"{ROOT / 'sources.json'}{sep}.",
    ]
    legacy_dir = ROOT / "frontend-legacy"
    if legacy_dir.exists():
        add_data_args.extend(["--add-data", f"{legacy_dir}{sep}frontend-legacy"])

    # Include bundled macOS aria2c binary if present in bin/aria2c
    bundled_aria2 = ROOT / "bin" / "aria2c"
    if bundled_aria2.exists():
        add_data_args.extend(["--add-binary", f"{bundled_aria2}{sep}bin"])

    cmd = [
        str(pyinstaller_bin),
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", APP_NAME,
        "--osx-bundle-identifier", BUNDLE_ID,
        "--icon", str(icns_path),
        "--distpath", str(dist_work),
        "--workpath", str(build_work),
        "--specpath", str(spec_work),
        *add_data_args,
        "--collect-all", "libtorrent",
        "--hidden-import", "libtorrent",
        "--hidden-import", "pystray._darwin",
        "--hidden-import", "AppKit",
        "--hidden-import", "Foundation",
        "--hidden-import", "Quartz",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan.on",
        str(ROOT / "desktop.py"),
    ]
    print(f"[3/6] Empacotando '{APP_BUNDLE_NAME}' com PyInstaller...")
    subprocess.run(cmd, check=True)

    app_bundle = dist_work / APP_BUNDLE_NAME
    if not app_bundle.exists():
        raise RuntimeError(f"Bundle '{app_bundle}' não foi gerado pelo PyInstaller.")

    print("[4/6] Configurando Info.plist (Menu Bar / Retina) e assinando bundle...")
    patch_app_info_plist(app_bundle, version=APP_VERSION)
    _codesign_app_bundle(app_bundle)

    release_dir = ROOT / "releases" / f"v{APP_VERSION}"
    release_dir.mkdir(parents=True, exist_ok=True)

    zip_name = f"PlexCurator-v{APP_VERSION}-macos-{arch}.zip"
    zip_path = release_dir / zip_name
    print(f"[5/6] Gerando pacote portátil / auto-update {zip_name}...")
    _create_macos_zip(app_bundle, zip_path)
    checksums = [f"{sha256_file(zip_path)}  {zip_name}"]

    dmg_name = f"PlexCurator-v{APP_VERSION}-macos-{arch}.dmg"
    dmg_path = release_dir / dmg_name
    print(f"[6/6] Gerando instalador macOS {dmg_name}...")
    if _create_macos_dmg(app_bundle, dmg_path, work_root):
        checksums.append(f"{sha256_file(dmg_path)}  {dmg_name}")
    else:
        print("  Aviso: `hdiutil` não encontrado — pacote .zip pronto para uso!")

    sums_arch_file = release_dir / f"SHA256SUMS-macos-{arch}.txt"
    sums_arch_file.write_text("\n".join(checksums) + "\n", encoding="utf-8")

    # Merge into shared SHA256SUMS.txt without overwriting Windows entries
    shared_sums = release_dir / "SHA256SUMS.txt"
    existing_lines: dict[str, str] = {}
    if shared_sums.exists():
        for line in shared_sums.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                existing_lines[parts[-1]] = line.strip()
    for line in checksums:
        parts = line.strip().split()
        if len(parts) >= 2:
            existing_lines[parts[-1]] = line.strip()
    shared_sums.write_text("\n".join(existing_lines.values()) + "\n", encoding="utf-8")

    print(f"\n✓ Build macOS ({arch}) concluído com sucesso! Arquivos em: {release_dir}")
    for line in checksums:
        print(f"  {line}")


if __name__ == "__main__":
    build()
