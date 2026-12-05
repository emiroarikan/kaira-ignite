#!/usr/bin/env python
"""What can the Jetson's GPU do for us today? Run ON THE JETSON, inside the venv (T-38):

    .venv/bin/python scripts/jetson_gpu_probe.py          # or from the Mac: scripts/test_jetson.sh --probe

Prints one line per question and a verdict. Changes nothing, installs nothing. Works on any machine (the answers are
then "n/a"). Background: docs/gpu-speech.md.
"""
from __future__ import annotations

import importlib
import os
import re
import shutil
import subprocess
from pathlib import Path


def run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=8).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def line(ok: bool | None, name: str, text: str) -> None:
    mark = {True: " ok ", False: "none", None: " -- "}[ok]
    print(f"[{mark}] {name:22} {text}")


def mod(name: str):
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001
        return None


def main() -> None:
    print("== the board")
    l4t = Path("/etc/nv_tegra_release")
    rel = re.search(r"R(\d+).*REVISION: ([\d.]+)", l4t.read_text()) if l4t.exists() else None
    line(bool(rel), "Jetson (L4T)", f"R{rel.group(1)}.{rel.group(2)}" if rel else "not a Jetson")
    cuda_dir = Path("/usr/local/cuda")
    ver = ""
    for f in ("version.json", "version.txt"):
        if (cuda_dir / f).exists():
            ver = re.search(r'(\d+\.\d+(\.\d+)?)', (cuda_dir / f).read_text())
            ver = ver.group(1) if ver else ""
            break
    nvcc = shutil.which("nvcc") or (str(cuda_dir / "bin/nvcc") if (cuda_dir / "bin/nvcc").exists() else "")
    line(bool(ver or nvcc), "CUDA toolkit", f"{ver or '?'}{' (nvcc found)' if nvcc else ' (no nvcc: cannot build CUDA code here)'}" if (ver or nvcc) else "not found")
    mode = run(["nvpmodel", "-q"]).replace("\n", " ")
    line(bool(mode) or None, "power mode", mode or "unknown (nvpmodel needs sudo here); 25W is slower than MAXN SUPER")
    mem = re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()) if Path("/proc/meminfo").exists() else None
    line(bool(mem), "free RAM", f"{int(mem.group(1)) // 1024} MB (CPU and GPU share it)" if mem else "n/a")

    print("== python packages: can they use the GPU?")
    gpu_ready: dict[str, str] = {}
    ct2 = mod("ctranslate2")
    if ct2:
        try:
            n = ct2.get_cuda_device_count()
            types = ct2.get_supported_compute_types("cuda") if n else []
        except Exception as e:  # noqa: BLE001
            n, types = 0, []
        line(n > 0, "ctranslate2 (Whisper)", f"v{ct2.__version__}, CUDA devices {n}" + (f", {sorted(types)}" if n else ", CPU only build"))
        if n:
            gpu_ready["faster-whisper"] = "STT_DEVICE=cuda"
    else:
        line(None, "ctranslate2 (Whisper)", "not installed")
    ort = mod("onnxruntime")
    if ort:
        prov = ort.get_available_providers()
        gpu = [p for p in prov if p in ("CUDAExecutionProvider", "TensorrtExecutionProvider")]
        line(bool(gpu), "onnxruntime", f"v{ort.__version__}, {', '.join(prov)}")
        if gpu:
            gpu_ready["onnxruntime"] = "sherpa-onnx / Piper / Silero on the GPU"
    else:
        line(None, "onnxruntime", "not installed")
    torch = mod("torch")
    if torch:
        ok = bool(torch.cuda.is_available())
        line(ok, "torch", f"v{torch.__version__}, cuda {'yes' if ok else 'no (a CPU wheel)'}")
        if ok:
            gpu_ready["torch"] = "Whisper (openai-whisper / transformers), Moonshine, Parakeet via NeMo"
    else:
        line(None, "torch", "not installed")
    trt = mod("tensorrt")
    line(bool(trt), "tensorrt", f"v{trt.__version__}" if trt else "not importable in this venv (JetPack ships it for the system python)")
    ll = mod("llama_cpp")
    if ll:
        try:
            off = bool(ll.llama_supports_gpu_offload())
        except Exception:  # noqa: BLE001
            off = False
        line(off, "llama-cpp-python", f"GPU offload {'yes' if off else 'no (CPU build)'}")
        if off:
            gpu_ready["llama-cpp-python"] = "FunctionGemma on the GPU"
    else:
        line(None, "llama-cpp-python", "not installed (needed only for INTENT_BACKEND=gemma)")
    print(f"[ -- ] whisper.cpp           {'binary found' if shutil.which('whisper-cli') or shutil.which('whisper-cpp') else 'not installed (a separate CUDA build)'}")

    print("== verdict")
    if gpu_ready:
        for k, v in gpu_ready.items():
            print(f"  GPU ready: {k}  ->  {v}")
    else:
        print("  Nothing here can use the GPU yet: Whisper runs on the CPU (what you have now).")
        print("  Routes, cheapest first (docs/gpu-speech.md): 1) a CUDA build of CTranslate2 or the jetson-containers")
        print("  image for faster-whisper, 2) whisper.cpp built with GGML_CUDA=1, 3) onnxruntime-gpu + sherpa-onnx.")
    if os.environ.get("STT_DEVICE"):
        print(f"  STT_DEVICE={os.environ['STT_DEVICE']} is set in this shell")


if __name__ == "__main__":
    main()
