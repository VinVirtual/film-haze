"""An original harbour at dawn, built entirely in code, with no outside assets.

    blender --background --factory-startup --python scene.py -- --out DIR [--frames 1-60] [--save FILE.blend]

Things at every distance: a blurred rail a few metres away, a quay with cranes from 60 m
to 500 m, a bridge at 1.1 km and hills out to 5 km. Thin cables, a drone and lit lamps
are there on purpose, because those are what cheap haze gets wrong.
"""
import argparse
import math
import os
import random
import sys

import bpy
from mathutils import Vector, noise

FRAMES = 60
SUN_AZIMUTH, SUN_ELEVATION = math.radians(-17), math.radians(8)   # left of the view, low
rng = random.Random(7)


# ---------------------------------------------------------------- materials
def material(name, colour, rough=0.6, metal=0.0, emit=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*colour, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit:
        b.inputs["Emission Color"].default_value = (*colour, 1)
        b.inputs["Emission Strength"].default_value = emit
    return mat, mat.node_tree, b


def painted(name, colours, rough=0.55, ribs=False):
    """Paint that differs from object to object, with weathering and optional container ribs."""
    mat, tree, b = material(name, colours[0], rough)
    n, l = tree.nodes, tree.links
    info, ramp = n.new("ShaderNodeObjectInfo"), n.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    while len(ramp.color_ramp.elements) < len(colours):
        ramp.color_ramp.elements.new(0.5)
    for i, c in enumerate(colours):
        ramp.color_ramp.elements[i].position = i / len(colours)
        ramp.color_ramp.elements[i].color = (*c, 1)
    l.new(info.outputs["Random"], ramp.inputs["Fac"])
    coord, dirt, dark = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeTexNoise"), n.new("ShaderNodeMapRange")
    dirt.inputs["Scale"].default_value = 0.6
    dirt.inputs["Detail"].default_value = 6
    dark.inputs["From Min"].default_value, dark.inputs["From Max"].default_value = 0.35, 0.7
    dark.inputs["To Min"].default_value, dark.inputs["To Max"].default_value = 0.6, 1.05
    mul = n.new("ShaderNodeVectorMath")
    mul.operation = "SCALE"
    l.new(coord.outputs["Object"], dirt.inputs["Vector"])
    l.new(dirt.outputs[0], dark.inputs["Value"])
    l.new(ramp.outputs["Color"], mul.inputs[0])
    l.new(dark.outputs[0], mul.inputs["Scale"])
    l.new(mul.outputs[0], b.inputs["Base Color"])
    if ribs:
        wave, bump = n.new("ShaderNodeTexWave"), n.new("ShaderNodeBump")
        wave.bands_direction = "Y"
        wave.inputs["Scale"].default_value = 1.1
        bump.inputs["Strength"].default_value = 0.6
        bump.inputs["Distance"].default_value = 0.06
        l.new(coord.outputs["Object"], wave.inputs["Vector"])
        l.new(wave.outputs[1], bump.inputs["Height"])
        l.new(bump.outputs[0], b.inputs["Normal"])
    return mat


def water():
    mat, tree, b = material("water", (0.012, 0.028, 0.036), 0.12)
    n, l = tree.nodes, tree.links
    coord, bump = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeBump")
    total = None
    for scale, amount in ((0.05, 1.0), (0.22, 0.5), (0.8, 0.16)):
        tex = n.new("ShaderNodeTexNoise")
        tex.noise_dimensions = "4D"
        tex.inputs["Scale"].default_value = scale
        tex.inputs["Detail"].default_value = 3
        w = tex.inputs["W"]
        w.default_value = 0
        w.keyframe_insert("default_value", frame=1)
        w.default_value = 0.5
        w.keyframe_insert("default_value", frame=FRAMES)
        gain = n.new("ShaderNodeMath")
        gain.operation = "MULTIPLY_ADD"
        gain.inputs[1].default_value = amount
        gain.inputs[2].default_value = 0
        l.new(coord.outputs["Object"], tex.inputs["Vector"])
        l.new(tex.outputs[0], gain.inputs[0])
        if total:
            l.new(total, gain.inputs[2])
        total = gain.outputs[0]
    bump.inputs["Strength"].default_value = 0.55
    bump.inputs["Distance"].default_value = 1.0
    l.new(total, bump.inputs["Height"])
    l.new(bump.outputs[0], b.inputs["Normal"])
    return mat


# ---------------------------------------------------------------- shapes
class Shape:
    """Collects boxes and beams into one mesh."""

    def __init__(self):
        self.verts, self.faces = [], []

    def box(self, centre, size):
        cx, cy, cz = centre
        x, y, z = (s / 2 for s in size)
        at = len(self.verts)
        self.verts += [(cx + a * x, cy + b * y, cz + c * z) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]
        self.faces += [tuple(at + i for i in f) for f in
                       ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))]
        return self

    def beam(self, a, b, width, sides=4):
        a, b = Vector(a), Vector(b)
        axis = (b - a).normalized()
        side = axis.cross(Vector((0, 0, 1)) if abs(axis.z) < 0.9 else Vector((0, 1, 0))).normalized()
        up = side.cross(axis)
        at = len(self.verts)
        for end in (a, b):
            for i in range(sides):
                t = 2 * math.pi * (i + 0.5) / sides
                self.verts.append(tuple(end + (side * math.cos(t) + up * math.sin(t)) * width * 0.6))
        for i in range(sides):
            j = (i + 1) % sides
            self.faces.append((at + i, at + j, at + sides + j, at + sides + i))
        self.faces += [tuple(at + i for i in reversed(range(sides))), tuple(at + sides + i for i in range(sides))]
        return self

    def mesh(self, name, mat):
        me = bpy.data.meshes.new(name)
        me.from_pydata(self.verts, [], self.faces)
        me.materials.append(mat)
        return me


