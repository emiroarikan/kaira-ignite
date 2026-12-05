"""Record a live test through the real reader (`PhoneEarable`, T-23): raw events plus one result per second.

    python -m earable.record_live ws://<phone-ip>:8765/ws --seconds 120 --tag eduroam_rest_2min

Writes to data/ (gitignored):
    <tag>_raw.jsonl        one line per sensor event: {"rx": receiver time, "ch": "ppg"|"acc", "data": {...}}
    <tag>_features.csv     one row per second: t_s, hr_bpm, quality, motion, hrv_ms, resp_bpm, connected

Unlike `probe.py record`, this goes through the same reconnect logic as the hub, so dropouts show up the way
the hub sees them. The recording needs no internet, only the phone's relay on the local network.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import time
from pathlib import Path

from .messages import EarableFeatures
from .phone_ws import PhoneEarable


class _TeeEarable(PhoneEarable):
    """PhoneEarable that also writes every raw event to a file."""

    def __init__(self, *args, raw_fh, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.raw_fh = raw_fh

    async def _pump(self, sub, chans):
        async def tee():
            async for ev in sub:
                self.raw_fh.write(json.dumps({"rx": time.time(), "ch": chans[0].split(".")[0], "data": ev.data}) + "\n")
                yield ev

        await super()._pump(tee(), chans)


async def record(url: str, seconds: float, tag: str, out_dir: Path = Path("data")) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with (out_dir / f"{tag}_raw.jsonl").open("w") as raw, (out_dir / f"{tag}_features.csv").open("w", newline="") as fh:
        rows = csv.writer(fh)
        rows.writerow(["t_s", "hr_bpm", "quality", "motion", "hrv_ms", "resp_bpm", "connected"])

        def publish(f: EarableFeatures) -> None:
            r = lambda v: "" if v is None else round(v, 3)  # noqa: E731
            rows.writerow([round(f.ts - t0, 1), r(f.hr_bpm), r(f.quality), r(f.motion_level), r(f.hrv_rmssd_ms),
                           r(f.resp_rate_bpm), int(src.connected)])

        src = _TeeEarable(url, publish, raw_fh=raw)
        task = asyncio.create_task(src.run())
        await asyncio.sleep(seconds)
        task.cancel()
    return src.sessions


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m earable.record_live")
    p.add_argument("url", help="ws://<phone-ip>:8765/ws")
    p.add_argument("--seconds", type=float, default=120)
    p.add_argument("--tag", default=time.strftime("live_%Y%m%d_%H%M%S"))
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    sessions = asyncio.run(record(a.url, a.seconds, a.tag))
    print(f"sessions with data: {sessions} (more than 1 means it reconnected)")


if __name__ == "__main__":
    main()
