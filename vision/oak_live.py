"""Live OAK-D Lite viewer for bench tests: colour next to coloured depth, with distances.

Run:  python vision/oak_live.py        (q or Esc quits, click on the depth image to read a distance)
Not part of the hub; it only checks that the camera and depth work.
"""
import argparse
import time

import cv2
import depthai as dai
import numpy as np

MAX_MM = 4000  # colour scale for the depth picture: red = near, blue = 4 m or more


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=0, help="stop after N seconds (0 = until you quit)")
    args = ap.parse_args()

    click = {"xy": None}

    def on_mouse(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN and x >= 640:
            click["xy"] = (x - 640, y)

    with dai.Pipeline() as p:
        cam = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
        left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
        right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
        stereo = p.create(dai.node.StereoDepth)
        left.requestOutput((640, 400)).link(stereo.left)
        right.requestOutput((640, 400)).link(stereo.right)
        q_rgb = cam.requestOutput((640, 400)).createOutputQueue()
        q_depth = stereo.depth.createOutputQueue()
        p.start()

        cv2.namedWindow("OAK-D live")
        cv2.setMouseCallback("OAK-D live", on_mouse)
        rgb = depth = None
        t0 = t_fps = time.time()
        frames, fps = 0, 0.0
        while p.isRunning():
            a, b = q_rgb.tryGet(), q_depth.tryGet()
            if a is not None:
                rgb = a.getCvFrame()
            if b is not None:
                depth = b.getFrame()
                frames += 1
            if rgb is None or depth is None:
                time.sleep(0.005)
                continue
            if time.time() - t_fps >= 1:
                fps, frames, t_fps = frames / (time.time() - t_fps), 0, time.time()

            vis = cv2.applyColorMap(cv2.convertScaleAbs(np.clip(depth, 0, MAX_MM), alpha=255 / MAX_MM), cv2.COLORMAP_JET)
            vis[depth == 0] = 0
            h, w = depth.shape
            # "ahead": the nearest 10% of valid pixels in the middle third of the picture
            band = depth[:, w // 3 : 2 * w // 3]
            valid = band[band > 0]
            ahead = int(np.percentile(valid, 10)) if valid.size > 500 else None
            cv2.rectangle(vis, (w // 3, 0), (2 * w // 3, h - 1), (255, 255, 255), 1)
            text = f"{fps:.0f} fps   ahead: {ahead / 1000:.2f} m" if ahead else f"{fps:.0f} fps   ahead: no data"
            cv2.putText(vis, text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            if click["xy"]:
                x, y = click["xy"]
                patch = depth[max(y - 4, 0) : y + 5, max(x - 4, 0) : x + 5]
                patch = patch[patch > 0]
                label = f"{np.median(patch) / 1000:.2f} m" if patch.size else "no data"
                cv2.drawMarker(vis, (x, y), (255, 255, 255), cv2.MARKER_CROSS, 20, 2)
                cv2.putText(vis, label, (x + 10, y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

            cv2.imshow("OAK-D live", np.hstack([cv2.resize(rgb, (w, h)), vis]))
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            if args.seconds and time.time() - t0 > args.seconds:
                break
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
