"""T-05 on real data: replay raw recordings through `EarableProcessor` and the hub's `Brain`.

    python -m earable.eval_rest                    # the recordings in data/
    python -m earable.eval_rest data/x_raw.jsonl   # one file

Time is simulated from the receiver timestamps (`rx`) of the recording, so a 2 minute file takes a few
seconds. It follows what `PhoneEarable` does: samples are pushed one by one with their device timestamp, once per
second `compute()` runs (no `now`), and the result is replaced by "no data" when no PPG sample arrived in the
last 3 s of receiver time. The brain gets `ts = rx time` and is ticked once per second.

All recordings so far are at rest, so every StressEvent here is a false alarm.
Two raw formats are read: `{"rx", "sensor", "data"}` (probe.py) and `{"rx", "ch", "data"}` (record_live.py).
"""
from __future__ import annotations

import json
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from hub.brain import Brain, BrainConfig
from hub.messages import StressEvent

from .fall import FallDetection, FallWatcher
from .messages import EarableFeatures, SignalChunk
from .pipeline import EarableProcessor

DATA = Path(__file__).resolve().parent.parent / "data"
FS_HZ = 50.0
STALE_S = 3.0  # same as PhoneEarable.stale_s
GROUPS = {  # raw sensor id or record_live tag -> (prefix, channel order of `values`)
    "photoplethysmography_3": ("ppg", ["red", "ir", "green", "ambient"]),
    "ppg": ("ppg", ["red", "ir", "green", "ambient"]),
    "accelerometer_0": ("acc", ["x", "y", "z"]),
    "acc": ("acc", ["x", "y", "z"]),
}


@dataclass
class Event:
    rx: float  # receiver Unix time
    prefix: str  # "ppg" or "acc"
    ts: float  # device time, seconds
    values: list[float]


def load_events(path: Path) -> list[Event]:
    """Raw events of the PPG and the main accelerometer, in arrival order. Other sensors are skipped."""
    out = []
    for line in Path(path).read_text().splitlines():
        d = json.loads(line)
        g = GROUPS.get(d.get("sensor") or d.get("ch"))
        if g is not None:
            out.append(Event(d["rx"], g[0], d["data"]["timestamp"] / 1e6, d["data"]["values"]))
    return out


def feature_stream(events: Iterable[Event], period_s: float = 1.0, stale_s: float = STALE_S,
                   stall_s: float = 5.0) -> Iterator[EarableFeatures]:
    """Yield one `EarableFeatures` per `period_s` of receiver time, like `PhoneEarable._publisher` (ts = rx time).

    After `stall_s` without PPG the live reader reconnects with a fresh pipeline (`PhoneEarable._watchdog`); the
    same reset is done here when PPG arrives again after such a gap."""
    proc, last_ppg = EarableProcessor(), None
    it = iter(events)
    ev = next(it, None)
    if ev is None:
        return
    now = ev.rx + period_s
    while ev is not None:
        while ev is not None and ev.rx <= now:
            if ev.prefix == "ppg" and last_ppg is not None and ev.rx - last_ppg > stall_s:
                proc = EarableProcessor()
            for name, v in zip(GROUPS[ev.prefix][1], ev.values):
                proc.push(SignalChunk(ev.ts, FS_HZ, f"{ev.prefix}.{name}", [float(v)]))
            if ev.prefix == "ppg":
                last_ppg = ev.rx
            ev = next(it, None)
        if last_ppg is not None and now - last_ppg < stale_s:
            f = proc.compute()
            f.ts = now
        else:
            f = EarableFeatures(ts=now)
        yield f
        now += period_s


@dataclass
class Report:
    name: str
    cfg_name: str
    seconds: int = 0
    with_hr: int = 0
    q_bins: dict[str, int] = field(default_factory=lambda: {"0": 0, "<0.3": 0, "0.3-0.6": 0, ">=0.6": 0})
    hrs: list[float] = field(default_factory=list)
    motions: list[float] = field(default_factory=list)
    baseline: float | None = None
    stress_events: int = 0
    rej_no_hr: int = 0
    rej_quality: int = 0
    rej_motion: int = 0
    hr_after_warmup: int = 0
    seconds_after_warmup: int = 0


