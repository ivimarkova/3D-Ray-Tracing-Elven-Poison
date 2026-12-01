"""
liquid.py - adds the poison to your HAND-MADE bottle (Blender 4.x / 5.x, Cycles)

Your bottle and background are made by you. This script only adds:
  * the neon-green liquid (a separate object, built from hexagon rings),
  * bubbles and sparkles inside it.
It does not touch your camera, lights or world.

Every ring, bubble and sparkle is placed with a 4x4 matrix:   M = T @ R @ S
(translate @ rotate @ scale) - see matrix_demo.py for the maths.

How to run: Scripting tab > Open > liquid.py > Run Script (Alt+P).
Run it again any time - it deletes the old liquid first.
The bottle object must have a name that starts with "Bottle" (e.g. Bottle_Body).
"""
import bpy
import bmesh
import math
import os
import random
from mathutils import Matrix, Vector

# ---------------------------------------------------------------- SETTINGS (mm)
WALL = 3.0            # glass wall thickness of YOUR bottle
FLOOR = 10.0          # thickness of the bottle floor (height of the cavity floor)
FILL = 26.0           # height of the liquid
BODY_RADIUS = None    # None = measured automatically (centre to hexagon corner)
NUM_BUBBLES = 8       # fewer = faster
NUM_SPARKLES = 25     # every glowing sparkle costs render time
RENDER = False        # True = render a still image after building
SAMPLES = 64          # path tracing samples per pixel (denoiser cleans the rest)
RESOLUTION_PERCENT = 50   # 50 = quick test renders, set 100 for the final image
EXPORT_STL = False    # True = export the empty bottle (no liquid) for 3D printing
SEED = 3

scene = bpy.context.scene
MM = 1.0 / (scene.unit_settings.scale_length * 1000.0)   # 1 mm in Blender units


# ---------------------------------------------------------------- MATRICES
def place(x, y, z, sx, sy, sz, twist_deg=0.0):
    """4x4 matrix  M = T @ R @ S  : scale first, then rotate, then move."""
    T = Matrix.Translation(Vector((x, y, z)))
    R = Matrix.Rotation(math.radians(twist_deg), 4, 'Z')
    S = Matrix.Diagonal(Vector((sx, sy, sz, 1.0)))
    return T @ R @ S


HEX = [Vector((math.cos(math.radians(60 * k)), math.sin(math.radians(60 * k)), 0.0))
       for k in range(6)]


