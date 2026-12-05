"""KAIRA IGNITE base station, "desk buddy" variant (T-10, D-014). Alternative to enclosure_mvp.py.

A friendly companion shape instead of a console box: a rounded head holds the 7" screen almost upright
(the screen is the face), two round speaker "ears" sit on the sides of the head, the OAK-D Lite rests in a
small brow pod on top, a short neck carries the cables down, and a rounded body hides the Jetson.

Parametric: every size is a variable below (mm). Rebuild:

    /Applications/Blender.app/Contents/MacOS/Blender -b --python hardware/enclosure_buddy.py

Writes hardware/enclosure/buddy/: enclosure_buddy.blend, stl/*.stl, previews/*.jpg.
Axes: X = width (0 is the centre), Y = depth (-Y is the front), Z = up (0 = desk).
Sizes of the bought parts are vendor numbers, nothing is measured yet (see enclosure-dimensions.md).
"""
import json
import math
import os

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "enclosure", "buddy")
FACE_IMAGE = os.path.join(OUT, "screen_face.png")  # a screenshot of the UI, only for the renders

# ---------------------------------------------------------------- parameters (mm)
WALL = 2.4

# Waveshare 7" in its case (vendor ~191 x 115 x 17). VERIFY.
SCREEN_W, SCREEN_H, SCREEN_D = 192.0, 116.0, 17.5
WINDOW_W, WINDOW_H, WINDOW_R = 160.0, 92.0, 8.0  # opening in the face (active area ~154 x 86)

# Jetson Orin Nano dev kit (vendor 100 x 79; height with fan is a guess). VERIFY.
JET_W, JET_D, JET_H = 100.0, 79.0, 30.0
JET_POST_H = 6.0                 # posts under the board, air passes below
JET_HOLES = (86.0, 58.0)         # mounting hole spacing, VERIFY

# OAK-D Lite (vendor 91 x 28 x 17.5: width, height, depth)
OAK_W, OAK_H, OAK_D = 91.0, 28.0, 17.5

# speaker drivers in the ears
SPK_D, SPK_DEPTH = 45.0, 20.0

# head: the screen's frame
HEAD_MARGIN = 14.0               # frame around the screen case
HEAD_W = SCREEN_W + 2 * HEAD_MARGIN
HEAD_H = SCREEN_H + 2 * HEAD_MARGIN
HEAD_D = SCREEN_D + 2 * WALL + 14.0   # 14 mm behind the screen for its cables
HEAD_R = 30.0                    # corner radius seen from the front
HEAD_EDGE = 8.0                  # rounding of the front and back edges
HEAD_TILT = 12.0                 # leans back this much from vertical

EAR_D, EAR_DEPTH = 60.0, 32.0    # round speaker pods on the head's sides, front flush with the face
NECK_W, NECK_DEPTH, NECK_H = 64.0, 30.0, 28.0  # oval neck between body and head
CHANNEL_W, CHANNEL_DEPTH = 52.0, 20.0          # cable channel inside the neck (HDMI plug ~21 x 12)

# body: hides the Jetson
BODY_W, BODY_D, BODY_H = 214.0, 152.0, 72.0
BODY_R = 34.0                    # corner radius seen from above
BODY_TOP = 18.0                  # rounding of the top edge
HEAD_Y = -12.0                   # head centre in depth, relative to the body centre
BOSS_Y = 36.0                    # base plate screw bosses on the side walls, at +-BOSS_Y
FOOT_H = 4.0

# ---------------------------------------------------------------- derived
NECK_Z0 = BODY_H - WALL          # neck starts inside the body's top
HEAD_Z0 = BODY_H + NECK_H        # bottom of the head
TILT = math.radians(HEAD_TILT)


def head_matrix():
    """Local head space -> world. Local: x right, y up the face, z out of the face (front)."""
    to_world = Matrix.Rotation(math.radians(90), 4, "X")        # local y -> z (up), local z -> -y (front)
    lean = Matrix.Rotation(-TILT, 4, "X")                       # top goes back
    return Matrix.Translation((0, HEAD_Y, HEAD_Z0)) @ lean @ to_world


