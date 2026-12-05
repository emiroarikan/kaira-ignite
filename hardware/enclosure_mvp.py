"""KAIRA IGNITE base station enclosure, MVP (T-10).

Parametric: every size is a variable below (mm). Change a number, rebuild:

    /Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_mvp.py

Writes hardware/enclosure/: enclosure_mvp.blend, stl/*.stl, previews/*.png.
Axes: X = width (0 is the centre), Y = depth (0 = front, +Y = back), Z = up.
Almost all sizes are vendor numbers or guesses. See hardware/enclosure-mvp.md for what to verify.
"""
import math
import os

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "enclosure")

# ---------------------------------------------------------------- parameters (mm)
WALL = 2.0  # thinner = less plastic and faster, 3.0 = stiffer
TILT = 55.0  # screen angle from horizontal (desk consoles: 50-60)

# Waveshare 7" in its case (vendor ~191 x 115 x 17). VERIFY with the real unit.
SCREEN_W, SCREEN_H, SCREEN_D = 192.0, 116.0, 17.5
SCREEN_CLEAR = 0.4  # pocket clearance
WINDOW_W, WINDOW_H = 160.0, 92.0  # glass opening in the bezel (active area ~154 x 86)
BEZEL_MARGIN = 8.0  # bezel ring beyond the screen, all round
BEZEL_LIP = 3.0  # thickness of the bezel face

# Jetson Orin Nano dev kit (vendor footprint 100 x 79). VERIFY height, port side, holes.
JET_W, JET_D, JET_H = 100.0, 79.0, 30.0  # H = board + heatsink + fan, rough
JET_CLEAR = 1.5
JET_FOOT = 6.0  # posts under the board so air can pass below
JET_Y0 = 40.0  # distance of the board's front edge from the front face

# OAK-D Lite (vendor 91 x 28 x 17.5)
OAK_W, OAK_H, OAK_D = 91.0, 28.0, 17.5
OAK_RISER = 8.0  # lifts the lens so the bezel does not block the view downward

# Speakers: a generic round driver per slot. The Hama E80 (70 x 145 x 67) is too big for
# this MVP, so it stays on the desk. Change SPK_D to fit whatever you pick.
SPK_D, SPK_DEPTH = 45.0, 25.0

BODY_W = SCREEN_W + 2 * BEZEL_MARGIN  # same width as the bezel
BODY_D = 140.0
FRONT_H = 58.0  # height of the front face (speaker grilles live here)
FOOT_H = 6.0  # printed feet under the body (air under the floor)

# ---------------------------------------------------------------- derived
A = math.radians(TILT)
SIN, COS = math.sin(A), math.cos(A)
BEZEL_W = SCREEN_W + 2 * BEZEL_MARGIN
BEZEL_L = SCREEN_H + 2 * BEZEL_MARGIN  # also the slope length
BEZEL_T = SCREEN_D + BEZEL_LIP
Y_B = BEZEL_L * COS  # where the top flat starts
Z_TOP = FRONT_H + BEZEL_L * SIN
SPK_X = 70.0
SPK_Z = FRONT_H / 2


def slope_pt(s, t=0.0):
    """Point on the screen slope: s along the slope from its bottom edge, t out of the surface."""
    return Vector((0, s * COS - t * SIN, FRONT_H + s * SIN + t * COS))


# ---------------------------------------------------------------- helpers
class Multi:
    """Collects boxes and cylinders into one mesh, so one boolean applies many cuts."""

    def __init__(self):
        self.bm = bmesh.new()

    def box(self, size, loc, rot=(0, 0, 0)):
        m = Matrix.LocRotScale(Vector(loc), Euler([math.radians(r) for r in rot], "XYZ"), Vector(size))
        bmesh.ops.create_cube(self.bm, size=1.0, matrix=m)

    def cyl(self, r, h, loc, rot=(0, 0, 0), seg=40):
        m = Matrix.Translation(Vector(loc)) @ Euler([math.radians(a) for a in rot], "XYZ").to_matrix().to_4x4()
        bmesh.ops.create_cone(self.bm, cap_ends=True, cap_tris=False, segments=seg,
                              radius1=r, radius2=r, depth=h, matrix=m)

    def obj(self, name):
        me = bpy.data.meshes.new(name)
        self.bm.to_mesh(me)
        self.bm.free()
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        return ob