def put(name, mesh, at=(0, 0, 0), turn=0.0, scale=(1, 1, 1), parent=None):
    ob = bpy.data.objects.new(name, mesh)
    ob.location, ob.rotation_euler, ob.scale = at, (0, 0, turn), scale
    ob.parent = parent
    bpy.context.scene.collection.objects.link(ob)
    return ob


def crane_meshes(paint, dark, lamp):
    s, d, w = Shape(), Shape(), Shape()
    for x in (0, 26):
        for y in (-9, 9):
            s.beam((x, y, 0), (x, y * 0.86, 44), 1.7)
            d.box((x, y, 1.1), (3.4, 5.4, 2.2))
        s.beam((x, -9, 13), (x, 9, 13), 1.6)
        s.beam((x, -8, 43), (x, 8, 43), 1.6)
        s.beam((x, -9, 14), (x, 8, 42), 0.7)
    for y in (-7.7, 7.7):
        s.beam((0, y, 13), (26, y, 13), 1.4)
        s.beam((0, y, 14), (26, y, 42), 0.8)
    for y in (-3.4, 3.4):                                 # the boom, with its lattice
        s.beam((-52, y, 45), (44, y, 45), 1.3)
        s.beam((-52, y, 48.4), (44, y, 48.4), 0.6)
        for k in range(24):
            x = -52 + k * 4
            s.beam((x, y, 45.4 if k % 2 else 48.4), (x + 4, y, 48.4 if k % 2 else 45.4), 0.32)
    for k in range(13):
        s.beam((-52 + k * 8, -3.4, 45), (-52 + k * 8, 3.4, 45), 0.6)
    for y in (-3.4, 3.4):                                 # the mast and its stays
        s.beam((0, y * 2, 44), (4, y * 0.5, 74), 1.1)
        s.beam((26, y * 2, 44), (4, y * 0.5, 74), 0.7)
        for x in (-48, -27, 42):
            d.beam((4, y * 0.5, 74), (x, y, 48.5), 0.24)
    s.beam((4, -1.7, 74), (4, 1.7, 74), 1.0)
    s.box((33, 0, 49.5), (13, 8, 6))
    d.box((-15, 0, 42.4), (4, 3.4, 3.2))
    for y in (-1.6, 1.6):
        for x in (-22, -18):
            d.beam((x, y, 44), (x, y, 24), 0.12)
    d.box((-20, 0, 23.6), (2.6, 12.4, 0.8))
    for x in (-46, -30, -8, 14, 36):
        w.box((x, 0, 43.9), (1.3, 2.2, 0.35))
    w.box((4, 0, 75), (0.8, 0.8, 0.8))
    return s.mesh("crane frame", paint), d.mesh("crane dark", dark), w.mesh("crane lamps", lamp)


