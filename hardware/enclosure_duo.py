"""KAIRA IGNITE base station, two-part version (T-10). Simplest of the three enclosure scripts.

No neck, no separate head: one rounded shell holds everything and one back cover closes it.

    shell : face with the screen window, the OAK-D Lite slot above the screen, sides, top and a flat floor.
            Leans back by TILT degrees. Prints face down on the bed with no supports.
    cover : flat plate in the back opening, 4 M3 x 12 screws cut their own thread in the shell's bosses. Two posts press the screen
            against the face; a notch at the bottom left lets the 19 V cable out.

The screen is centred; 90-degree adapters turn its HDMI and USB cables to the back. The Jetson stands in the
back right corner with its ports facing left, so all cables stay inside; nothing is screwed to the borrowed
hardware. The OAK-D Lite goes into its slot from inside (the slot is open at the back) and looks out through
an opening with a 1.5 mm lip; its 90-degree USB-C plug sits in a pocket on the port's edge.
Speakers stay outside (the Hama E80 stand next to it).

Parametric: every size is a variable below (mm). Rebuild:

    /Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_duo.py

Writes hardware/enclosure/duo/: enclosure_duo.blend, stl/{shell,cover}.stl, previews/*.jpg and prints a
report (watertight, overlaps with the bought parts and each other, size on the bed).
Axes: X = width (0 is the centre), Y = depth (-Y is the front), Z = up (0 = desk).
Bought-part sizes are vendor numbers until measured (enclosure-dimensions.md, depth_scan.py).
"""
import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from enclosure_buddy import Multi, bbox, is_watertight, look, material, volume  # noqa: E402


def boolean(target, tool, op="DIFFERENCE", keep_tool=False):
    """Exact boolean; hole tolerant, because the cutters overlap each other (vents, slots, holes)."""
    mod = target.modifiers.new("bool", "BOOLEAN")
    mod.operation, mod.object, mod.solver = op, tool, "EXACT"
    mod.use_self, mod.use_hole_tolerant = True, True
    ev = target.evaluated_get(bpy.context.evaluated_depsgraph_get())
    new = bpy.data.meshes.new_from_object(ev)
    old = target.data
    target.modifiers.remove(mod)
    target.data = new
    bpy.data.meshes.remove(old)
    if not keep_tool:
        bpy.data.objects.remove(tool, do_unlink=True)

OUT = os.path.join(HERE, "enclosure", "duo")
FACE_IMAGE = os.path.join(HERE, "enclosure", "buddy", "screen_face.png")  # only for the renders

# ---------------------------------------------------------------- parameters (mm)
WALL = 1.6                        # 4 lines of a 0.4 nozzle; 2.4 took 7 h to print, this 4 h 44 min
FIT = 0.4                         # gap around bought parts and between the two printed parts

# Waveshare 7" in its case, measured 2026-12-05 (19 x 11.5 x 1.5 cm). Its inputs are on its left side.
SCREEN_W, SCREEN_H, SCREEN_D = 190.0, 115.0, 15.0
# picture area: the case has 15 mm borders left and right, 10 mm top and bottom (measured) -> 160 x 95;
# the opening is 0.5 mm smaller all round so no glowing edge shows
WINDOW_W, WINDOW_H, WINDOW_R = 159.0, 94.0, 3.0
WINDOW_DX, WINDOW_DZ = 0.0, 0.0                   # if the active area is off-centre in the case

# Jetson Orin Nano dev kit, measured 9 x 10 x 3.5 cm. It stands to the right behind the screen with its
# port edge (JET_Y long) facing left, into the cable bay, where the screen's inputs are too.
JET_X, JET_Y, JET_H = 90.0, 100.0, 35.0
CABLE_GAP = 6.0                   # between the screen's back and the Jetson's front

# OAK-D Lite, measured 9 x 2.6 x 1.7 cm (width, height, depth incl. the fins)
OAK_W, OAK_H, OAK_D = 90.0, 26.0, 17.0
# Its USB-C port is on a long edge, ~28 mm from one end. A 90-degree USB-C cable turns the plug to the back
# inside a pocket on that edge. The pocket spans the middle 60 mm, so the port fits whichever end it is near.
OAK_PORT = "bottom"               # "bottom" or "top": the edge with the port, lenses facing the room (checked)
POCKET_W, POCKET_H = 60.0, 14.0   # room for the angled plug's head
LIP = 1.5                         # the face overlaps the camera's front by this much all round