def evaluate(path: Path, cfg: BrainConfig, cfg_name: str, warmup_s: int = 20) -> Report:
    r = Report(Path(path).name, cfg_name)
    brain = Brain(cfg)
    for i, f in enumerate(feature_stream(load_events(path))):
        r.seconds += 1
        r.q_bins["0" if f.quality == 0 else "<0.3" if f.quality < 0.3 else "0.3-0.6" if f.quality < 0.6 else ">=0.6"] += 1
        if f.motion_level is not None:
            r.motions.append(f.motion_level)
        if i >= warmup_s:
            r.seconds_after_warmup += 1
            r.hr_after_warmup += f.hr_bpm is not None
        if f.hr_bpm is not None:
            r.with_hr += 1
            r.hrs.append(f.hr_bpm)
        if f.hr_bpm is None:
            r.rej_no_hr += 1
        elif f.quality < cfg.min_quality:
            r.rej_quality += 1
        elif (f.motion_level or 0.0) > cfg.max_motion:
            r.rej_motion += 1
        for m in brain.handle(f) + brain.tick(f.ts):
            r.stress_events += isinstance(m, StressEvent)
    r.baseline = brain.baseline
    return r


def imu_falls(events: Iterable[Event], period_s: float = 1.0) -> tuple[list[FallDetection], float, float]:
    """Run the IMU fall detector over the accelerometer events, once per `period_s` of receiver time (T-15).

    Returns (detections, peak acceleration / median magnitude over the recording, seconds of accelerometer data)."""
    acc = [e for e in events if e.prefix == "acc"]
    if not acc:
        return [], 0.0, 0.0
    proc, watcher, found, now = EarableProcessor(), FallWatcher(), [], acc[0].rx + period_s
    for e in acc:
        while e.rx > now:
            det = watcher.check(proc)
            if det is not None:
                found.append(det)
            now += period_s
        for name, v in zip(GROUPS["acc"][1], e.values):
            proc.push(SignalChunk(e.ts, FS_HZ, f"acc.{name}", [float(v)]))
    mags = [sum(v * v for v in e.values) ** 0.5 for e in acc]
    return found, max(mags) / statistics.median(mags), acc[-1].ts - acc[0].ts


def default_files() -> list[Path]:
    names = ["eduroam_rest_2min_raw.jsonl", "eduroam_dropout_raw.jsonl", "earable_hr_60s.jsonl", "earable_stream_test.jsonl"]
    return [DATA / n for n in names if (DATA / n).exists()]


def _iqr(x: list[float]) -> str:
    if len(x) < 4:
        return "-"
    q = statistics.quantiles(x, n=4)
    return f"{statistics.median(x):.1f} (IQR {q[0]:.1f} to {q[2]:.1f})"


def format_report(rs: list[Report]) -> str:
    lines = ["| Recording | Config | Seconds | HR (all / after 20 s) | Quality 0 / <0.3 / 0.3-0.6 / >=0.6 | HR median (IQR) | Baseline | Stress events | Rejected: no HR / quality / motion |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rs:
        q = r.q_bins
        warm = f"{100 * r.hr_after_warmup / max(1, r.seconds_after_warmup):.0f}%"
        lines.append(f"| {r.name} | {r.cfg_name} | {r.seconds} | {100 * r.with_hr / max(1, r.seconds):.0f}% / {warm} | "
                     f"{q['0']} / {q['<0.3']} / {q['0.3-0.6']} / {q['>=0.6']} | {_iqr(r.hrs)} | "
                     f"{'-' if r.baseline is None else f'{r.baseline:.1f}'} | {r.stress_events} | "
                     f"{r.rej_no_hr} / {r.rej_quality} / {r.rej_motion} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if {"-h", "--help"} & set(args):
        print(__doc__)
        return
    files = [Path(a) for a in args] or default_files()
    rs = []
    for p in files:
        for name, cfg in (("default", BrainConfig()), ("demo", BrainConfig.demo())):
            rs.append(evaluate(p, cfg, name))
    print(format_report(rs))
    for p in files:
        found, peak, secs = imu_falls(load_events(p))
        print(f"{p.name}: IMU fall detections {len(found)} in {secs:.0f} s of accelerometer data, peak {peak:.2f} x median magnitude")
    for r in rs[::2]:
        if r.motions:
            print(f"{r.name}: motion_level median {statistics.median(r.motions):.3f}, max {max(r.motions):.3f}")


if __name__ == "__main__":
    main()