def prism(name, pts_yz, x0, x1):
    """Extrude a convex (y, z) profile along X."""
    bm = bmesh.new()
    left = [bm.verts.new((x0, y, z)) for y, z in pts_yz]
    right = [bm.verts.new((x1, y, z)) for y, z in pts_yz]
    bm.faces.new(left)
    bm.faces.new(right[::-1])
    n = len(pts_yz)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((left[i], left[j], right[j], right[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def boolean(target, tool, op="DIFFERENCE", keep_tool=False):
    mod = target.modifiers.new("bool", "BOOLEAN")
    mod.operation = op
    mod.object = tool
    mod.solver = "EXACT"
    mod.use_self = True  # operands are built from overlapping primitives
    ev = target.evaluated_get(bpy.context.evaluated_depsgraph_get())
    new = bpy.data.meshes.new_from_object(ev)
    old = target.data
    target.modifiers.remove(mod)
    target.data = new
    bpy.data.meshes.remove(old)
    if not keep_tool:
        bpy.data.objects.remove(tool, do_unlink=True)


def volume(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    v = bm.calc_volume()
    bm.free()
    return abs(v)


def is_watertight(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    ok = all(e.is_manifold for e in bm.edges)
    bm.free()
    return ok


def bbox(ob):
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return [round(h - l, 1) for l, h in zip(lo, hi)]


def color(ob, rgba):
    ob.color = rgba


# ---------------------------------------------------------------- build
def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.scale_length = 0.001
    sc.unit_settings.length_unit = "MILLIMETERS"

    w = WALL
    hw = BODY_W / 2

    # ---- body shell: outer profile minus cavity (open at the back)
    outer = [(0, 0), (BODY_D, 0), (BODY_D, Z_TOP), (Y_B, Z_TOP), (0, FRONT_H)]
    body = prism("base_body", outer, -hw, hw)

    s_top = (Z_TOP - w - (FRONT_H - w * COS)) / SIN
    yc = w * SIN + s_top * COS
    s_bot = (w - w * SIN) / COS
    zb = FRONT_H - w * COS + s_bot * SIN
    inner = [(w, w), (BODY_D + 1, w), (BODY_D + 1, Z_TOP - w), (yc, Z_TOP - w), (w, zb)]
    boolean(body, prism("cavity", inner, -(hw - w), hw - w))

    # ---- additions (unioned): speaker tubes, back bosses, Jetson tray, camera cradle, feet
    add = Multi()
    for sx in (-1, 1):
        add.cyl(SPK_D / 2 + w, SPK_DEPTH + 2, (sx * SPK_X, 1 + (SPK_DEPTH + 2) / 2, SPK_Z), rot=(90, 0, 0), seg=64)
    boss_x = hw - w - 5
    for sx in (-1, 1):
        for z in (w + 5, Z_TOP - w - 5):
            add.cyl(4.5, 14, (sx * boss_x, BODY_D - 7, z), rot=(90, 0, 0))
    jx = JET_W / 2 + JET_CLEAR
    y_front = JET_Y0 - JET_CLEAR
    y_back = JET_Y0 + JET_D + JET_CLEAR
    for sx in (-1, 1):
        for fy in (JET_Y0 + 10, JET_Y0 + JET_D - 10):
            add.cyl(4, JET_FOOT + 0.5, (sx * 38, fy, w - 0.5 + (JET_FOOT + 0.5) / 2))
        zc, zh = w - 0.5 + 6, 12.0
        add.box((24, 2, zh), (sx * (jx - 10), y_front - 1, zc))  # front corners, wall along X
        add.box((2, 24, zh), (sx * (jx + 1), y_front + 10, zc))  # front corners, wall along Y
        add.box((2, 22, zh), (sx * (jx + 1), y_back - 11, zc))  # back corners, side wall only
    # camera cradle on top, open at the front
    cw = OAK_W + 1.0
    add.box((cw + 2 * w + 4, 23, OAK_RISER + 0.5), (0, Y_B + 11.5, Z_TOP + OAK_RISER / 2 - 0.25))
    for sx in (-1, 1):
        add.box((w, 20, 16), (sx * (cw / 2 + w / 2), Y_B + 10, Z_TOP + OAK_RISER + 8))
    add.box((cw + 2 * w, w, 16), (0, Y_B + 20 + w / 2, Z_TOP + OAK_RISER + 8))
    # printed feet under the floor
    for sx in (-1, 1):
        for fy in (14, BODY_D - 14):
            add.cyl(8, FOOT_H + 0.5, (sx * (hw - 14), fy, -FOOT_H / 2 + 0.25))
    # seam bosses: the body prints as a left and a right half, joined with M3 screws + heat inserts
    seam = [Vector((0, 22, w + 4)), Vector((0, BODY_D - 12, Z_TOP - w - 4)),
            slope_pt(40, -w - 4), slope_pt(100, -w - 4)]
    for b in seam:
        add.cyl(5.0, 24, tuple(b), rot=(0, 90, 0))
    boolean(body, add.obj("additions"), "UNION")

    # ---- cuts
    cut = Multi()
    for sx in (-1, 1):
        cut.cyl(SPK_D / 2 + 0.2, SPK_DEPTH + 2, (sx * SPK_X, w + (SPK_DEPTH + 2) / 2, SPK_Z), rot=(90, 0, 0), seg=64)
        for r, n in ((0, 1), (8, 6), (16, 12)):  # speaker grille holes
            for i in range(n):
                a = 2 * math.pi * i / n
                cut.cyl(2.0, w + 2, (sx * SPK_X + r * math.cos(a), w / 2, SPK_Z + r * math.sin(a)), rot=(90, 0, 0), seg=16)
        for k in range(8):  # intake slots in both side walls, low (cool air in)
            cut.box((w + 4, 5, 35), (sx * (hw - w / 2), 55 + k * 9, 28))
    for sx in (-1, 1):
        for z in (w + 5, Z_TOP - w - 5):
            cut.cyl(1.4, 14, (sx * boss_x, BODY_D - 6, z), rot=(90, 0, 0), seg=16)
    for i in range(-4, 5):  # floor slots under the Jetson
        cut.box((4, 40, 6), (i * 9, JET_Y0 + JET_D / 2, 1.5))
    for sx in (-1, 1):  # top vents beside the camera cradle (hot air out)
        for i in range(7):
            cut.box((3, 60, 6), (sx * (60 + i * 7), 120, Z_TOP - 1.5))
    for i in range(-6, 7):  # top vents behind the cradle, above the Jetson's back half
        if i == 0:
            continue  # keep the seam boss clear
        cut.box((3, 36, 6), (i * 7, 128, Z_TOP - 1.5))
    for b in seam:  # left half: heat-insert hole (M3, about 4.2 mm); right half: M3 clearance hole
        cut.cyl(2.1, 8.5, (b.x - 3.75, b.y, b.z), rot=(0, 90, 0), seg=24)
        cut.cyl(1.7, 13.5, (b.x + 6.25, b.y, b.z), rot=(0, 90, 0), seg=24)
    cut.box((18, 10, 8), (0, Y_B + 30, Z_TOP - 1))  # camera cable slot
    cut.box((18, 6, 14), (0, Y_B + 20 + w / 2, Z_TOP + OAK_RISER + 4))  # notch in the cradle back wall
    cut.box((56, 12, 8), tuple(slope_pt(20, -1.5)), rot=(TILT, 0, 0))  # screen cables into the body
    for sx in (-1, 1):  # pilot holes for the bezel screws
        for s in (6, BEZEL_L - 6):
            cut.cyl(1.3, 8, tuple(slope_pt(s, -1.5) + Vector((sx * (BEZEL_W / 2 - 7), 0, 0))), rot=(TILT, 0, 0), seg=16)
    boolean(body, cut.obj("cuts"))

    # ---- back plate (screws to the four bosses)
    plate = Multi()
    plate.box((BODY_W, w, Z_TOP), (0, BODY_D + w / 2, Z_TOP / 2))
    plate_obj = plate.obj("back_plate")
    pc = Multi()
    for sx in (-1, 1):
        for z in (w + 5, Z_TOP - w - 5):
            pc.cyl(1.7, w + 2, (sx * boss_x, BODY_D + w / 2, z), rot=(90, 0, 0), seg=16)
    pc.box((JET_W + 6, w + 2, 34), (0, BODY_D + w / 2, w + JET_FOOT + 16))  # ports and cables
    for i in range(-10, 11):  # exhaust slots
        pc.box((3, w + 2, 70), (i * 9, BODY_D + w / 2, 100))
    boolean(plate_obj, pc.obj("plate_cuts"))

    # ---- screen bezel (frame that holds the screen on the slope)
    bz = Multi()
    bz.box((BEZEL_W, BEZEL_L, BEZEL_T), tuple(slope_pt(BEZEL_L / 2, BEZEL_T / 2)), rot=(TILT, 0, 0))
    bezel = bz.obj("screen_bezel")
    bc = Multi()
    bc.box((SCREEN_W + SCREEN_CLEAR, SCREEN_H + SCREEN_CLEAR, SCREEN_D + 0.5),
           tuple(slope_pt(BEZEL_L / 2, (SCREEN_D - 0.5) / 2)), rot=(TILT, 0, 0))
    bc.box((WINDOW_W, WINDOW_H, BEZEL_T + 4), tuple(slope_pt(BEZEL_L / 2, BEZEL_T / 2)), rot=(TILT, 0, 0))
    for sx in (-1, 1):
        for s in (6, BEZEL_L - 6):
            bc.cyl(1.7, BEZEL_T + 4, tuple(slope_pt(s, BEZEL_T / 2) + Vector((sx * (BEZEL_W / 2 - 7), 0, 0))),
                   rot=(TILT, 0, 0), seg=16)
    boolean(bezel, bc.obj("bezel_cuts"))

    # ---- reference dummies (not printed): check fit by eye and by interference test
    ref = Multi()
    ref.box((JET_W, JET_D, JET_H), (0, JET_Y0 + JET_D / 2, w + JET_FOOT + JET_H / 2))
    jet = ref.obj("ref_jetson")
    ref = Multi()
    ref.box((SCREEN_W, SCREEN_H, SCREEN_D), tuple(slope_pt(BEZEL_L / 2, SCREEN_D / 2)), rot=(TILT, 0, 0))
    scr = ref.obj("ref_screen")
    ref = Multi()
    ref.box((OAK_W, OAK_D, OAK_H), (0, Y_B + 1 + OAK_D / 2, Z_TOP + OAK_RISER + OAK_H / 2))
    oak = ref.obj("ref_oak_d_lite")
    ref = Multi()
    for sx in (-1, 1):
        ref.cyl(SPK_D / 2, SPK_DEPTH, (sx * SPK_X, w + SPK_DEPTH / 2, SPK_Z), rot=(90, 0, 0), seg=64)
    spk = ref.obj("ref_speakers")

    parts = {"base_body": body, "back_plate": plate_obj, "screen_bezel": bezel}
    refs = {"ref_jetson": jet, "ref_screen": scr, "ref_oak_d_lite": oak, "ref_speakers": spk}
    color(body, (0.78, 0.78, 0.8, 1))
    color(plate_obj, (0.55, 0.6, 0.7, 1))
    color(bezel, (0.25, 0.25, 0.28, 1))
    color(jet, (0.2, 0.7, 0.3, 1))
    color(scr, (0.05, 0.05, 0.08, 1))
    color(oak, (0.2, 0.45, 0.95, 1))
    color(spk, (0.95, 0.55, 0.1, 1))
    for ob in refs.values():
        ob.display_type = "SOLID"
    return parts, refs


# ---------------------------------------------------------------- checks, exports, previews
def split(body):
    """Cut the body at x = 0 into two printable halves."""
    halves = {}
    for name, keep, away in (("base_body_left", -1, 200), ("base_body_right", 1, -200)):
        h = body.copy()
        h.data = body.data.copy()
        h.name = name
        bpy.context.scene.collection.objects.link(h)
        c = Multi()
        c.box((400, 800, 800), (away, 100, 100))
        boolean(h, c.obj("half_cut"))
        halves[name] = h
    return halves


def check(parts, refs, halves):
    report = {}
    for name, ob in {**halves, "back_plate": parts["back_plate"], "screen_bezel": parts["screen_bezel"]}.items():
        report[name] = {"size_mm": bbox(ob), "watertight": is_watertight(ob), "volume_cm3": round(volume(ob) / 1000, 1)}
    report["assembled_body_cm3"] = round(volume(parts["base_body"]) / 1000, 1)
    clash = {}
    body = parts["base_body"]
    for name, ob in refs.items():
        tmp = body.copy()
        tmp.data = body.data.copy()
        bpy.context.scene.collection.objects.link(tmp)
        boolean(tmp, ob, "INTERSECT", keep_tool=True)
        clash[name] = round(volume(tmp), 1)  # mm3 of overlap with the body, should be ~0
        bpy.data.objects.remove(tmp, do_unlink=True)
    report["overlap_mm3"] = clash
    return report


def export_stl(parts):
    os.makedirs(os.path.join(OUT, "stl"), exist_ok=True)
    for name, ob in parts.items():
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.wm.stl_export(filepath=os.path.join(OUT, "stl", f"{name}.stl"), export_selected_objects=True)


def setup_render():
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = 1200, 800
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 85
    sh = sc.display.shading
    sh.light, sh.color_type, sh.show_cavity, sh.show_object_outline = "STUDIO", "OBJECT", True, True
    sc.world = bpy.data.worlds.new("w")
    sc.world.color = (0.93, 0.94, 0.96)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.clip_end = 10000
    bpy.context.scene.collection.objects.link(cam)
    sc.camera = cam
    return cam


def shot(cam, loc, target, path):
    cam.location = Vector(loc)
    d = Vector(target) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def previews(parts, refs):
    os.makedirs(os.path.join(OUT, "previews"), exist_ok=True)
    cam = setup_render()
    cam.data.lens = 40
    c = (0, 85, 105)
    p = lambda n: os.path.join(OUT, "previews", n)
    for r in refs.values():
        r.hide_render = False
    shot(cam, (-420, -520, 380), c, p("front.jpg"))
    shot(cam, (380, 640, 420), c, p("back.jpg"))
    # section: cut the body in half (remove x > 0) so the inside and the dummies show
    body = parts["base_body"]
    half = body.copy()
    half.data = body.data.copy()
    bpy.context.scene.collection.objects.link(half)
    cutter = Multi()
    cutter.box((400, 600, 600), (200, 85, 100))
    boolean(half, cutter.obj("half_cut"))
    for ob in list(parts.values()) + [refs["ref_screen"]]:
        ob.hide_render = True
    half.hide_render = False
    cam.data.type, cam.data.ortho_scale = "ORTHO", 300
    shot(cam, (900, 85, 100), (0, 85, 100), p("section_side.jpg"))
    cam.data.type = "PERSP"
    half.hide_render = True
    for ob in list(parts.values()) + [refs["ref_screen"]]:
        ob.hide_render = False


if __name__ == "__main__":
    parts, refs = build()
    halves = split(parts["base_body"])
    rep = check(parts, refs, halves)
    import json
    print("REPORT", json.dumps(rep))
    export_stl({**halves, "back_plate": parts["back_plate"], "screen_bezel": parts["screen_bezel"]})
    for h in halves.values():
        bpy.data.objects.remove(h, do_unlink=True)
    previews(parts, refs)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "enclosure_mvp.blend"))
    print("DONE")