# The screen's HDMI and USB plugs stick out 65 mm from its left side (measured). Straight plugs would need a
# 70 mm left bezel. With 90-degree adapters that turn the cables to the back they need about 20 mm, and the
# screen is centred with the same gap on the right, so the face stays symmetric.
ANGLED_ADAPTERS = True
LEFT_GAP, RIGHT_GAP = (22.0, 22.0) if ANGLED_ADAPTERS else (70.0, 3.0)
CHIN = 28.0                       # inside floor to the screen's bottom edge (air holes go here)
TILT = 10.0                       # the whole station leans back this much
HEX = 14.0                        # hexagon vent holes: across the flats
HEX_PITCH = 17.0                  # centre to centre (3 mm bars)
R_FRONT = 26.0                    # corner radius seen from the front
EDGE = 7.0                        # rounding of the face's rim

# ---------------------------------------------------------------- derived
IN_W = SCREEN_W + LEFT_GAP + RIGHT_GAP
SX = -IN_W / 2 + LEFT_GAP + SCREEN_W / 2         # the screen's centre in x (right of the box's centre)
SCREEN_Z0 = WALL + CHIN                         # screen bottom, body frame
PB = POCKET_H if OAK_PORT == "bottom" else 0.0
PT = POCKET_H if OAK_PORT == "top" else 0.0
OAK_Z0 = SCREEN_Z0 + SCREEN_H + FIT + WALL + PB  # bottom of the camera slot
BODY_W = IN_W + 2 * WALL
BODY_H = OAK_Z0 + OAK_H + FIT + PT + WALL
T = math.radians(TILT)
# deep enough that the Jetson fits behind the screen in the leaning box (see the check in the report)
DEPTH = math.ceil((JET_Y + CABLE_GAP + 3 + JET_H * math.tan(T)) * math.cos(T) + 2 * WALL + SCREEN_D + 2)

# Body frame: x right, y back from the face (0 = face), z up from the box's bottom edge.
# World: the body leans back about its front bottom edge, then everything below the desk is cut off.
B = Matrix.Translation((0, 0, -1.0)) @ Matrix.Rotation(-T, 4, "X")  # 1 mm under the desk: a clean cut


def world_y(y_b, z):
    """World y where the body plane y = y_b crosses world height z."""
    return y_b / math.cos(T) + z * math.tan(T)


