"""Build a windowed folder EXE without temporary extraction or user files."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


APP_NAME = "GPT钢琴演奏"
PUBLIC_OUTPUT = ROOT / "dist" / "GPT-Piano-Windows-x64.zip"


def build_bundle(build_root, scores):
    dist = build_root / "dist"
    icon = ROOT / "assets/piano-ui.ico"
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--onedir", "--windowed", "--name", APP_NAME,
            "--distpath", str(dist), "--workpath", str(build_root / "work"),
            "--specpath", str(build_root), "--icon", str(icon),
            "--exclude-module", "numpy", "--exclude-module", "matplotlib",
            "--exclude-module", "scipy", "--exclude-module", "pytest"]
    resources = [(ROOT / "data" / name, "data") for name in scores]
    resources.extend([(icon, "assets"), (ROOT / "曲谱文件编写说明.txt", ".")])
    for source, destination in resources:
        args.extend(["--add-data", f"{source}{os.pathsep}{destination}"])
    args.append(str(ROOT / "main.py"))
    subprocess.run(args, cwd=ROOT, check=True)
    return dist / APP_NAME


def copy_runtime_licenses(destination):
    destination.mkdir()
    python_root = Path(sys.base_prefix)
    shutil.copy2(python_root / "LICENSE.txt", destination / "CPython-LICENSE.txt")
    tk_license = next((python_root / "tcl").glob("tk*/license.terms"))
    shutil.copy2(tk_license, destination / "Tcl-Tk-license.terms.txt")
    for package in ("Pillow", "mido", "packaging", "setuptools", "PyInstaller"):
        metadata = distribution(package)
        for file in metadata.files or ():
            if (any(part.endswith(".dist-info") for part in file.parts)
                    and file.name.upper().startswith(("LICENSE", "COPYING"))):
                shutil.copy2(metadata.locate_file(file), destination / f"{package}-{file.name}")


def build_public_zip():
    PUBLIC_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="gpt-piano-public-") as build_dir:
        staged = build_bundle(Path(build_dir), ["public-songs.json"])
        for name in ("LICENSE", "开始使用.txt", "曲谱文件编写说明.txt", "第三方致谢.txt", "示例曲谱.json"):
            shutil.copy2(ROOT / name, staged / name)
        copy_runtime_licenses(staged / "licenses")
        with TemporaryDirectory(prefix=".release-", dir=PUBLIC_OUTPUT.parent) as archive_dir:
            zip_path = Path(archive_dir) / PUBLIC_OUTPUT.name
            with ZipFile(zip_path, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
                for file in sorted(staged.rglob("*")):
                    if file.is_file():
                        archive.write(file, (Path("GPT-Piano") / file.relative_to(staged)).as_posix())
            zip_path.replace(PUBLIC_OUTPUT)
    print(PUBLIC_OUTPUT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", action="store_true", help="Build the Windows release ZIP")
    parser.parse_args()
    build_public_zip()


if __name__ == "__main__":
    main()
