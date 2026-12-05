#!/usr/bin/env bash
# Build CTranslate2 (the engine under faster-whisper) WITH CUDA on the Jetson, so STT_DEVICE=cuda works (T-38).
# Run ON THE JETSON, from the repo, only when the station is not needed: it uses the CPU for an hour or more.
#
#   nohup bash scripts/build_ctranslate2_cuda.sh > ~/ct2-build.log 2>&1 &      # then: tail -f ~/ct2-build.log
#   bash scripts/build_ctranslate2_cuda.sh --check                              # only the pre-flight checks
#
# Why: the CTranslate2 wheel from PyPI for aarch64 is CPU only and the Jetson AI Lab index has no CUDA one (checked
# 2026-12-06). docs/gpu-speech.md, route 1. NOT RUN YET: written from CTranslate2's build instructions, untested here.
#
# What it touches: ~/build/CTranslate2 (source and build, safe to delete), ~/ct2 (install prefix) and, only after the build
# worked, the ctranslate2 package in this repo's .venv. Nothing with sudo. To undo:  .venv/bin/pip install --force-reinstall ctranslate2==4.9.2
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$PWD"; PY="$REPO/.venv/bin/python"; VER="${CT2_VERSION:-4.9.2}"
SRC="$HOME/build/CTranslate2"; PREFIX="$HOME/ct2"; JOBS="${JOBS:-2}"   # 2 jobs: nvcc needs a lot of RAM, 8 GB is shared
CHECK=0; [[ "${1:-}" == "--check" ]] && CHECK=1
say()  { echo "[$(date +%H:%M:%S)] $*"; }
fail() { say "FAIL: $*"; exit 1; }

say "== pre-flight"
[[ -f /etc/nv_tegra_release ]] || fail "this is not a Jetson"
[[ -x "$PY" ]] || fail "no $PY (run scripts/setup_jetson.sh first)"
NVCC="$(command -v nvcc || echo /usr/local/cuda/bin/nvcc)"; [[ -x "$NVCC" ]] || fail "nvcc not found (CUDA toolkit)"
say "nvcc: $("$NVCC" --version | tail -1)"
command -v cmake >/dev/null || fail "cmake missing (sudo apt install -y cmake: ask first, AGENTS.md rule 7 and 12)"
say "cmake: $(cmake --version | head -1)"
command -v git >/dev/null || fail "git missing"
CUDNN="$(ls /usr/include/cudnn_version.h /usr/include/aarch64-linux-gnu/cudnn_version.h 2>/dev/null | head -1)"
[[ -n "$CUDNN" ]] || fail "cuDNN headers not found (libcudnn-dev from JetPack)"
say "cuDNN headers: $CUDNN"
MEM_MB="$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)"; DISK_GB="$(df -BG --output=avail "$HOME" | tail -1 | tr -dc 0-9)"
say "free RAM ${MEM_MB} MB, free disk ${DISK_GB} GB"
[[ "$MEM_MB" -ge 3000 ]] || fail "less than 3 GB RAM free: stop the station (pkill -f 'python -m hub') and close Chromium first"
[[ "$DISK_GB" -ge 8 ]] || fail "less than 8 GB disk free"
pgrep -f "python.* -m hub" >/dev/null && say "WARNING: the station is running; the build will slow it down and may run out of memory"
"$PY" -c "import ctranslate2" 2>/dev/null && say "installed now: ctranslate2 $("$PY" -c 'import ctranslate2; print(ctranslate2.__version__)'), CUDA devices $("$PY" -c 'import ctranslate2; print(ctranslate2.get_cuda_device_count())')"
[[ "$CHECK" == 1 ]] && { say "pre-flight ok (--check: nothing built)"; exit 0; }

say "== source ($VER)"
mkdir -p "$HOME/build"
if [[ ! -d "$SRC/.git" ]]; then git clone --recursive --branch "v$VER" --depth 1 https://github.com/OpenNMT/CTranslate2.git "$SRC" || fail "git clone"; fi
cd "$SRC" || fail "no $SRC"

say "== configure (CUDA architecture 8.7 = Orin, Ruy for the CPU part, no MKL on ARM)"
rm -rf build && mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" -DBUILD_CLI=OFF \
  -DWITH_CUDA=ON -DWITH_CUDNN=ON -DCUDA_ARCH_LIST="8.7" -DCMAKE_CUDA_ARCHITECTURES=87 \
  -DWITH_MKL=OFF -DWITH_RUY=ON -DOPENMP_RUNTIME=COMP || fail "cmake configure (see the lines above)"

say "== build with $JOBS jobs (this is the long part: expect 40 to 90 minutes)"
nice -n 10 make -j"$JOBS" || fail "make (out of memory? run again with JOBS=1)"
make install || fail "make install"

say "== python wheel"
cd "$SRC/python" || fail "no python dir"
"$PY" -m pip install -q -r install_requirements.txt wheel setuptools || fail "build requirements"
CTRANSLATE2_ROOT="$PREFIX" "$PY" setup.py -q bdist_wheel || fail "wheel build"
WHEEL="$(ls -t dist/ctranslate2-*.whl | head -1)"; [[ -n "$WHEEL" ]] || fail "no wheel produced"
say "built $WHEEL"

say "== install into the venv, then check"
LD_LIBRARY_PATH="$PREFIX/lib:/usr/local/cuda/lib64:${LD_LIBRARY_PATH:-}" "$PY" -m pip install --force-reinstall --no-deps "$WHEEL" || fail "pip install"
N="$(LD_LIBRARY_PATH="$PREFIX/lib:/usr/local/cuda/lib64:${LD_LIBRARY_PATH:-}" "$PY" -c 'import ctranslate2; print(ctranslate2.get_cuda_device_count())' 2>&1 | tail -1)"
say "CUDA devices seen by CTranslate2: $N"
if [[ "$N" == "1" ]]; then
  say "DONE. Put this in .env:   STT_DEVICE=cuda"
  say "If 'import ctranslate2' later fails to find libctranslate2.so, start the station with:"
  say "  export LD_LIBRARY_PATH=$PREFIX/lib:/usr/local/cuda/lib64:\$LD_LIBRARY_PATH"
  say "Then measure:  STT_DEVICE=cuda $PY scripts/bench_stt.py --wav-dir data/bench --models tiny.en,base.en,small.en"
else
  fail "built, but CTranslate2 sees no GPU (output above). Undo: $PY -m pip install --force-reinstall ctranslate2==$VER"
fi