# ---------------------------------------------------------------- HELPERS
def fresh_collection(name):
    old = bpy.data.collections.get(name)
    if old:
        for ob in list(old.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.collections.remove(old)
    c = bpy.data.collections.new(name)
    scene.collection.children.link(c)
    return c


def put(node, name, value):
    try:
        node.inputs[name].default_value = value
    except (KeyError, TypeError):
        print("[warning] shader input not found:", name)


def new_material(name):
    mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except Exception:
        pass
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat, bsdf, nt


def sphere_mesh(name):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=6, radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    return me


# ---------------------------------------------------------------- MEASURE THE BOTTLE
bottle = next((o for o in bpy.data.objects
               if o.type == 'MESH' and o.name.lower().startswith("bottle")), None)
if bottle is None:
    raise RuntimeError("No bottle found. Rename your bottle object to 'Bottle_Body'.")

pts = [bottle.matrix_world @ Vector(c) for c in bottle.bound_box]
xs, ys, zs = [p.x for p in pts], [p.y for p in pts], [p.z for p in pts]
cx, cy, z_bottom = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, min(zs)
R = BODY_RADIUS * MM if BODY_RADIUS else (max(xs) - min(xs)) / 2
r_in = R - (WALL * MM) / math.cos(math.radians(30)) - 0.3 * MM   # just inside the glass
z0 = z_bottom + (FLOOR + 0.3) * MM                                # liquid bottom
print("Bottle: radius %.1f mm, height %.1f mm" % (R / MM, (max(zs) - min(zs)) / MM))

COLL = fresh_collection("Poison")


# ---------------------------------------------------------------- THE LIQUID
def build_liquid():
    bm = bmesh.new()
    loops, n = [], 8
    for i in range(n):
        t = i / (n - 1)
        z = z0 + t * FILL * MM
        r = r_in * (1.0 - 0.02 * t)                     # tiny taper towards the top
        M = place(cx, cy, z, r, r, 1.0)                  # one matrix per ring
        loops.append([bm.verts.new(M @ v) for v in HEX])
    for lo, up in zip(loops, loops[1:]):
        for k in range(6):
            k2 = (k + 1) % 6
            bm.faces.new((lo[k], lo[k2], up[k2], up[k]))
    bm.faces.new(loops[0][::-1])      # bottom
    bm.faces.new(loops[-1])           # surface
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("Poison_Liquid")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Poison_Liquid", me)
    COLL.objects.link(ob)

    mat, b, _ = new_material("Poison Neon Green")
    put(b, "Base Color", (0.15, 0.95, 0.10, 1.0))
    put(b, "Roughness", 0.05)
    put(b, "IOR", 1.33)
    put(b, "Transmission Weight", 1.0)
    put(b, "Emission Color", (0.10, 1.0, 0.15, 1.0))   # neon glow
    put(b, "Emission Strength", 2.0)
    me.materials.append(mat)
    return ob


# ---------------------------------------------------------------- BUBBLES + SPARKLES
def build_bubbles_and_sparkles():
    rnd = random.Random(SEED)
    inner = r_in * math.cos(math.radians(30))            # distance centre -> flat wall

    bub = sphere_mesh("Poison_bubble_mesh")
    mat, b, _ = new_material("Bubble")
    put(b, "Roughness", 0.0)
    put(b, "IOR", 1.05)
    put(b, "Transmission Weight", 1.0)
    bub.materials.append(mat)

    spark = sphere_mesh("Poison_sparkle_mesh")
    sm = bpy.data.materials.new("Sparkle")
    try:
        sm.use_nodes = True
    except Exception:
        pass
    nt = sm.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (0.7, 1.0, 0.6, 1.0)
    em.inputs['Strength'].default_value = 40.0
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])
    spark.materials.append(sm)

    golden = math.radians(137.5)
    for i in range(NUM_BUBBLES):
        t = i / max(NUM_BUBBLES - 1, 1)
        z = z0 + (0.1 + 0.8 * t) * FILL * MM              # bubbles grow as they rise
        rho = rnd.uniform(0.1, 0.65) * inner
        s = (0.5 + 1.4 * t) * MM
        ob = bpy.data.objects.new("Poison_Bubble_%02d" % i, bub)
        COLL.objects.link(ob)
        ob.matrix_world = place(cx + rho * math.cos(i * golden),
                                cy + rho * math.sin(i * golden), z, s, s, s)

    for i in range(NUM_SPARKLES):
        z = z0 + rnd.uniform(0.05, 0.95) * FILL * MM
        rho = rnd.uniform(0.0, 0.8) * inner
        a = rnd.uniform(0, 2 * math.pi)
        s = rnd.uniform(0.12, 0.3) * MM
        ob = bpy.data.objects.new("Poison_Sparkle_%02d" % i, spark)
        COLL.objects.link(ob)
        ob.matrix_world = place(cx + rho * math.cos(a), cy + rho * math.sin(a), z, s, s, s)


# ---------------------------------------------------------------- RENDER / STL
def setup_render():
    scene.render.engine = 'CYCLES'
    cy_ = scene.cycles
    cy_.samples = SAMPLES
    cy_.use_denoising = True
    cy_.use_adaptive_sampling = True   # stops early on clean pixels
    cy_.adaptive_threshold = 0.05
    cy_.max_bounces = 14            # a double glass wall + liquid needs about 12
    cy_.transmission_bounces = 12
    cy_.glossy_bounces = 4
    cy_.diffuse_bounces = 3
    cy_.sample_clamp_indirect = 8.0  # fewer white "fireflies"
    scene.render.resolution_percentage = RESOLUTION_PERCENT


def export_stl():
    folder = os.path.dirname(bpy.data.filepath) or os.path.expanduser("~")
    for o in bpy.data.objects:
        o.select_set(False)
    bottle.select_set(True)
    bpy.context.view_layer.objects.active = bottle
    path = os.path.join(folder, "bottle_for_printing.stl")
    scale = scene.unit_settings.scale_length * 1000.0      # make the STL numbers millimetres
    try:
        bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True,
                              apply_modifiers=True, global_scale=scale)
    except Exception:
        bpy.ops.export_mesh.stl(filepath=path, use_selection=True, global_scale=scale)
    print("STL saved:", path)


# ---------------------------------------------------------------- MAIN
build_liquid()
build_bubbles_and_sparkles()
setup_render()

if EXPORT_STL:
    export_stl()
if RENDER:
    scene.render.filepath = "//renders/poison.png"
    bpy.ops.render.render(write_still=True)
print("Done: liquid, bubbles and sparkles added (collection 'Poison').")