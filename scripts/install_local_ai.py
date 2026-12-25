"""Install the pinned Windows speech, vision and optional audio models."""

import argparse
import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

from scripts.configure import ROOT

PACKAGES = [
    [
        "ggml-large-v3-turbo-q5_0.bin",
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin",
        574041195,
        "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
    ],
    [
        "Qwen3VL-2B-Instruct-Q4_K_M.gguf",
        "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/52d6c8ffea26cc873ac5ad116f8631268d7eb503/Qwen3VL-2B-Instruct-Q4_K_M.gguf",
        1107409952,
        "089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae",
    ],
    [
        "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf",
        "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/52d6c8ffea26cc873ac5ad116f8631268d7eb503/mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf",
        445053216,
        "f9a68fabba69c3b81e153367b2c7521030b0fa8bb0de400c9599c8e6725f9c82",
    ],
    [
        "whisper-bin-win-cuda-12.4.0-x64.zip",
        "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-win-cuda-12.4.0-x64.zip",
        735571214,
        "34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039",
    ],
    [
        "llama-b13548-bin-win-cuda-12.4-x64.zip",
        "https://github.com/ggml-org/llama.cpp/releases/download/b13548/llama-b13548-bin-win-cuda-12.4-x64.zip",
        408114484,
        "a2670414044f5f180eb50becd17d0987ce2d4494784c1857fb9caf46620fdf3e",
    ],
]
LARGE = [
    [
        "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
        "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/1cd86afb9a95c410a6038ab3b40d8b578c892266/Qwen3VL-4B-Instruct-Q4_K_M.gguf",
        2497281664,
        "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a",
    ],
    [
        "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf",
        "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/1cd86afb9a95c410a6038ab3b40d8b578c892266/mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf",
        453974304,
        "30ba2c7dd3127a4561b6cba9d13d0f711c91bdb38742e2f56d73c8cb596bd06d",
    ],
]
XL = [
    [
        "Qwen3VL-8B-Instruct-Q4_K_M.gguf",
        "https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/f982a07559d4a2f6c8744d840bf6fccab30eea96/Qwen3VL-8B-Instruct-Q4_K_M.gguf",
        5027784800,
        "67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2",
    ],
    [
        "mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf",
        "https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/f982a07559d4a2f6c8744d840bf6fccab30eea96/mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf",
        752289728,
        "c6ba85508d82f42590e6eb77d5340369ab6fecf107a7561d809523d8aa5f3bfd",
    ],
]
AUDIO = [
    [
        "deep-filter-0.5.6-x86_64-pc-windows-msvc.exe",
        "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-pc-windows-msvc.exe",
        26912256,
        "75e11fa16445f560cb6b021521ddb89e89270d13b83089705d98776f58fd7915",
    ],
    [
        "yamnet.onnx",
        "https://huggingface.co/mydubber-org/yamnet-onnx/resolve/fc1697c7001385c7aead5a7411cf0474a4812a5d/yamnet.onnx",
        16093406,
        "844ee869ca5426d12c6aa1876280c40099487bda74827da1ccbeeaffbe7143dd",
    ],
    [
        "numpy-2.2.6-cp312-cp312-win_amd64.whl",
        "https://files.pythonhosted.org/packages/36/fa/8c9210162ca1b88529ab76b41ba02d433fd54fecaf6feb70ef9f124683f1/numpy-2.2.6-cp312-cp312-win_amd64.whl",
        12614190,
        "c1f9540be57940698ed329904db803cf7a402f3fc200bfe599334c9bd84a40b2",
    ],
    [
        "onnxruntime-1.23.2-cp312-cp312-win_amd64.whl",
        "https://files.pythonhosted.org/packages/c0/b4/569d298f9fc4d286c11c45e85d9ffa9e877af12ace98af8cab52396e8f46/onnxruntime-1.23.2-cp312-cp312-win_amd64.whl",
        13470528,
        "25de5214923ce941a3523739d34a520aac30f21e631de53bba9174dc9c004435",
    ],
    [
        "campplus_zh_en.onnx",
        "https://huggingface.co/Aivo/speaker-diarization-models/resolve/784e3a3f975482734862a7fc6942c7fbbff63321/campplus_zh_en.onnx",
        28281164,
        "aa3cfc16963a10586a9393f5035d6d6b57e98d358b347f80c2a30bf4f00ceba2",
    ],
]
DLLS = ("cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll")


VISION = (
    "dinov2-small.onnx",
    "https://huggingface.co/Xenova/dinov2-small/resolve/c2bb04a51fab207c420665f1946016107bffc701/onnx/model_quantized.onnx",
    24451943,
    "3afdc8bc63b50558d6e5770f5b799bb82455c2311183a2de43803f343a29d917",
)