def hex_vents(multi, plane, u0, u1, v0, v1, depth, keep=lambda u, v: True):
    """Honeycomb of hexagonal holes. plane(u, v) gives the body-frame matrix of one hole: its local z is the
    hole's axis and local x points to a corner. Rows run along v; corners point along u (for a wall that prints
    standing up, make u the print direction: a pointed top needs no support)."""
    r = HEX / math.sqrt(3)                      # corner radius of the hexagon
    du = HEX_PITCH * math.sqrt(3) / 2
    n = 0
    for i in range(int((u1 - u0 - 2 * r) // du) + 1):
        u = u0 + r + i * du
        off = HEX_PITCH / 2 if i % 2 else 0.0
        for j in range(int((v1 - v0 - HEX - off) // HEX_PITCH) + 1):
            v = v0 + HEX / 2 + off + j * HEX_PITCH
            if keep(u, v):
                bmesh.ops.create_cone(multi.bm, cap_ends=True, segments=6, radius1=r, radius2=r, depth=depth,
                                      matrix=B @ plane(u, v))
                n += 1
    return n


def body_slab(w, h, y0, y1, r, z0, r_front=0.0, r_back=0.0):
    """Rounded rectangle (w wide, h tall, corner radius r) seen from the front, from depth y0 to y1."""
    m = B @ Matrix.Translation((0, y1, z0 + h / 2)) @ Matrix.Rotation(math.radians(90), 4, "X")
    return dict(w=w, d=h, h=y1 - y0, r=r, r_top=r_front, r_bot=r_back, matrix=m)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system, sc.unit_settings.scale_length, sc.unit_settings.length_unit = "METRIC", 0.001, "MILLIMETERS"
    w = WALL
    D = DEPTH

    # ======== shell: outer solid minus a cavity that is open at the back
    m = Multi()
    m.slab(**body_slab(BODY_W, BODY_H, 0, D, R_FRONT, 0, r_front=EDGE, r_back=1.0))
    shell = m.obj("shell")
    # source of the flat floor: the outer shape shrunk by half a wall, so no face lies on the shell's own
    # (coplanar faces break the exact boolean)
    m = Multi()
    m.slab(**body_slab(BODY_W - w, BODY_H - w, w / 2, D - 0.3, R_FRONT - w / 2, w / 2, r_front=EDGE - w / 2))
    floor_src = m.obj("floor_src")
    cut = Multi()
    cut.slab(**body_slab(IN_W, BODY_H - 2 * w, w, D + 5, R_FRONT - w, w))
    boolean(shell, cut.obj("cavity"))

    # flat floor: the outer shape between the desk and z = WALL (the leaning bottom wall dips below the desk)
    fb = Multi()
    fb.box((BODY_W + 50, D * 3, w + 3.7), (0, D, (w - 3.7) / 2))  # z from -3.7 to WALL
    boolean(floor_src, fb.obj("floor_box"), "INTERSECT")

    add = Multi()
    # camera slot block above the screen (grows from the face, so it prints without supports)
    blk_w = OAK_W + 2 * FIT + 2 * w
    blk_d = OAK_D + FIT + w / 2                       # starts inside the face wall, open at the back
    blk_z0 = OAK_Z0 - PB - w
    blk_h = BODY_H - w / 2 - blk_z0                   # up into the top wall
    add.box((blk_w, blk_d, blk_h), (SX, w / 2 + blk_d / 2, blk_z0 + blk_h / 2), matrix=B)
    # two ribs the screen's bottom edge rests on
    for sx in (-1, 1):
        add.box((w, SCREEN_D + w / 2, SCREEN_Z0 - EDGE), (SX + sx * (SCREEN_W / 2 - 15), (SCREEN_D + w / 2) / 2 + w / 2,
                (SCREEN_Z0 + EDGE) / 2), matrix=B)  # from EDGE up, so they stay inside the rounded rim
    # four bosses for the cover screws, on the side walls at the back; a cone under each so it prints
    boss_len = 14.0
    # bottom pair on the straight side walls, top pair in the rounded corners; all 1 mm into the wall
    ri = R_FRONT - w
    arc = (ri - 3.5) / math.sqrt(2)
    bosses = [(sx * (IN_W / 2 - 3.5), w + JET_H + 12) for sx in (-1, 1)]  # above the Jetson
    bosses += [(sx * (IN_W / 2 - ri + arc), BODY_H - w - ri + arc) for sx in (-1, 1)]
    for bx, bz in bosses:
        add.cyl(4.5, boss_len, (bx, D - w - FIT - boss_len / 2, bz), rot=(90, 0, 0), seg=32, matrix=B)
    boolean(shell, add.obj("shell_add"), "UNION")
    cones = Multi()  # radius 4.2 at the boss front end down to 1 over 9 mm, 1 mm into the boss
    for bx, bz in bosses:
        y = D - w - FIT - boss_len
        mm = B @ Matrix.Translation((bx, y - 3.5, bz)) @ Matrix.Rotation(math.radians(-90), 4, "X")
        bmesh.ops.create_cone(cones.bm, cap_ends=True, segments=32, radius1=1.0, radius2=4.2, depth=9, matrix=mm)
    boolean(shell, cones.obj("boss_cones"), "UNION")
    boolean(shell, floor_src, "UNION")

    # Jetson: on the floor in the back right corner; its ports face left, into the cable bay.
    # Short rails on both sides at its front and back ends; the ports in between stay free.
    jet_y1 = world_y(D - w - FIT, w) - 2.0          # back edge, just in front of the cover
    jet_y0 = jet_y1 - JET_Y
    jet_x1 = IN_W / 2 - 10.0  # clear of the rounded bottom corner
    jet_x0 = jet_x1 - JET_X
    rails = Multi()
    for yc in (jet_y0 + 6, jet_y1 - 6):
        for xr in (jet_x0 - FIT - w / 2, jet_x1 + FIT + w / 2):
            rails.box((w, 12, 5), (xr, yc, w + 2))
    boolean(shell, rails.obj("rails"), "UNION")

    cut = Multi()
    # screen window and the camera slot (open to the front)
    win = body_slab(WINDOW_W, WINDOW_H, -5, w + 0.5, WINDOW_R, SCREEN_Z0 + (SCREEN_H - WINDOW_H) / 2 + WINDOW_DZ)
    win["matrix"] = Matrix.Translation(B.to_3x3() @ Vector((SX + WINDOW_DX, 0, 0))) @ win["matrix"]
    cut.slab(**win)
    # camera slot behind the face wall, open at the back; the face keeps a LIP around the camera's front
    slot_d = OAK_D + FIT + 5
    cut.box((OAK_W + 2 * FIT, slot_d, OAK_H + FIT), (SX, w + slot_d / 2, OAK_Z0 + (OAK_H + FIT) / 2), matrix=B)
    boolean(shell, cut.obj("slot_cut"))
    cut = Multi()  # cutters that overlap each other go in separate passes (the exact solver needs that)
    cut.box((OAK_W - 2 * LIP, 3 * w, OAK_H - 2 * LIP), (SX, w / 2, OAK_Z0 + FIT / 2 + OAK_H / 2), matrix=B)
    boolean(shell, cut.obj("camera_window"))
    cut = Multi()  # pocket for the angled USB-C plug, on the port's edge, open at the back like the slot
    pz = OAK_Z0 - PB / 2 + 0.25 if OAK_PORT == "bottom" else OAK_Z0 + OAK_H + FIT + PT / 2 - 0.25
    cut.box((POCKET_W, slot_d, POCKET_H + 0.5), (SX, w + slot_d / 2, pz), matrix=B)
    boolean(shell, cut.obj("plug_pocket"))
    cut = Multi()
    # air: a smile of holes in the chin, low side slots (intake), top slots behind the camera (exhaust)
    for i in range(-7, 8):
        t = i / 7
        cut.cyl(2.2, 3 * w, (SX + t * 70, w / 2, SCREEN_Z0 * 0.55 - 7 * (1 - t * t) + 4), rot=(90, 0, 0), seg=16, matrix=B)
    # a column of holes in a wide left strip (straight plugs only): air in, and it balances the face
    for k in range(6 if LEFT_GAP - RIGHT_GAP > 15 else 0):
        cut.cyl(2.2, 3 * w, (-IN_W / 2 + LEFT_GAP / 2, w / 2, SCREEN_Z0 + 22 + k * 14), rot=(90, 0, 0), seg=16, matrix=B)
    for i in range(-6, 7):
        cut.box((4, D - OAK_D - 24, 3 * w), (i * 11, (OAK_D + D) / 2 + 2, BODY_H - w / 2), matrix=B)
    # 2.6 mm pilot holes, 12 mm deep: an M3 screw cuts its own thread in PLA (no heat inserts needed)
    for bx, bz in bosses:
        cut.cyl(1.3, 24, (bx, D - w - FIT, bz), rot=(90, 0, 0), seg=16, matrix=B)
    # everything under the desk
    cut.box((BODY_W + 50, D * 3, 100), (0, D, -50))
    boolean(shell, cut.obj("shell_cut"))
    # hexagon vents in both side walls: corners point back (+y), which is up when the shell prints face down
    side_rot = Matrix(((0, 0, 1, 0), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))  # local z -> x, local x -> y
    boss_lo = bosses[0][1]
    hx = Multi()
    for sx in (-1, 1):
        hex_vents(hx, lambda u, v, sx=sx: Matrix.Translation((sx * (BODY_W / 2 - w / 2), u, v)) @ side_rot,
                  EDGE + 8, D - 12, R_FRONT + 4, BODY_H - R_FRONT - 4, 3 * w,
                  keep=lambda u, v: not (u > D - 36 and abs(v - boss_lo) < 12))  # clear of the cover's bosses
    boolean(shell, hx.obj("side_hex"))

    # ======== cover: plate in the back opening
    cv = Multi()
    cv.slab(**body_slab(IN_W - 2 * FIT, BODY_H - 2 * w - 2 * FIT, D - w, D, R_FRONT - w - FIT, w + FIT))
    cover = cv.obj("cover")
    post_y0 = w + SCREEN_D + FIT
    posts = Multi()
    for sx in (-1, 1):  # posts that press the screen's upper half against the face
        posts.cyl(4.0, D - w + 1 - post_y0, (SX + sx * 70, (post_y0 + D - w + 1) / 2, SCREEN_Z0 + SCREEN_H - 20),
                  rot=(90, 0, 0), seg=24, matrix=B)
    boolean(cover, posts.obj("posts"), "UNION")
    cc = Multi()
    for bx, bz in bosses:
        cc.cyl(1.7, 10, (bx, D - w / 2, bz), rot=(90, 0, 0), seg=16, matrix=B)
    # cable notch at the bottom left, behind the cable bay: 19 V power (and a keyboard while developing)
    cc.box((50, D * 3, 22 + 100), (-IN_W / 2 + 8 + 25, D, w + 22 - 61))
    cc.box((BODY_W + 50, D * 3, 100), (0, D, w + FIT - 50))  # clear of the floor
    boolean(cover, cc.obj("cover_cut"))
    # hexagon vents over the cover, clear of its edge, the screw holes, the posts and the cable notch
    post_pts = [(SX + sx * 70, SCREEN_Z0 + SCREEN_H - 20) for sx in (-1, 1)]
    hw, hz0, hz1 = IN_W / 2 - FIT - 6, w + FIT + 32, BODY_H - w - FIT - 6
    rr = R_FRONT - w - FIT + 6                  # stay inside the rounded corners

    def cover_keep(x, z):
        cx = min(max(x, -hw + rr), hw - rr)
        cz = min(max(z, hz0 + rr - 26), hz1 - rr)
        if math.hypot(x - cx, z - cz) > rr - 6:
            return False
        if any(math.hypot(x - bx, z - bz) < 10 for bx, bz in bosses + post_pts):
            return False
        return not (x < -IN_W / 2 + 64 and z < 58)  # the cable notch

    hc = Multi()
    hex_vents(hc, lambda u, v: Matrix.Translation((v, D - w / 2, u)) @ Matrix.Rotation(math.radians(90), 4, "X"),
              hz0, hz1, -hw, hw, 3 * w, keep=lambda u, v: cover_keep(v, u))
    boolean(cover, hc.obj("cover_hex"))

    # ======== bought parts (not printed): fit check and renders
    refs = {}
    r = Multi()
    r.box((JET_X, JET_Y, JET_H), ((jet_x0 + jet_x1) / 2, (jet_y0 + jet_y1) / 2, w + JET_H / 2 + 0.05))
    refs["ref_jetson"] = r.obj("ref_jetson")
    r = Multi()
    r.box((SCREEN_W, SCREEN_D, SCREEN_H), (SX, w + 0.05 + SCREEN_D / 2, SCREEN_Z0 + 0.05 + SCREEN_H / 2), matrix=B)
    refs["ref_screen"] = r.obj("ref_screen")
    r = Multi()
    r.box((OAK_W, OAK_D, OAK_H), (SX, w + OAK_D / 2 + 0.05, OAK_Z0 + 0.05 + OAK_H / 2), matrix=B)
    refs["ref_oak_d_lite"] = r.obj("ref_oak_d_lite")
    extra = {"jetson_gap_to_screen_mm": round(jet_y0 - world_y(w + SCREEN_D, w + JET_H), 1),
             "cable_bay_mm": {"left_of_screen": LEFT_GAP, "left_of_jetson": round(jet_x0 + IN_W / 2, 1)}}
    return {"shell": shell, "cover": cover}, refs, extra


def check(parts, refs, extra):
    rep = {n: {"size_mm": bbox(o), "watertight": is_watertight(o), "volume_cm3": round(volume(o) / 1000, 1)}
           for n, o in parts.items()}
    rep["depth_mm"] = DEPTH
    rep.update(extra)
    clash = {}
    pairs = [(pn, p, rn, ref) for pn, p in parts.items() for rn, ref in refs.items()]
    pairs.append(("shell", parts["shell"], "cover", parts["cover"]))
    for an, a, bn, b in pairs:
        tmp = a.copy()
        tmp.data = a.data.copy()
        bpy.context.scene.collection.objects.link(tmp)
        boolean(tmp, b, "INTERSECT", keep_tool=True)
        v = volume(tmp)
        bpy.data.objects.remove(tmp, do_unlink=True)
        if v > 1.0:
            clash[f"{an}/{bn}"] = round(v, 1)  # mm3 of overlap; should be empty
    rep["overlap_mm3"] = clash
    # face down on the bed: the footprint is the face, the print height is the depth
    s = parts["shell"]
    inv = B.inverted()
    pts = [inv @ v.co for v in s.data.vertices]
    rep["shell_on_bed_mm"] = [round(max(p[i] for p in pts) - min(p[i] for p in pts), 1) for i in (0, 2, 1)]
    return rep


def renders(parts, refs):
    os.makedirs(os.path.join(OUT, "previews"), exist_ok=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = 1400, 1000
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 85
    sc.world = bpy.data.worlds.new("w")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.95, 0.93, 0.9, 1)
    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.15
    try:
        sc.view_settings.view_transform = "AgX"
    except TypeError:
        pass
    for name, mat in (("shell", material("shell", (0.97, 0.95, 0.92), rough=0.45)),
                      ("cover", material("cover", (1.0, 0.56, 0.4)))):
        parts[name].data.materials.clear()
        parts[name].data.materials.append(mat)
        for poly in parts[name].data.polygons:
            poly.material_index = 0
    scr = refs["ref_screen"]
    me = scr.data
    me.uv_layers.new()
    inv = B.inverted()
    lay = me.uv_layers.active.data
    z_mid = SCREEN_Z0 + SCREEN_H / 2 + WINDOW_DZ
    for poly in me.polygons:
        for li in poly.loop_indices:
            p = inv @ me.vertices[me.loops[li].vertex_index].co
            lay[li].uv = ((p.x - SX - WINDOW_DX + WINDOW_W / 2) / WINDOW_W, (p.z - z_mid + WINDOW_H / 2) / WINDOW_H)
    me.materials.append(material("face", (0.1, 0.13, 0.25), rough=0.2, emit_image=FACE_IMAGE))
    refs["ref_oak_d_lite"].data.materials.append(material("dark", (0.08, 0.08, 0.1), rough=0.3))
    refs["ref_jetson"].hide_render = True
    floor = Multi()
    floor.box((3000, 3000, 2), (0, 0, -1))
    floor.obj("desk").data.materials.append(material("desk", (0.55, 0.42, 0.32), rough=0.7))
    for loc, energy, size in (((-600, -700, 900), 1.4e7, 900), ((700, -300, 600), 5e6, 600), ((0, 800, 900), 6e6, 800)):
        ld = bpy.data.lights.new("l", "AREA")
        ld.energy, ld.size = energy, size
        lo = bpy.data.objects.new("l", ld)
        sc.collection.objects.link(lo)
        look(lo, loc, (0, 0, 100))
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.lens, cam.data.clip_end = 50, 20000
    sc.collection.objects.link(cam)
    sc.camera = cam
    target = (0, 30, 85)
    for name, loc, hide_cover in (("front_3q.jpg", (-420, -720, 360), False), ("front.jpg", (0, -900, 150), False),
                                  ("side.jpg", (900, 40, 140), False), ("back_3q.jpg", (460, 700, 420), False),
                                  ("back_open.jpg", (420, 720, 380), True)):
        parts["cover"].hide_render = hide_cover
        refs["ref_jetson"].hide_render = not hide_cover
        look(cam, loc, target)
        sc.render.filepath = os.path.join(OUT, "previews", name)
        bpy.ops.render.render(write_still=True)
    parts["cover"].hide_render = False


def export_stl(parts):
    os.makedirs(os.path.join(OUT, "stl"), exist_ok=True)
    for name, ob in parts.items():
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.wm.stl_export(filepath=os.path.join(OUT, "stl", f"{name}.stl"), export_selected_objects=True)


if __name__ == "__main__":
    parts, refs, extra = build()
    rep = check(parts, refs, extra)
    print("REPORT", json.dumps(rep))
    export_stl(parts)
    if "--no-render" not in sys.argv:
        renders(parts, refs)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "enclosure_duo.blend"))
    print("DONE")