def hills(name, distance, height, seed, mat, width=9000):
    """A long ridge with real slopes, so that the light has something to model."""
    nx, ny, verts, faces = 260, 26, [], []
    for j in range(ny):
        for i in range(nx):
            x = (i / (nx - 1) - 0.5) * width
            v = j / (ny - 1)
            p = Vector((x * 0.0011, v * 1.3, seed * 7.3))
            ridge = 0.45 + 0.75 * noise.fractal(p, 0.9, 2.1, 7) + 0.35 * noise.noise(Vector((x * 0.0004, 0, seed)))
            z = max(0.0, ridge) * height * math.sin(math.pi * min(1, v * 1.02)) ** 0.8
            verts.append((x, distance + v * height * 3.2, z - 3))
    for j in range(ny - 1):
        for i in range(nx - 1):
            a = j * nx + i
            faces.append((a, a + 1, a + nx + 1, a + nx))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.materials.append(mat)
    me.shade_smooth()
    return put(name, me)


# ---------------------------------------------------------------- the place
def build_world(scene):
    world = bpy.data.worlds.new("dawn")
    scene.world = world
    world.use_nodes = True
    n, l = world.node_tree.nodes, world.node_tree.links
    bg = next(x for x in n if x.type == "BACKGROUND")
    coord, sep, ramp = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeSeparateXYZ"), n.new("ShaderNodeValToRGB")
    l.new(coord.outputs["Generated"], sep.inputs[0])
    l.new(sep.outputs["Z"], ramp.inputs["Fac"])
    stops = [(0.0, (0.86, 0.50, 0.30)), (0.07, (0.80, 0.54, 0.40)), (0.18, (0.47, 0.49, 0.56)),
             (0.42, (0.17, 0.27, 0.44)), (1.0, (0.06, 0.12, 0.26))]
    while len(ramp.color_ramp.elements) < len(stops):
        ramp.color_ramp.elements.new(0.5)
    for e, (pos, col) in zip(ramp.color_ramp.elements, stops):
        e.position, e.color = pos, (*col, 1)
    # thin streaks of cloud
    squash, cloud, edge, mix = (n.new("ShaderNodeMapping"), n.new("ShaderNodeTexNoise"),
                                n.new("ShaderNodeMapRange"), n.new("ShaderNodeMix"))
    squash.inputs["Scale"].default_value = (1.6, 1.6, 13)
    cloud.inputs["Scale"].default_value, cloud.inputs["Detail"].default_value = 1.7, 7
    edge.inputs["From Min"].default_value, edge.inputs["From Max"].default_value = 0.5, 0.78
    edge.inputs["To Max"].default_value = 0.6
    mix.data_type = "RGBA"
    mix.inputs[7].default_value = (0.95, 0.66, 0.52, 1)
    l.new(coord.outputs["Generated"], squash.inputs["Vector"])
    l.new(squash.outputs[0], cloud.inputs["Vector"])
    l.new(cloud.outputs[0], edge.inputs["Value"])
    l.new(edge.outputs[0], mix.inputs[0])
    l.new(ramp.outputs["Color"], mix.inputs[6])
    l.new(mix.outputs[2], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 0.75

    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy, sun.angle, sun.color = 3.6, math.radians(1.2), (1.0, 0.66, 0.40)
    ob = bpy.data.objects.new("sun", sun)
    to_sun = Vector((math.sin(SUN_AZIMUTH) * math.cos(SUN_ELEVATION),
                     math.cos(SUN_AZIMUTH) * math.cos(SUN_ELEVATION), math.sin(SUN_ELEVATION)))
    ob.rotation_euler = to_sun.to_track_quat("Z", "Y").to_euler()
    scene.collection.objects.link(ob)


def build_harbour(scene):
    concrete, _, _ = material("concrete", (0.20, 0.19, 0.18), 0.85)
    dark, _, _ = material("dark steel", (0.03, 0.033, 0.038), 0.5, 0.4)
    lamp, _, _ = material("lamp", (1.0, 0.72, 0.38), emit=45)
    red, _, _ = material("red lamp", (1.0, 0.06, 0.03), emit=30)
    window, _, _ = material("window light", (1.0, 0.66, 0.34), emit=5)
    hull, _, _ = material("hull", (0.035, 0.06, 0.11), 0.4)
    white, _, _ = material("ship white", (0.62, 0.62, 0.60), 0.5)
    rust, _, _ = material("waterline", (0.22, 0.045, 0.03), 0.7)
    land, _, _ = material("hillside", (0.035, 0.05, 0.035), 0.95)
    boxes = painted("containers", [(0.42, 0.07, 0.04), (0.05, 0.15, 0.30), (0.50, 0.22, 0.05), (0.32, 0.33, 0.32),
                                   (0.06, 0.21, 0.17), (0.16, 0.05, 0.05), (0.52, 0.42, 0.20), (0.05, 0.08, 0.14)],
                    ribs=True)
    paint = painted("crane paint", [(0.50, 0.10, 0.05), (0.10, 0.22, 0.36), (0.55, 0.53, 0.48)])

    sea = bpy.data.meshes.new("sea")
    sea.from_pydata([(-9000, -200, 0), (9000, -200, 0), (9000, 14000, 0), (-9000, 14000, 0)], [], [(0, 1, 2, 3)])
    sea.materials.append(water())
    put("sea", sea)

    quay = Shape().box((230, 360, 1.2), (400, 780, 4.6))
    put("quay", quay.mesh("quay", concrete))
    fender = Shape()
    for k in range(52):
        fender.box((29.6, -20 + k * 15, 1.3), (0.9, 2.2, 3.4))
    put("fenders", fender.mesh("fenders", dark))

    frame, darks, lamps = crane_meshes(paint, dark, lamp)
    for i, y in enumerate((96, 158, 232, 330, 450, 610)):
        for part in (frame, darks, lamps):
            put(f"crane {i}", part, (37, y, 3.5), 0, (1, 1, 1))

    box = Shape().box((0, 0, 1.3), (2.44, 12.19, 2.59)).mesh("container", boxes)
    for row in range(9):                                     # the yard
        for bay in range(26):
            tall = rng.choice((1, 2, 3, 3, 4, 5))
            for level in range(tall):
                put("container", box, (76 + row * 3.0 + (row // 3) * 9, 60 + bay * 13.4, 3.5 + level * 2.6),
                    rng.uniform(-0.006, 0.006))

    ship = Vector((3, 238, 0))                               # moored under the cranes
    outline = [(-14, -92), (14, -92), (15, -60), (15, 55), (9, 88), (0, 104), (-9, 88), (-15, 55), (-15, -60)]
    verts = [(x * (0.86 if z < 0 else 1), y, z) for z in (-1, 13.5) for x, y in outline]
    k = len(outline)
    faces = [(i, (i + 1) % k, k + (i + 1) % k, k + i) for i in range(k)] + [tuple(range(k, 2 * k))]
    me = bpy.data.meshes.new("hull")
    me.from_pydata(verts, [], faces)
    me.materials.append(hull)
    put("hull", me, ship)
    line = [(x * 1.004, y * 1.002, z) for z in (-1, 2.0) for x, y in outline]
    me = bpy.data.meshes.new("waterline")
    me.from_pydata(line, [], faces[:-1])
    me.materials.append(rust)
    put("waterline", me, ship)
    house = Shape().box((0, -76, 25), (25, 12, 24)).box((0, -75, 38.4), (31, 9, 3)).box((0, -82, 40), (6, 6, 9))
    put("bridge house", house.mesh("bridge house", white), ship)
    glass = Shape()
    for level in range(6):
        for i in range(8):
            glass.box((-10.5 + i * 3, -82.05, 17 + level * 3.3), (1.3, 0.2, 1.1))
    put("windows", glass.mesh("windows", dark), ship)
    lit = Shape()
    for i, level in ((1, 1), (4, 2), (5, 4), (2, 5), (6, 0)):
        lit.box((-10.5 + i * 3, -82.2, 17 + level * 3.3), (1.3, 0.2, 1.1))
    put("lit windows", lit.mesh("lit windows", window), ship)
    for bay in range(11):
        for row in range(9):
            for level in range(rng.choice((2, 3, 4, 4, 5)) if bay < 9 else 2):
                put("cargo", box, ship + Vector((-10.6 + row * 2.65, -58 + bay * 13, 13.6 + level * 2.6)))

    post = Shape()
    bulb = Shape()
    for i in range(16):                                      # lamps along the quay
        y = 40 + i * 34
        post.beam((33, y, 3.4), (33, y, 15), 0.22, 6)
        post.beam((33, y, 15), (30.8, y, 15.4), 0.16, 6)
        bulb.box((30.9, y, 15.2), (1.1, 0.5, 0.2))
    put("posts", post.mesh("posts", dark))
    put("bulbs", bulb.mesh("bulbs", lamp))
    return dark, lamp, red, white, land, concrete, box, frame, darks, lamps


def build_distance(dark, red, land, concrete, box, frame, darks, lamps):
    far = Shape().box((-560, 980, 1), (760, 300, 5))         # the far shore
    for i in range(46):
        x = -900 + i * 15 + rng.uniform(-4, 4)
        far.box((x, 850 + rng.uniform(0, 90), 3 + rng.uniform(4, 11)), (rng.uniform(9, 22), 24, rng.uniform(9, 24)))
    for x, h in ((-520, 72), (-486, 72), (-330, 55)):
        far.beam((x, 870, 3), (x, 870, h), 5, 10)
    put("far shore", far.mesh("far shore", concrete))
    for i, x in enumerate((-420, -345, -262, -205)):
        for part in (frame, darks, lamps):
            put(f"far crane {i}", part, (x, 838, 3.5), math.radians(82 + i * 3), (1, 1, 1))

    deck, tops = Shape(), Shape()                            # a suspension bridge
    y, xs = 1250, (-240, 260)
    deck.box((10, y, 58), (1500, 20, 4))
    for x in xs:
        for side in (-10, 10):
            deck.beam((x, y + side, 0), (x, y + side, 172), 7)
        for z in (40, 100, 140, 168):
            deck.box((x, y, z), (6, 22, 6))
        tops.box((x, y, 177), (3, 3, 3))
    for side in (-9, 9):
        def cable(x):
            if xs[0] <= x <= xs[1]:
                return 72 + 98 * ((x - 10) / 250) ** 2
            edge = xs[0] if x < xs[0] else xs[1]
            return 170 - 112 * abs(x - edge) / 420
        last = None
        for k in range(93):
            x = -660 + k * 14.565
            point = (x, y + side, max(60, cable(x)))
            if last:
                deck.beam(last, point, 1.3)
            deck.beam(point, (x, y + side, 60), 0.4)
            last = point
    put("bridge", deck.mesh("bridge", dark))
    put("bridge lamps", tops.mesh("bridge lamps", red))
    for i, (distance, height) in enumerate(((1750, 150), (2600, 300), (3700, 520), (5200, 860))):
        hills(f"hills {i}", distance, height, i + 3, land)


def animate(ob, a, b, path="location"):
    setattr(ob, path, a)
    ob.keyframe_insert(path, frame=1)
    setattr(ob, path, b)
    ob.keyframe_insert(path, frame=FRAMES)


def straight_keys():
    for action in bpy.data.actions:
        curves = getattr(action, "fcurves", None)
        if curves is None:                                   # Blender 5 keeps curves in channel bags
            curves = [c for layer in action.layers for strip in layer.strips
                      for bag in strip.channelbags for c in bag.fcurves]
        for curve in curves:
            for key in curve.keyframe_points:
                key.interpolation = "LINEAR"


def build_near(scene, dark, lamp, red, white):
    rail = Shape()                                           # the rail in front of the camera, out of focus
    for z in (5.85, 6.42):
        rail.beam((-7, 3.6, z), (7, 3.6, z), 0.05, 8)
    for k in range(8):
        rail.beam((-6.7 + k * 1.9, 3.6, 3), (-6.7 + k * 1.9, 3.6, 6.45), 0.06, 8)
    put("rail", rail.mesh("rail", dark))

    tug = bpy.data.objects.new("tug", None)
    scene.collection.objects.link(tug)
    tug.rotation_euler = (0, 0, math.radians(-68))
    red_hull, _, _ = material("tug red", (0.36, 0.05, 0.03), 0.45)
    outline = [(-3.4, -9), (3.4, -9), (3.7, 0), (3.0, 6), (0, 10.5), (-3.0, 6), (-3.7, 0)]
    k = len(outline)
    verts = [(x * s, y * s, z + (0.9 if z > 0 and y > 5 else 0)) for z, s in ((-0.5, 0.9), (2.0, 1)) for x, y in outline]
    me = bpy.data.meshes.new("tug hull")
    me.from_pydata(verts, [], [(i, (i + 1) % k, k + (i + 1) % k, k + i) for i in range(k)] + [tuple(range(k, 2 * k))])
    me.materials.append(red_hull)
    put("tug hull", me, parent=tug)
    cabin = Shape().box((0, 0.5, 3.4), (4.4, 7, 2.8)).box((0, 1.6, 5.9), (3.4, 3.4, 2.4)).box((0, 1.6, 7.2), (3.9, 4, 0.25))
    put("tug cabin", cabin.mesh("tug cabin", white), parent=tug)
    bits = Shape().box((0, 1.6, 6.2), (3.5, 3.5, 0.95)).beam((0, 0.6, 7), (0, 0.4, 12), 0.16, 6)
    bits.beam((0, 0.5, 10.6), (0, 7.8, 3.2), 0.05).beam((-1.2, -2.4, 4), (-1.2, -2.5, 7.4), 0.8, 8)
    put("tug dark", bits.mesh("tug dark", dark), parent=tug)
    lights = Shape().box((0, 0.4, 12), (0.4, 0.4, 0.4)).box((0, 3.6, 7.5), (0.9, 0.25, 0.3)).box((2.25, 0, 3.7), (0.1, 0.8, 0.6))
    put("tug lamps", lights.mesh("tug lamps", lamp), parent=tug)
    animate(tug, (-38, 86, 0), (-22, 92.5, 0))

    drone = bpy.data.objects.new("drone", None)
    scene.collection.objects.link(drone)
    body = Shape().box((0, 0, 0), (0.36, 0.5, 0.16)).box((0, 0.1, -0.16), (0.16, 0.16, 0.16))
    for a, b in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        body.beam((0, 0, 0), (a * 0.55, b * 0.55, 0.05), 0.05)
        body.beam((a * 0.55, b * 0.55, 0.05), (a * 0.55, b * 0.55, 0.16), 0.08, 6)
        body.beam((a * 0.55 - 0.3, b * 0.55, 0.17), (a * 0.55 + 0.3, b * 0.55, 0.17), 0.03)
    put("drone body", body.mesh("drone body", dark), parent=drone)
    put("drone lamp", Shape().box((0, -0.26, 0), (0.07, 0.04, 0.05)).mesh("drone lamp", red), parent=drone)
    animate(drone, (-8.4, 34, 17.6), (-3.4, 38, 18.8))


def build_camera(scene):
    cam = bpy.data.cameras.new("camera")
    cam.lens, cam.clip_end = 30, 20000
    cam.dof.use_dof, cam.dof.focus_distance, cam.dof.aperture_fstop = True, 140, 1.8
    ob = bpy.data.objects.new("camera", cam)
    scene.collection.objects.link(ob)
    scene.camera = ob
    ob.rotation_euler = (math.radians(94.5), 0, math.radians(-3))
    animate(ob, (-3.2, 0, 7.0), (0.4, 0.5, 7.4))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="scene.py")
    p.add_argument("--out", help="folder for the colour frames")
    p.add_argument("--save", help="write the scene to this .blend file")
    p.add_argument("--frames", default=f"1-{FRAMES}")
    p.add_argument("--size", default="960x540")
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--threads", type=int, default=3)
    args = p.parse_args(argv)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    build_world(scene)
    dark, lamp, red, white, land, concrete, box, frame, darks, lamps = build_harbour(scene)
    build_distance(dark, red, land, concrete, box, frame, darks, lamps)
    build_near(scene, dark, lamp, red, white)
    build_camera(scene)
    straight_keys()

    r, c = scene.render, scene.cycles
    r.engine, c.device = "CYCLES", "CPU"
    r.resolution_x, r.resolution_y = (int(v) for v in args.size.split("x"))
    r.resolution_percentage, r.fps = 100, 24
    r.threads_mode, r.threads = "FIXED", args.threads
    r.use_persistent_data = True
    c.samples, c.use_adaptive_sampling, c.use_denoising = args.samples, True, True
    c.denoiser = "OPENIMAGEDENOISE"
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces = 3, 2, 2
    c.sample_clamp_indirect = 4
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = 0.35
    scene.view_settings.look = "AgX - Medium High Contrast"
    r.image_settings.file_format = "PNG"
    first, _, last = args.frames.partition("-")
    scene.frame_start, scene.frame_end = 1, FRAMES
    if args.save:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.save))
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        for n in range(int(first), int(last or first) + 1):
            path = os.path.join(os.path.abspath(args.out), f"frame_{n:04d}.png")
            if os.path.exists(path):
                continue
            scene.frame_set(n)
            r.filepath = path
            bpy.ops.render.render(write_still=True)
            print(f"scene: frame {n} written", flush=True)


main()