def install_vision(folder):
    if not all((folder / "dsp" / dep / "__init__.py").is_file() for dep in ("onnxruntime", "numpy")):
        raise ValueError("Install audio AI first for the local ONNX runtime.")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        path = obtain(folder, stage, VISION)
        if path.parent == stage:
            path.replace(folder / path.name)
    print("DINOv2 image matching verified.")


def valid(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


def obtain(folder, stage, package, progress=None):
    name, url, size, digest = package
    local = folder / name
    if local.is_symlink():
        raise ValueError(f"Unexpected link: {name}")
    print("Checking", name, flush=True)
    if progress:
        progress(0)
    if valid(local, size, digest):
        if progress:
            progress(size)
        return local
    path = stage / name
    print(f"Downloading {name} ({size / 1e6:.0f} MB)", flush=True)
    with urlopen(url, timeout=120) as response, path.open("xb") as out:
        while chunk := response.read(1024 * 1024):
            if out.tell() + len(chunk) > size:
                raise ValueError(f"Unexpected size: {name}")
            out.write(chunk)
            if progress:
                progress(out.tell())
    if not valid(path, size, digest):
        raise ValueError(f"Checksum mismatch: {name}")
    return path


def unpack(archive, dest):
    dest.mkdir()
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            name = Path(entry.filename).name
            if entry.is_dir() or not (
                name in {"whisper-cli.exe", "llama-server.exe"}
                or name.startswith("LICENSE")
                or (
                    name.endswith(".dll")
                    and name != "ggml-rpc.dll"
                    and ("-impl" not in name or name == "llama-server-impl.dll")
                )
            ):
                continue
            with source.open(entry) as src, (dest / name).open("xb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)


def install(folder, progress=None):
    folder.mkdir(parents=True, exist_ok=True)
    total = sum(package[2] for package in PACKAGES)
    completed = 0

    def report(count):
        if progress:
            progress(completed + count, total)

    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        for package in PACKAGES:
            path = obtain(folder, stage, package, report)
            completed += package[2]
            if path.suffix == ".zip":
                unpack(path, stage / ("whisper" if path.name.startswith("whisper") else "cuda"))
            elif path.parent == stage:
                path.replace(folder / path.name)
        for name in DLLS:
            dest = stage / "cuda" / name
            if not dest.exists():
                try:
                    dest.hardlink_to(stage / "whisper" / name)
                except OSError:
                    shutil.copyfile(stage / "whisper" / name, dest)
        report(0)
        for subdir in ("whisper", "cuda"):
            dest = folder / subdir
            dest.mkdir(exist_ok=True)
            if dest.resolve().parent != folder.resolve():
                raise ValueError(f"Unexpected install path: {subdir}")
            for binary in (stage / subdir).iterdir():
                binary.replace(dest / binary.name)
    print("Installed. Open VMerger and choose AI models > On this PC > Use for auto montage.")


def upgrade(folder, *, xl=False):
    from vmerger.offline_runtime import ready

    if not ready(folder):
        install(folder)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        paths = [obtain(folder, stage, package) for package in (XL if xl else LARGE)]
        for path in paths:
            if path.parent == stage:
                path.replace(folder / path.name)
    print("Qwen", "8B" if xl else "4B", "verified. Choose it in Auto montage.")


def install_audio(folder):
    folder.mkdir(parents=True, exist_ok=True)
    deps = folder / "dsp"
    if deps.is_symlink() or deps.resolve().parent != folder.resolve():
        raise ValueError("Unexpected audio folder")
    deps.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        for package in AUDIO:
            file = obtain(folder, stage, package)
            if file.suffix != ".whl":
                if file.parent == stage:
                    file.replace(folder / file.name)
                continue
            with zipfile.ZipFile(file) as whl:
                for entry in whl.infolist():
                    path = Path(entry.filename)
                    if entry.is_dir():
                        continue
                    target = deps / path
                    if (
                        path.is_absolute()
                        or path.drive
                        or ".." in path.parts
                        or target.is_symlink()
                        or not target.resolve().is_relative_to(deps.resolve())
                    ):
                        raise ValueError("Invalid wheel member")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with whl.open(entry) as src, (stage / "member").open("wb") as out:
                        shutil.copyfileobj(src, out)
                    (stage / "member").replace(target)
    print("Audio analysis installed. Restart VMerger.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--large", action="store_true")
    mode.add_argument("--xl", action="store_true")
    mode.add_argument("--audio", action="store_true")
    mode.add_argument("--vision", action="store_true")
    args = parser.parse_args()
    base = ROOT / ".local/offline-ai"
    if args.vision:
        install_vision(base)
    elif args.audio:
        install_audio(base)
    elif args.large or args.xl:
        upgrade(base, xl=args.xl)
    else:
        install(base)
