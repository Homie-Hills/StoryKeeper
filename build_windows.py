"""Build on Windows x64 with requirements.txt, PyInstaller and Pillow installed."""

import hashlib
import importlib.metadata as meta
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from app import VERSION
from keeper.report import FONTS


def icon(path):
    im = Image.new("RGBA", (288, 288))
    d = ImageDraw.Draw(im)

    def poly(points, colour):
        d.polygon([(6 * x, 6 * y) for x, y in points], fill=colour)

    poly([(24, 0), (45, 12), (45, 36), (24, 48), (3, 36), (3, 12)], "#ffb368")
    poly([(24, 5), (41, 15), (41, 33), (24, 43), (7, 33), (7, 15)], "#19332e")
    poly(
        [
            (21, 10),
            (27, 10),
            (27, 16),
            (31, 16),
            (31, 21),
            (35, 21),
            (35, 26),
            (31, 26),
            (31, 28),
            (37, 28),
            (37, 33),
            (26, 33),
            (26, 39),
            (22, 39),
            (22, 33),
            (11, 33),
            (11, 28),
            (17, 28),
            (17, 26),
            (13, 26),
            (13, 21),
            (17, 21),
            (17, 16),
            (21, 16),
        ],
        "#ffb368",
    )
    im.save(path, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


def package():
    dist = Path("dist")
    name = f"StoryKeeper-{VERSION}-windows-x64.zip"
    with zipfile.ZipFile(dist / name, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(dist / "StoryKeeper.exe", "StoryKeeper.exe")
        z.write("README.md", "README.md")
        z.write(Path(sys.base_prefix) / "LICENSE.txt", "notices/Python.txt")
        z.write(FONTS / "bitstream-vera-license.txt", "notices/Bitstream-Vera.txt")
        packages = (
            "Flask waitress psutil reportlab json5 pillow Werkzeug Jinja2 blinker "
            "itsdangerous MarkupSafe click colorama charset-normalizer PyInstaller setuptools"
        )
        for dep in packages.split():
            pkg = meta.distribution(dep)
            for src in pkg.files:
                if src.name.lower().startswith(
                    ("license", "copying", "notice")
                ) and ".dist-info/" in str(src):
                    z.write(
                        src.locate(), "notices/" + dep + "/" + str(src).split("/", 1)[1]
                    )
    digest = hashlib.sha256((dist / name).read_bytes()).hexdigest()
    (dist / (name + ".sha256")).write_text(
        digest + "  " + name + "\n", encoding="ascii"
    )
    print(name, digest)


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Build the Windows executable on Windows.")
    Path("build").mkdir(exist_ok=True)
    icon("build/storykeeper.ico")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onefile",
            "--windowed",
            "--name",
            "StoryKeeper",
            "--icon",
            "build/storykeeper.ico",
            "--add-data",
            "static:static",
            "--add-data",
            str(FONTS / "Vera.ttf") + ":reportlab/fonts",
            "--add-data",
            str(FONTS / "VeraBd.ttf") + ":reportlab/fonts",
            "app.py",
        ],
        check=True,
    )
    package()
