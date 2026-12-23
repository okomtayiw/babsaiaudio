"""Image build checks and fail-fast GPU startup checks; no API changes."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

import numpy
import torch
import torchaudio
from demucs.pretrained import get_model
from importlib.metadata import version


def main():
    building = sys.argv[1:] == ["build"]
    for package, expected in {"torch": "2.5.1+cu118", "torchaudio": "2.5.1+cu118",
                              "numpy": "1.26.4", "demucs": "4.0.1"}.items():
        if version(package) != expected:
            raise RuntimeError(f"{package}: expected {expected}, found {version(package)}")
    if torch.version.cuda != "11.8":
        raise RuntimeError(f"Expected CUDA 11.8 wheels, found {torch.version.cuda}")
    for binary in ("ffmpeg", "ffprobe", "node"):
        if not shutil.which(binary):
            raise RuntimeError(f"Required executable missing: {binary}")
    node = subprocess.check_output(["node", "--version"], text=True).strip()
    if not node.startswith("v24."):
        raise RuntimeError(f"Node.js 24 required, found {node}")
    print(f"PyTorch={torch.__version__} TorchAudio={torchaudio.__version__} "
          f"CUDA={torch.version.cuda} NumPy={numpy.__version__} Node={node}", flush=True)
    if not building:
        if os.environ.get("DEMUCS_DEVICE") != "cuda":
            raise RuntimeError("Production image requires DEMUCS_DEVICE=cuda; use the existing local setup for CPU")
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is unavailable. Select an NVIDIA GPU in SaladCloud and check host driver/GPU allocation; do not install a driver in this image.")
        gpu = torch.cuda.get_device_properties(0)
        print(f"GPU={gpu.name} VRAM={gpu.total_memory / 1024**3:.2f} GiB "
              f"capability={gpu.major}.{gpu.minor}", flush=True)
        # Also checks driver/kernel compatibility, beyond device discovery.
        torch.ones(1, device="cuda").add_(1)
        torch.cuda.synchronize()
    for name in ("STORAGE_PATH", "TORCH_HOME"):
        path = Path(os.environ[name])
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            pass
    if building:
        model = get_model(os.environ["DEMUCS_MODEL"])
    else:
        # Fail if cache is missing; startup must never rely on model downloads.
        with patch("torch.hub.download_url_to_file", side_effect=RuntimeError(
                "Demucs cache is missing. Rebuild the image; do not mount over TORCH_HOME.")):
            model = get_model(os.environ["DEMUCS_MODEL"])
    print(f"Demucs model ready: {os.environ['DEMUCS_MODEL']} (loaded on CPU)", flush=True)
    del model


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"AudioAI startup/build check failed: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
