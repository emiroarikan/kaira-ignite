"""T-02 probe: look at what the OpenEarable gives through the phone's WebSocket connector.

Usage (phone app: Settings > Connectors > Network Connector on, earable connected):
    python earable/probe.py list   ws://<phone-ip>:8765/ws
    python earable/probe.py record ws://<phone-ip>:8765/ws --seconds 60

`list` prints connected devices, sensors and the available sampling-rate configurations.
`record` switches on the demo sensors (they are off by default and send nothing), subscribes to
every sensor and writes one JSON line per event to data/ (gitignored).
"""
import argparse
import asyncio
import json
import logging
import time
from pathlib import Path

from open_wearables.ipc import OpenWearableIPCClient

log = logging.getLogger("earable.probe")

# Sensor configuration names and value keys as `list` prints them. The IMU is one setting for
# accelerometer, gyroscope and magnetometer together.
DEMO_CONFIG = {
    "9-Axis IMU": "50.0 stream",
    "Pulse Oximeter": "50.0 stream",
    "Skin Temperature Sensor": "4.0 stream",
}


async def list_info(url: str) -> None:
    async with OpenWearableIPCClient(url) as client:
        devices = await client.list_connected()
        if not devices:
            print("No connected wearable. Connect the earable in the app first.")
            return
        for dev in devices:
            print(f"\n== {dev.name} ({dev.device_id}) type={dev.type}")
            print("capabilities:", dev.capabilities)
            for s in await client.list_sensors(dev.device_id):
                print(f"  sensor {s.sensor_id}: {s.name} axes={s.axis_names} units={s.axis_units}")
            for c in await client.list_sensor_configurations(dev.device_id):
                rates = [f"{v.key}({v.frequency_hz})" for v in c.values]
                print(f"  config {c.name} [{c.unit}] off={c.off_value}: {', '.join(rates)}")


async def record(url: str, seconds: float, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    async with OpenWearableIPCClient(url) as client:
        devices = await client.list_connected()
        if not devices:
            print("No connected wearable.")
            return
        dev = devices[0]
        wearable = client.wearable(dev.device_id)
        for name, key in DEMO_CONFIG.items():
            await wearable.actions.set_sensor_configuration(name, key)
        sensors = await client.list_sensors(dev.device_id)
        subs = [await wearable.streams.sensor_values(sensor_id=s.sensor_id) for s in sensors]
        print(f"Recording {len(subs)} sensors from {dev.name} for {seconds:.0f} s -> {out}")
        t_end = time.time() + seconds

        async def pump(sub, sensor_id: str, fh) -> None:
            async for ev in sub:
                counts[sensor_id] = counts.get(sensor_id, 0) + 1
                fh.write(json.dumps({"rx": time.time(), "sensor": sensor_id, "data": ev.data}) + "\n")

        with out.open("w") as fh:
            tasks = [asyncio.create_task(pump(sub, s.sensor_id, fh)) for sub, s in zip(subs, sensors)]
            await asyncio.sleep(max(0.0, t_end - time.time()))
            for sub in subs:
                await sub.close()
            for t in tasks:
                t.cancel()
    print("Events per sensor:", counts)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["list", "record"])
    p.add_argument("url")
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--out", type=Path, default=Path("data") / f"earable_{int(time.time())}.jsonl")
    a = p.parse_args()
    if a.mode == "list":
        asyncio.run(list_info(a.url))
    else:
        asyncio.run(record(a.url, a.seconds, a.out))


if __name__ == "__main__":
    main()
