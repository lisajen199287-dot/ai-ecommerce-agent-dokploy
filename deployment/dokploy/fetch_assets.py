"""Fetch verified runtime resources in the Docker build stage, never at application startup."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen

FRIBIDI = {
    "amd64": "f8c35ec8606d0843bd3cf020c6cfa39ddfe717ec58ed826b5855ba9927eb0d55",
    "arm64": "5f5bfdf6ef126b0a38f8ebb8751cbbb845fe2cd4e1dd5258d241be243e09897f",
}
MODEL_MIRROR = (
    "https://modelscope.cn/models/onnx-community/BiRefNet_lite-ONNX/"
    "resolve/7a387b7aa4fa82a33adf7a0f32e2ea6678106a08/"
)


def verify(path, digest, size=None):
    if path.is_symlink() or not path.is_file() or (size is not None and path.stat().st_size != size):
        raise ValueError(f"Invalid resource: {path.name}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch: {path.name}")


def fetch(target, urls, limit, digest=None, size=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    print("Fetching", target.name)
    for attempt in range(3):
        for url in urls:
            try:
                with urlopen(url, timeout=90) as response, target.open("wb") as out:
                    if not response.url.startswith("https://") or response.status != 200:
                        raise ValueError("Expected a complete HTTPS response")
                    while chunk := response.read(1024 * 1024):
                        if out.tell() + len(chunk) > limit:
                            raise ValueError("Resource too large")
                        out.write(chunk)
                if digest:
                    verify(target, digest, size)
                return
            except (HTTPException, OSError, ValueError) as error:
                print(target.name, type(error).__name__, "attempt", attempt + 1)
        time.sleep(2**attempt)
    raise RuntimeError(f"Could not download {target.name}")


def fonts():
    folder = Path("/assets/fonts")
    folder.mkdir(parents=True, exist_ok=True)
    lock = Path("font-lock.json")
    shutil.copyfile(lock, folder / lock.name)
    for entry in json.loads(lock.read_text())["fonts"]:
        name = entry["source_package"]
        version = entry["source_package_version"].split(":")[-1]
        package = f"{name}/{name}_{version}_all.deb"
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / (name + ".deb")
            fetch(archive, [f"https://{host}/ubuntu/pool/main/f/{package}"
                            for host in ("archive.ubuntu.com", "mirrors.tuna.tsinghua.edu.cn")], 120_000_000)
            dest = Path(tmp) / "extracted"
            subprocess.run(["dpkg-deb", "-x", archive, dest], check=True)
            for path, filename, digest, size in (
                (entry["source_relative"], entry["filename"], entry["sha256"], entry["bytes"]),
                (entry["license_source_relative"], entry["license_file"], entry["license_sha256"], None),
            ):
                source = dest / "usr/share" / path
                verify(source, digest, size)
                shutil.copyfile(source, folder / filename)


def main():
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    deb = f"libfribidi0_1.0.16-1_{arch}.deb"
    fetch(Path("/system/libfribidi0.deb"), [f"https://deb.debian.org/debian/pool/main/f/fribidi/{deb}"],
          1_000_000, FRIBIDI[arch])
    fonts()
    model = json.loads(Path("model-lock.json").read_text())
    source = model["url"].removesuffix(model["filename"])
    folder = Path("/assets/cutout")
    for remote, local, digest, size in (
        (model["filename"], "model.onnx", model["sha256"], model["bytes"]),
        ("preprocessor_config.json", "preprocessor_config.json", model["processor_sha256"], None),
    ):
        fetch(folder / local, [MODEL_MIRROR + remote, source + remote], size or 1_000_000, digest, size)
    shutil.copyfile("BiRefNet-LICENSE.txt", folder / "LICENSE.txt")


if __name__ == "__main__":
    main()
