# Using the Jetson's GPU for speech (T-42, D-025)

Merged into `emirhan/final` on 6 Dec 2026 (the task was T-38 and the decision D-023 on the night branch; renumbered at the merge). Status: **written down, not run on the Jetson.** The code side is done (`STT_DEVICE`, below); what the Jetson can do today is
unknown until you run `scripts/test_jetson.sh --probe`. Commands in the routes are from memory of the tools' own docs and
must be checked against the JetPack version on the day.

## Where we are

The Orin Nano's GPU does nothing for us today. Whisper runs on the CPU (`faster-whisper`, CTranslate2 from the PyPI
aarch64 wheel, which is a **CPU-only build**), the person detection runs on the OAK camera's own chip, the voice is a cloud
call, and the transcription of every sound segment competes with Chromium, the hub and the OAK driver for six CPU cores.
That is why a phrase sometimes takes 4 to 23 s and the listener drops speech ("transcription is behind"). Moving the
speech model to the GPU frees the CPU and is the biggest speed-up we can get without a new model.

Memory is shared (8 GB for CPU and GPU together). Whisper `small.en` in 16-bit needs about 1 GB, `base.en` about 0.5 GB.

## What the Jetson reported (probe, 2026-12-06)

JetPack R36.4.4, **CUDA 12.6.11 with `nvcc`**, power mode 25 W, 5.8 GB RAM free. `ctranslate2` 4.9.2 is the **CPU-only** wheel
(0 CUDA devices), `onnxruntime` 1.23.2 has only the CPU provider, no torch, no llama-cpp-python, no whisper.cpp.
So nothing uses the GPU today, but building CUDA code here is possible.

What the Jetson AI Lab package index (`pypi.jetson-ai-lab.io/jp6/cu126`) offers for Python 3.10, checked 2026-12-06:
`onnxruntime-gpu` 1.23 and 1.24, `torch`, `torchaudio`, `torch-tensorrt`, `llama-cpp-python` 0.3.14 (all aarch64 wheels).
Its `ctranslate2` entries are only mirrors of the CPU wheels from PyPI: **there is no ready CUDA CTranslate2**.
No `sherpa-onnx`, Whisper or Moonshine package there either.

So route 1 (build CTranslate2 with CUDA) is a build, and `scripts/build_ctranslate2_cuda.sh` does it (not run yet: it
needs an hour or more of CPU, so not while the station is needed). The shortest ready-made routes are `onnxruntime-gpu`
(then a model that runs on onnxruntime) and `llama-cpp-python` with its GPU build for `INTENT_BACKEND=gemma`.

## First: measure what is there

```bash
scripts/test_jetson.sh --probe          # updates the code, then prints what the GPU can use (changes nothing)
```

It lists the JetPack and CUDA versions, the power mode, free RAM, and whether CTranslate2, onnxruntime, torch,
llama-cpp-python and TensorRT can use the GPU, then names what is ready.

## The code side (done)

`STT_DEVICE=cpu|cuda|auto` and `STT_COMPUTE` in `.env` (`.env.example`). Default `cpu`: nothing changes. With `cuda` the model
loads on the GPU if CTranslate2 reports a CUDA device, else the CPU is used and the log says why; a GPU that fails to
load the model also falls back. Measure the difference with the same sentences:

```bash
STT_DEVICE=cuda python scripts/bench_stt.py --wav-dir data/bench --models tiny.en,base.en,small.en
STT_DEVICE=cpu  python scripts/bench_stt.py --wav-dir data/bench --models tiny.en,base.en,small.en
```

## Routes to a GPU model, cheapest first

| # | Route | What it takes | Watch out for |
|---|---|---|---|
| 1 | **CTranslate2 with CUDA** (keeps faster-whisper and all our code) | Build CTranslate2 with `-DWITH_CUDA=ON -DWITH_CUDNN=ON` for the Orin's architecture (sm_87), then its Python wrapper, into our venv. Or the build recipe from the jetson-containers project, if Docker is acceptable. | The build takes a long time on the Orin Nano and a lot of RAM (use `-j2`). It is a dependency decision (AGENTS.md rule 7): it must stay out of `requirements.txt` and have a documented script. |
| 2 | **whisper.cpp built with CUDA** (`GGML_CUDA=1`) | Build once, download a `ggml-*.bin` model, run its server or CLI; we would add a `STT_BACKEND=whispercpp` that posts the audio to it. | A new backend to write and test (not done). A second process holding GPU memory. |
| 3 | **onnxruntime-gpu + sherpa-onnx** (opens Moonshine, Parakeet, Zipformer) | An onnxruntime wheel built for JetPack's CUDA (the Jetson AI Lab package index), sherpa-onnx with the CUDA provider. | A new backend (not done), and a version match with the installed CUDA and cuDNN. Check that the wheel exists for the JetPack in use before starting. |

My order: run the probe, then try route 1 on a day without a demo (the build can be left to run), and only if it does not
work try route 3. The GPU also helps other things on the list: the open-vocabulary object finder (T-35, NanoOWL) and
`INTENT_BACKEND=gemma` (llama-cpp-python built with CUDA, `n_gpu_layers=-1`).

## Also check: the power mode

`nvpmodel -q` shows it (T-01 noted 25 W). JetPack 6.2 added a faster "MAXN SUPER" mode for the Orin Nano that raises the CPU
and GPU clocks, and `jetson_clocks` pins them. Both need `sudo`, and the supply must carry the load (the 19 V supply for the
demo table is still open in T-01). Change it only when both of you agree (AGENTS.md rule 12), and watch `tegrastats` for
temperature during a 10 minute run (T-17).