H = None   # set in build(): head space (depth centre at z=0)
HF = None  # head space measured from the back (z=0 at the back, z=HEAD_D at the face)


def hp(x, y, z):
    """A point in head space (y from the head's bottom edge, z from the head's back) in world space."""
    return H @ Vector((x, y, z - HEAD_D / 2))


# ---------------------------------------------------------------- geometry helpers
def rounded_slab(bm, w, d, h, r, r_top=0.0, r_bot=0.0, matrix=None, seg=12):
    """Rounded rectangle w x d (corner radius r) extruded from z=0 to z=h; top/bottom rims rounded."""
    r = min(r, w / 2 - 0.01, d / 2 - 0.01)
    pts = []
    for cx, cy, a0 in ((w / 2 - r, d / 2 - r, 0), (-w / 2 + r, d / 2 - r, 90),
                       (-w / 2 + r, -d / 2 + r, 180), (w / 2 - r, -d / 2 + r, 270)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    tmp = bmesh.new()
    bot = [tmp.verts.new((x, y, 0)) for x, y in pts]
    top = [tmp.verts.new((x, y, h)) for x, y in pts]
    tmp.faces.new(bot[::-1])
    tmp.faces.new(top)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        tmp.faces.new((bot[i], bot[j], top[j], top[i]))
    tmp.edges.ensure_lookup_table()
    for z, rr in ((h, r_top), (0.0, r_bot)):
        if rr > 0.05:
            rim = [e for e in tmp.edges if all(abs(v.co.z - z) < 1e-6 for v in e.verts)
                   and e.link_faces and any(len(f.verts) > 4 for f in e.link_faces)]
            bmesh.ops.bevel(tmp, geom=rim, offset=rr, segments=8, profile=0.5, affect="EDGES", clamp_overlap=True)
    if matrix is not None:
        bmesh.ops.transform(tmp, matrix=matrix, verts=tmp.verts)
    me = bpy.data.meshes.new("tmp")
    tmp.to_mesh(me)
    tmp.free()
    bm.from_mesh(me)
    bpy.data.meshes.remove(me)


class Multi:
    """Collects solids into one mesh, so one boolean applies many cuts or additions."""

    def __init__(self):
        self.bm = bmesh.new()

    def box(self, size, loc, rot=(0, 0, 0), matrix=None):
        m = Matrix.LocRotScale(Vector(loc), Euler([math.radians(r) for r in rot], "XYZ"), Vector(size))
        bmesh.ops.create_cube(self.bm, size=1.0, matrix=(matrix @ m) if matrix else m)

    def cyl(self, r, h, loc, rot=(0, 0, 0), seg=48, matrix=None):
        m = Matrix.Translation(Vector(loc)) @ Euler([math.radians(a) for a in rot], "XYZ").to_matrix().to_4x4()
        bmesh.ops.create_cone(self.bm, cap_ends=True, cap_tris=False, segments=seg, radius1=r, radius2=r,
                              depth=h, matrix=(matrix @ m) if matrix else m)

    def slab(self, *a, **k):
        rounded_slab(self.bm, *a, **k)

    def obj(self, name):
        me = bpy.data.meshes.new(name)
        self.bm.to_mesh(me)
        self.bm.free()
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        return ob


def boolean(target, tool, op="DIFFERENCE", keep_tool=False):
    mod = target.modifiers.new("bool", "BOOLEAN")
    mod.operation, mod.object, mod.solver, mod.use_self = op, tool, "EXACT", True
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
    v = abs(bm.calc_volume())
    bm.free()
    return v


def is_watertight(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    ok = all(e.is_manifold for e in bm.edges)
    bm.free()
    return ok


def bbox(ob):
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    return [round(max(p[i] for p in pts) - min(p[i] for p in pts), 1) for i in range(3)]


# ---------------------------------------------------------------- build
def build():
    global H, HF
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system, sc.unit_settings.scale_length, sc.unit_settings.length_unit = "METRIC", 0.001, "MILLIMETERS"
    H = head_matrix()
    HF = H @ Matrix.Translation((0, 0, -HEAD_D / 2))
    w = WALL
    ear_y = HEAD_H * 0.52     # ear height on the head
    ear_z = HEAD_D - EAR_D / 2  # ear front flush with the face, so the head prints face down
    ear_len = EAR_DEPTH - 6 - w  # speaker cavity length, outside the head's side wall

    # ======== head shell (front face + sides, open at the back)
    hm = Matrix.Translation((0, HEAD_H / 2, 0))  # local slab is centred in x/y; shift so y=0 is the bottom edge
    m = Multi()
    m.slab(HEAD_W, HEAD_H, HEAD_D, HEAD_R, r_top=HEAD_EDGE, r_bot=HEAD_EDGE * 0.6, matrix=H @ hm @ Matrix.Translation((0, 0, -HEAD_D / 2)))
    head = m.obj("head_shell")
    add = Multi()
    # ears: round pods on the sides, a little forward of the head's middle
    for sx in (-1, 1):
        add.cyl(EAR_D / 2, EAR_DEPTH, (sx * (HEAD_W / 2 + EAR_DEPTH / 2 - 6), ear_y, ear_z), rot=(0, 90, 0), seg=64, matrix=HF)
    # brow pod for the OAK-D Lite on top of the head
    pod_w, pod_d, pod_h = OAK_W + 2 * w + 1.0, OAK_D + 2 * w + 1.0, OAK_H * 0.55 + w
    add.slab(pod_w, pod_d, pod_h + 6, 9.0, r_top=4.0,
             matrix=H @ Matrix.Translation((0, HEAD_H - 6, HEAD_D * 0.62 - HEAD_D / 2)) @ Matrix.Rotation(math.radians(-90), 4, "X"))
    # neck collar under the head (the neck itself belongs to the body)
    boolean(head, add.obj("head_add"), "UNION")

    cut = Multi()
    cut.slab(HEAD_W - 2 * w, HEAD_H - 2 * w, HEAD_D, HEAD_R - w, r_top=max(1.0, HEAD_EDGE - w),
             matrix=H @ hm @ Matrix.Translation((0, 0, -HEAD_D / 2 - w)))  # cavity, open at the back
    cut.slab(WINDOW_W, WINDOW_H, 3 * w, WINDOW_R,
             matrix=H @ hm @ Matrix.Translation((0, 0, HEAD_D / 2 - 2 * w)))  # window in the face
    for sx in (-1, 1):  # ear cavities (outside the side wall) + grille holes + wire hole into the head
        cut.cyl(SPK_D / 2 + 0.4, ear_len, (sx * (HEAD_W / 2 + ear_len / 2), ear_y, ear_z), rot=(0, 90, 0), seg=64, matrix=HF)
        cut.cyl(4.0, 3 * w, (sx * (HEAD_W / 2 - w / 2), ear_y, HEAD_D / 2), rot=(0, 90, 0), seg=16, matrix=HF)
        for r, n in ((0, 1), (8, 6), (16, 12)):
            for i in range(n):
                a = 2 * math.pi * i / n
                cut.cyl(1.8, 3 * w, (sx * (HEAD_W / 2 + EAR_DEPTH - 6), ear_y + r * math.cos(a), ear_z + r * math.sin(a)),
                        rot=(0, 90, 0), seg=16, matrix=HF)
    # OAK pocket: sits on the head's top, open to the front so the lenses see out; slot into the head for the cable
    cut.box((OAK_W + 0.8, OAK_H + 0.8, OAK_D + 10.8), (0, HEAD_H + OAK_H / 2 + 0.4, HEAD_D * 0.62 + 5.4), matrix=HF)
    cut.box((22, 20, 9), (0, HEAD_H - 2, HEAD_D * 0.62 - 4), matrix=HF)
    # cable opening into the neck channel, through the head's bottom wall
    cut.slab(CHANNEL_W, CHANNEL_DEPTH, 3 * w, 9.0,
             matrix=H @ Matrix.Translation((0, -w, 0)) @ Matrix.Rotation(math.radians(-90), 4, "X"))
    boolean(head, cut.obj("head_cut"))

    # ======== head back cover (sits in the back opening, posts hold the screen against the face)
    bc = Multi()
    bc.slab(HEAD_W - 2 * w - 0.6, HEAD_H - 2 * w - 0.6, w, HEAD_R - w - 0.3,
            matrix=H @ hm @ Matrix.Translation((0, 0, -HEAD_D / 2)))
    post_len = HEAD_D - 2 * w - SCREEN_D - 0.3
    for sx in (-1, 1):
        for sy in (-1, 1):
            bc.cyl(4.0, post_len, (sx * 70, HEAD_H / 2 + sy * 40, w + post_len / 2), matrix=HF)
    back = bc.obj("head_back")
    vc = Multi()
    for i in range(-5, 6):  # a few vent slots so the screen's electronics stay cool
        vc.box((4, 50, 3 * w), (i * 12, HEAD_H * 0.62, w / 2), matrix=HF)
    boolean(back, vc.obj("back_cut"))

    # ======== body shell (open at the bottom) with the neck
    m = Multi()
    m.slab(BODY_W, BODY_D, BODY_H, BODY_R, r_top=BODY_TOP)
    body = m.obj("body_shell")
    add = Multi()
    add.slab(NECK_W, NECK_DEPTH, NECK_H + w + 12, 14.0, matrix=Matrix.Translation((0, HEAD_Y, NECK_Z0)))
    for sx in (-1, 1):  # side bosses for the base plate screws, on the straight side walls
        for sy in (-1, 1):
            add.cyl(4.5, BODY_H - 24 - w, (sx * (BODY_W / 2 - w - 3.5), sy * BOSS_Y, w + (BODY_H - 24 - w) / 2), seg=32)
    boolean(body, add.obj("body_add"), "UNION")
    cut = Multi()
    cut.slab(BODY_W - 2 * w, BODY_D - 2 * w, BODY_H - w + 1, BODY_R - w, r_top=BODY_TOP - w,
             matrix=Matrix.Translation((0, 0, -1)))
    cut.slab(CHANNEL_W, CHANNEL_DEPTH, NECK_H + 60, 9.0, matrix=Matrix.Translation((0, HEAD_Y, BODY_H - 20)))
    # the neck's top follows the head's tilted bottom, 0.3 mm below it
    cut.box((NECK_W + 20, 80, 80), (0, 40 - 0.3, 0), matrix=H)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cut.cyl(2.1, 10, (sx * (BODY_W / 2 - w - 3.5), sy * BOSS_Y, w + 4), seg=16)  # M3 heat insert holes
        for k in range(7):  # intake slots low on both sides
            cut.box((3 * w, 5, 26), (sx * (BODY_W / 2 - w / 2), -27 + k * 9, 24))
    # a smiling row of air holes on the front of the body
    for i in range(-6, 7):
        t = i / 6
        cut.cyl(2.2, 3 * w, (t * 62, -BODY_D / 2 + w / 2, 34 - 10 * (1 - t * t)), rot=(90, 0, 0), seg=16)
    # exhaust slots on the top behind the neck (the Jetson's fan blows up)
    for i in range(-5, 6):
        cut.box((4, 34, 3 * w), (i * 10, 46, BODY_H - w / 2))
    # port window at the back (Jetson ports face the back), 19 V and USB pass here
    jet_y0 = BODY_D / 2 - w - 3 - JET_D
    cut.slab(JET_W + 8, 40, 3 * w, 6.0, matrix=Matrix.Translation((0, BODY_D / 2 - w / 2, w + JET_POST_H + 20))
             @ Matrix.Rotation(math.radians(90), 4, "X") @ Matrix.Translation((0, 0, -1.5 * w)))
    boolean(body, cut.obj("body_cut"))

    # ======== base plate (closes the bottom, carries the Jetson, has the feet)
    bp = Multi()
    bp.slab(BODY_W - 2 * w - 0.6, BODY_D - 2 * w - 0.6, w, BODY_R - w - 0.3)
    jx, jy = JET_HOLES
    jc = (0, jet_y0 + JET_D / 2)
    for sx in (-1, 1):
        for sy in (-1, 1):
            bp.cyl(3.5, JET_POST_H, (sx * jx / 2, jc[1] + sy * jy / 2, w + JET_POST_H / 2), seg=24)
            bp.cyl(8.0, FOOT_H, (sx * (BODY_W / 2 - 30), sy * (BODY_D / 2 - 30), -FOOT_H / 2), seg=32)
    plate = bp.obj("base_plate")
    pc = Multi()
    for sx in (-1, 1):
        for sy in (-1, 1):
            pc.cyl(1.7, 3 * w, (sx * (BODY_W / 2 - w - 3.5), sy * BOSS_Y, w / 2), seg=16)
            pc.cyl(1.3, 3 * JET_POST_H, (sx * jx / 2, jc[1] + sy * jy / 2, w + JET_POST_H / 2), seg=16)
    for i in range(-4, 5):  # floor vents under the Jetson
        pc.box((4, 50, 3 * w), (i * 9, jc[1], w / 2))
    boolean(plate, pc.obj("plate_cut"))

    # ======== reference parts (not printed): fit check and renders
    refs = {}
    r = Multi()
    r.box((JET_W, JET_D, JET_H), (0, jc[1], w + JET_POST_H + JET_H / 2))
    refs["ref_jetson"] = r.obj("ref_jetson")
    r = Multi()
    r.box((SCREEN_W, SCREEN_H, SCREEN_D), (0, HEAD_H / 2, HEAD_D - w - SCREEN_D / 2 - 0.1), matrix=HF)
    refs["ref_screen"] = r.obj("ref_screen")
    r = Multi()
    r.box((OAK_W, OAK_H, OAK_D), (0, HEAD_H + OAK_H / 2 + 0.1, HEAD_D * 0.62 + 0.4), matrix=HF)
    refs["ref_oak_d_lite"] = r.obj("ref_oak_d_lite")
    r = Multi()
    for sx in (-1, 1):
        r.cyl(SPK_D / 2, SPK_DEPTH, (sx * (HEAD_W / 2 + 0.5 + SPK_DEPTH / 2), ear_y, ear_z), rot=(0, 90, 0), seg=48, matrix=HF)
    refs["ref_speakers"] = r.obj("ref_speakers")
    parts = {"head_shell": head, "head_back": back, "body_shell": body, "base_plate": plate}
    return parts, refs


# ---------------------------------------------------------------- checks, exports, renders
def check(parts, refs):
    rep = {n: {"size_mm": bbox(o), "watertight": is_watertight(o), "volume_cm3": round(volume(o) / 1000, 1)}
           for n, o in parts.items()}
    clash = {}
    for pn, p in parts.items():
        for rn, ref in refs.items():
            tmp = p.copy()
            tmp.data = p.data.copy()
            bpy.context.scene.collection.objects.link(tmp)
            boolean(tmp, ref, "INTERSECT", keep_tool=True)
            v = volume(tmp)
            bpy.data.objects.remove(tmp, do_unlink=True)
            if v > 1.0:
                clash[f"{pn}/{rn}"] = round(v, 1)  # mm3 of overlap; should be empty
    rep["overlap_mm3"] = clash
    # parts must not overlap each other either (the head sits on the neck, the plate in the body)
    names = list(parts)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            tmp = parts[a].copy()
            tmp.data = parts[a].data.copy()
            bpy.context.scene.collection.objects.link(tmp)
            boolean(tmp, parts[b], "INTERSECT", keep_tool=True)
            v = volume(tmp)
            bpy.data.objects.remove(tmp, do_unlink=True)
            if v > 1.0:
                clash[f"{a}/{b}"] = round(v, 1)
    allp = [o for o in parts.values()]
    zs = [(o.matrix_world @ Vector(c)).z for o in allp + list(refs.values()) for c in o.bound_box]
    rep["overall_height_mm"] = round(max(zs) + FOOT_H, 1)
    return rep


def export_stl(parts):
    os.makedirs(os.path.join(OUT, "stl"), exist_ok=True)
    for name, ob in parts.items():
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.wm.stl_export(filepath=os.path.join(OUT, "stl", f"{name}.stl"), export_selected_objects=True)


def material(name, rgb, rough=0.55, emit_image=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgb, 1)
    bsdf.inputs["Roughness"].default_value = rough
    if emit_image and os.path.exists(emit_image):
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(emit_image)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 1.0
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def face_uv(ob):
    """Planar UVs on the screen box's front face so the face screenshot maps onto it."""
    me = ob.data
    if not me.uv_layers:
        me.uv_layers.new()
    inv = HF.inverted()
    lay = me.uv_layers.active.data
    for poly in me.polygons:
        for li in poly.loop_indices:
            p = inv @ me.vertices[me.loops[li].vertex_index].co
            # the visible window shows the middle of the screen; map the window to the full image
            u = (p.x + WINDOW_W / 2) / WINDOW_W
            v = (p.y - (HEAD_H / 2 - WINDOW_H / 2)) / WINDOW_H
            lay[li].uv = (u, v)


def look(cam, loc, target):
    cam.location = Vector(loc)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()


def renders(parts, refs):
    os.makedirs(os.path.join(OUT, "previews"), exist_ok=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = 1400, 1000
    sc.render.film_transparent = False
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
    cream = material("cream", (0.93, 0.87, 0.78))
    shell = material("shell", (0.97, 0.95, 0.92), rough=0.45)
    peach = material("peach", (1.0, 0.56, 0.4))
    dark = material("dark", (0.08, 0.08, 0.1), rough=0.3)
    for name, mat in (("head_shell", shell), ("head_back", cream), ("body_shell", cream), ("base_plate", peach)):
        parts[name].data.materials.clear()  # booleans leave an empty slot behind
        parts[name].data.materials.append(mat)
        for poly in parts[name].data.polygons:
            poly.material_index = 0
    # ears in peach (print them in a second colour, or paint them): faces outside the head's side walls
    head = parts["head_shell"]
    head.data.materials.append(peach)
    for poly in head.data.polygons:
        if abs(poly.center.x) > HEAD_W / 2 + 0.5:
            poly.material_index = 1
    face_uv(refs["ref_screen"])
    refs["ref_screen"].data.materials.append(material("face", (0.1, 0.13, 0.25), rough=0.2, emit_image=FACE_IMAGE))
    refs["ref_oak_d_lite"].data.materials.append(dark)
    refs["ref_speakers"].data.materials.append(dark)
    refs["ref_jetson"].hide_render = True
    # the ears are part of the head shell; tint them by adding peach rings is skipped for printability
    floor = Multi()
    floor.box((3000, 3000, 2), (0, 0, -FOOT_H - 1))
    floor.obj("floor").data.materials.append(material("desk", (0.55, 0.42, 0.32), rough=0.7))
    for loc, energy, size in (((-600, -700, 900), 1.4e7, 900), ((700, -300, 600), 5e6, 600), ((0, 800, 900), 6e6, 800)):
        ld = bpy.data.lights.new("l", "AREA")
        ld.energy, ld.size = energy, size
        lo = bpy.data.objects.new("l", ld)
        sc.collection.objects.link(lo)
        look(lo, loc, (0, 0, 120))
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.lens, cam.data.clip_end = 50, 20000
    sc.collection.objects.link(cam)
    sc.camera = cam
    target = (0, 0, 150)
    for name, loc in (("front_3q.jpg", (-480, -820, 420)), ("front.jpg", (0, -1000, 230)),
                      ("side.jpg", (1000, -60, 240)), ("back_3q.jpg", (520, 760, 480))):
        look(cam, loc, target)
        sc.render.filepath = os.path.join(OUT, "previews", name)
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    parts, refs = build()
    rep = check(parts, refs)
    print("REPORT", json.dumps(rep))
    export_stl(parts)
    renders(parts, refs)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "enclosure_buddy.blend"))
    print("DONE")
