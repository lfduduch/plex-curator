from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backend.config import get_app_data_dir
from backend.embedded_downloader import EmbeddedAria2Engine
from backend.version import APP_VERSION
from desktop import create_tray_icon_image


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def ensure_icon() -> Path:
    assets_dir = ROOT / "assets"
    assets_dir.mkdir(exist_ok=True)
    ico_path = assets_dir / "plex_curator.ico"
    img = create_tray_icon_image("idle", 0.0, size=256)
    img.save(ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return ico_path


def ensure_bundled_aria2() -> Path:
    bin_dir = ROOT / "bin"
    bin_dir.mkdir(exist_ok=True)
    target = bin_dir / "aria2c.exe"
    if target.exists():
        return target
    print("[1/5] Baixando aria2c.exe oficial (motor embutido ~4.5 MB)...")
    engine = EmbeddedAria2Engine()
    downloaded = asyncio.run(engine.ensure_binary())
    shutil.copy2(downloaded, target)
    return target


def ensure_frontend_dist() -> Path:
    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if dist_index.exists():
        return dist_index.parent
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        raise RuntimeError(
            "frontend/dist não encontrado e `npm` não está instalado. "
            "Execute `cd frontend && npm ci && npm run build` antes de empacotar."
        )
    print("[1/5] Compilando frontend React/Vite (frontend/dist)...")
    subprocess.run([npm, "run", "build"], cwd=str(ROOT / "frontend"), check=True)
    if not dist_index.exists():
        raise RuntimeError("Build do frontend concluído, mas frontend/dist/index.html não foi gerado.")
    return dist_index.parent


def build() -> None:
    if sys.platform == "darwin":
        from build_macos import build as build_macos_release

        build_macos_release()
        return

    print(f"=== Plex Curator v{APP_VERSION} — Release Builder ===")
    frontend_dist = ensure_frontend_dist()
    aria2_exe = ensure_bundled_aria2()
    ico_path = ensure_icon()
    print(f"[2/5] Ícone gerado em {ico_path} | Frontend: {frontend_dist} | Motor embutido: {aria2_exe}")

    # Build inside %LOCALAPPDATA%\PlexCurator\build_work so Google Drive doesn't lock PyInstaller temp files
    work_root = get_app_data_dir() / "build_work"
    dist_work = work_root / "dist"
    build_work = work_root / "build"
    spec_work = work_root / "spec"
    for d in (dist_work, build_work, spec_work):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    pyinstaller_exe = Path(sys.executable).with_name("pyinstaller.exe")
    if not pyinstaller_exe.exists():
        pyinstaller_exe = Path(shutil.which("pyinstaller") or "pyinstaller")

    add_data_args = [
        "--add-data", f"{frontend_dist};frontend/dist",
        "--add-data", f"{ROOT / 'bin'};bin",
        "--add-data", f"{ROOT / 'sources.json'};.",
    ]
    legacy_dir = ROOT / "frontend-legacy"
    if legacy_dir.exists():
        add_data_args.extend(["--add-data", f"{legacy_dir};frontend-legacy"])

    cmd = [
        str(pyinstaller_exe),
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", "PlexCurator",
        "--icon", str(ico_path),
        "--distpath", str(dist_work),
        "--workpath", str(build_work),
        "--specpath", str(spec_work),
        *add_data_args,
        "--collect-all", "libtorrent",
        "--hidden-import", "libtorrent",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan.on",
        str(ROOT / "desktop.py"),
    ]
    print("[3/5] Empacotando PlexCurator.exe com PyInstaller...")
    subprocess.run(cmd, check=True)

    app_bundle_dir = dist_work / "PlexCurator"
    release_dir = ROOT / "releases" / f"v{APP_VERSION}"
    release_dir.mkdir(parents=True, exist_ok=True)

    zip_name = f"PlexCurator-v{APP_VERSION}-win64.zip"
    zip_path = release_dir / zip_name
    print(f"[4/5] Gerando pacote portátil {zip_name}...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in app_bundle_dir.rglob("*"):
            if file_path.is_file():
                rel = file_path.relative_to(app_bundle_dir)
                zf.write(file_path, rel)

    checksums = [f"{sha256_file(zip_path)}  {zip_name}"]

    # Optional Inno Setup installer compilation if `iscc` is installed
    iscc_candidates = [
        shutil.which("iscc"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"),
    ]
    iscc = next((p for p in iscc_candidates if p and Path(p).exists()), None)
    iss_file = ROOT / "installer" / "plex_curator.iss"
    if iscc and iss_file.exists():
        print("[5/5] Compilando instalador Windows com Inno Setup...")
        subprocess.run(
            [
                str(iscc),
                f"/DMyAppVersion={APP_VERSION}",
                f"/DSourceDir={app_bundle_dir}",
                f"/DOutputDir={release_dir}",
                f"/DIconPath={ico_path}",
                str(iss_file),
            ],
            check=True,
        )
        setup_exe = release_dir / f"PlexCurator-Setup-v{APP_VERSION}.exe"
        if setup_exe.exists():
            checksums.append(f"{sha256_file(setup_exe)}  {setup_exe.name}")
    else:
        print("[5/5] Inno Setup (ISCC.exe) não encontrado — pacote portátil .zip pronto para uso e auto-update!")

    (release_dir / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    print(f"\n✓ Build concluído com sucesso! Arquivos em: {release_dir}")
    print("  Para publicar atualização automática: crie uma Release no GitHub (tag v" + APP_VERSION + ") e anexe os arquivos dessa pasta.")


if __name__ == "__main__":
    build()
