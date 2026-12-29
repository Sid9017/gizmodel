#!/usr/bin/env python3
"""Blender 5.1 headless 3D mesh inspector, studio PBR renderer, and retopology + bake evaluator.

Usage:
    blender -b --python experiments/blender/eval_blender.py -- \
        --glb outputs/hunyuan/01_hard_surface_chest/textured.glb \
        --out-dir outputs/hunyuan/01_hard_surface_chest/eval \
        --retopo-target 10000
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import deque
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector


def parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Blender 3D evaluation & retopology pipeline")
    parser.add_argument("--glb", required=True, type=Path, help="Input .glb file")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output directory for renders & metrics")
    parser.add_argument("--retopo-target", type=int, default=10000, help="Target triangle count for low-poly retopo")
    parser.add_argument("--bake-size", type=int, default=1024, help="Texture bake resolution for retopo low-poly")
    parser.add_argument("--render-size", type=int, default=512, help="Per-view render resolution")
    parser.add_argument("--samples", type=int, default=24, help="Cycles samples per view")
    parser.add_argument("--skip-retopo", action="store_true", help="Skip automated retopology + bake test")
    return parser.parse_args(argv)


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def configure_cycles(render_size: int, samples: int) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "METAL"
        prefs.refresh_devices()
        gpu_enabled = False
        for dev in prefs.devices:
            if dev.type == "METAL":
                dev.use = True
                gpu_enabled = True
            else:
                dev.use = False
        scene.cycles.device = "GPU" if gpu_enabled else "CPU"
    except Exception:
        scene.cycles.device = "CPU"

    scene.render.resolution_x = render_size
    scene.render.resolution_y = render_size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Base Contrast"
    except Exception:
        pass


def setup_studio_world_and_lights() -> None:
    scene = bpy.context.scene
    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.90, 0.91, 0.93, 1.0)
    bg.inputs["Strength"].default_value = 0.72
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    def add_area_light(name: str, loc: tuple[float, float, float], target: tuple[float, float, float], energy: float, size: float, color=(1.0, 1.0, 1.0)):
        data = bpy.data.lights.new(name=name, type="AREA")
        data.energy = energy
        data.size = size
        data.color = color
        obj = bpy.data.objects.new(name=name, object_data=data)
        scene.collection.objects.link(obj)
        obj.location = Vector(loc)
        direction = Vector(target) - obj.location
        obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        return obj

    center = (0.0, 0.0, 0.8)
    add_area_light("KeyLight", (3.5, -3.2, 3.8), center, energy=260.0, size=2.6, color=(1.0, 0.98, 0.95))
    add_area_light("FillLight", (-3.8, -2.2, 2.4), center, energy=120.0, size=3.4, color=(0.93, 0.96, 1.0))
    add_area_light("RimLight", (0.2, 3.8, 3.2), center, energy=160.0, size=2.4, color=(1.0, 1.0, 1.0))

    # Subtle studio shadow-catcher floor (never included in imported model meshes)
    bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0.0, 0.0, -0.002))
    floor = bpy.context.active_object
    floor.name = "StudioFloor"
    floor.is_shadow_catcher = True


def import_and_normalize(glb_path: Path) -> tuple[list[bpy.types.Object], dict]:
    before = {o.name for o in bpy.context.scene.objects}
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name not in before]
    if not meshes:
        raise RuntimeError(f"No mesh objects found in {glb_path}")

    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    for obj in meshes:
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            min_v.x = min(min_v.x, wc.x)
            min_v.y = min(min_v.y, wc.y)
            min_v.z = min(min_v.z, wc.z)
            max_v.x = max(max_v.x, wc.x)
            max_v.y = max(max_v.y, wc.y)
            max_v.z = max(max_v.z, wc.z)

    raw_size = max_v - min_v
    max_extent = max(raw_size.x, raw_size.y, raw_size.z, 1e-6)
    scale = 2.0 / max_extent
    center_xy = Vector(((min_v.x + max_v.x) * 0.5, (min_v.y + max_v.y) * 0.5, min_v.z))

    for obj in meshes:
        for v in obj.data.vertices:
            v.co = (v.co - center_xy) * scale
        obj.data.update()
    bpy.context.view_layer.update()

    bbox_info = {
        "raw_extent": [round(raw_size.x, 4), round(raw_size.y, 4), round(raw_size.z, 4)],
        "normalized_extent": [round(raw_size.x * scale, 4), round(raw_size.y * scale, 4), round(raw_size.z * scale, 4)],
        "normalized_scale_factor": round(scale, 4),
    }
    return meshes, bbox_info


def _bmesh_topology_stats(bm: bmesh.types.BMesh) -> dict:
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    boundary_edges = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    non_manifold_edges = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    loose_verts = sum(1 for v in bm.verts if len(v.link_edges) == 0)
    visited = set()
    components = 0
    for v in bm.verts:
        if v.index in visited:
            continue
        components += 1
        q = deque([v])
        visited.add(v.index)
        while q:
            cur = q.popleft()
            for e in cur.link_edges:
                nxt = e.other_vert(cur)
                if nxt.index not in visited:
                    visited.add(nxt.index)
                    q.append(nxt)
    return {
        "verts": len(bm.verts),
        "edges": len(bm.edges),
        "faces": len(bm.faces),
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold_edges,
        "loose_verts": loose_verts,
        "connected_components": components,
        "is_watertight": (boundary_edges == 0 and non_manifold_edges == 0 and len(bm.faces) > 0),
    }


def inspect_meshes(meshes: list[bpy.types.Object], glb_path: Path | None = None) -> dict:
    total_tris = 0
    total_quads = 0
    total_ngons = 0
    raw_agg = {
        "verts": 0, "edges": 0, "faces": 0,
        "boundary_edges": 0, "non_manifold_edges": 0, "loose_verts": 0, "connected_components": 0,
    }
    welded_agg = {
        "verts": 0, "edges": 0, "faces": 0,
        "boundary_edges": 0, "non_manifold_edges": 0, "loose_verts": 0, "connected_components": 0,
    }
    uv_layers = set()
    mat_names = set()
    textures = []
    seen_imgs = set()

    for obj in meshes:
        me = obj.data
        for uv in me.uv_layers:
            uv_layers.add(uv.name)
        for mat in me.materials:
            if mat is None:
                continue
            mat_names.add(mat.name)
            if mat.node_tree:
                for node in mat.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image and node.image.name not in seen_imgs:
                        seen_imgs.add(node.image.name)
                        img = node.image
                        textures.append({
                            "name": img.name,
                            "width": int(img.size[0]),
                            "height": int(img.size[1]),
                            "channels": int(img.channels),
                        })

        bm = bmesh.new()
        bm.from_mesh(me)
        for f in bm.faces:
            n = len(f.verts)
            if n == 3:
                total_tris += 1
            elif n == 4:
                total_quads += 1
            else:
                total_ngons += 1

        st_raw = _bmesh_topology_stats(bm)
        for k in raw_agg:
            raw_agg[k] += st_raw[k]

        # Weld coincident vertices split by glTF UV seams to inspect true geometric watertightness
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
        st_w = _bmesh_topology_stats(bm)
        for k in welded_agg:
            welded_agg[k] += st_w[k]
        bm.free()

    total_faces = raw_agg["faces"]
    triangulated_count = total_tris + total_quads * 2 + total_ngons * 3
    info = {
        "mesh_objects": len(meshes),
        "vertices": raw_agg["verts"],
        "edges": raw_agg["edges"],
        "faces": total_faces,
        "triangles_raw": total_tris,
        "quads_raw": total_quads,
        "ngons_raw": total_ngons,
        "triangulated_faces": triangulated_count,
        "quad_ratio": round(total_quads / max(total_faces, 1), 4),
        # Raw glTF seam-split stats
        "gltf_boundary_edges": raw_agg["boundary_edges"],
        "gltf_connected_components": raw_agg["connected_components"],
        # True geometric topology stats (after welding UV-split duplicate vertices)
        "welded_vertices": welded_agg["verts"],
        "boundary_edges": welded_agg["boundary_edges"],
        "non_manifold_edges": welded_agg["non_manifold_edges"],
        "loose_verts": welded_agg["loose_verts"],
        "connected_components": welded_agg["connected_components"],
        "is_watertight": (welded_agg["boundary_edges"] == 0 and welded_agg["non_manifold_edges"] == 0 and total_faces > 0),
        "has_uv": len(uv_layers) > 0,
        "uv_layers": sorted(uv_layers),
        "materials": sorted(mat_names),
        "textures": textures,
    }
    if glb_path and glb_path.exists():
        info["glb_size_mb"] = round(glb_path.stat().st_size / (1024 * 1024), 2)
    return info


def get_bounding_sphere(meshes: list[bpy.types.Object]) -> tuple[Vector, float]:
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    for obj in meshes:
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            min_v.x = min(min_v.x, wc.x)
            min_v.y = min(min_v.y, wc.y)
            min_v.z = min(min_v.z, wc.z)
            max_v.x = max(max_v.x, wc.x)
            max_v.y = max(max_v.y, wc.y)
            max_v.z = max(max_v.z, wc.z)
    center = (min_v + max_v) * 0.5
    radius = (max_v - min_v).length * 0.5
    return center, max(radius, 0.5)


def render_views(meshes: list[bpy.types.Object], out_dir: Path, prefix: str, angles: list[tuple[str, float, float]]) -> dict[str, str]:
    scene = bpy.context.scene
    cam_data = bpy.data.cameras.new(f"Cam_{prefix}")
    cam_data.lens = 50.0
    cam_obj = bpy.data.objects.new(f"Cam_{prefix}", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    target, radius = get_bounding_sphere(meshes)
    fov = cam_data.angle  # square frame: horizontal == vertical FOV
    dist = (radius / math.sin(fov * 0.5)) * 1.08

    outputs: dict[str, str] = {}
    for label, azim_deg, elev_deg in angles:
        az = math.radians(azim_deg)
        el = math.radians(elev_deg)
        x = target.x + dist * math.cos(el) * math.sin(az)
        y = target.y - dist * math.cos(el) * math.cos(az)
        z = target.z + dist * math.sin(el)
        cam_obj.location = Vector((x, y, z))
        cam_obj.rotation_euler = (target - cam_obj.location).to_track_quat("-Z", "Y").to_euler()

        out_path = out_dir / f"{prefix}_{label}.png"
        scene.render.filepath = str(out_path)
        bpy.ops.render.render(write_still=True)
        outputs[label] = str(out_path)

    bpy.data.objects.remove(cam_obj, do_unlink=True)
    bpy.data.cameras.remove(cam_data)
    return outputs


def render_wireframe_view(meshes: list[bpy.types.Object], out_dir: Path, prefix: str, azim_deg: float = 28.0, elev_deg: float = 16.0) -> str:
    """Render a clay + wireframe view to inspect actual mesh topology density & flow."""
    wire_mat = bpy.data.materials.new(f"WireClay_{prefix}")
    nt = wire_mat.node_tree
    nt.nodes.clear()
    wf = nt.nodes.new("ShaderNodeWireframe")
    wf.use_pixel_size = True
    wf.inputs["Size"].default_value = 0.55
    mix = nt.nodes.new("ShaderNodeMixShader")
    clay = nt.nodes.new("ShaderNodeBsdfPrincipled")
    clay.inputs["Base Color"].default_value = (0.86, 0.87, 0.89, 1.0)
    clay.inputs["Roughness"].default_value = 0.65
    edge = nt.nodes.new("ShaderNodeBsdfDiffuse")
    edge.inputs["Color"].default_value = (0.12, 0.16, 0.25, 1.0)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(wf.outputs["Fac"], mix.inputs["Fac"])
    nt.links.new(clay.outputs["BSDF"], mix.inputs[1])
    nt.links.new(edge.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    saved_mats = []
    for obj in meshes:
        saved_mats.append((obj, list(obj.data.materials)))
        obj.data.materials.clear()
        obj.data.materials.append(wire_mat)

    out_map = render_views(meshes, out_dir, prefix, [("wireframe", azim_deg, elev_deg)])

    for obj, orig_mats in saved_mats:
        obj.data.materials.clear()
        for m in orig_mats:
            obj.data.materials.append(m)
    bpy.data.materials.remove(wire_mat)
    return out_map["wireframe"]


def weld_and_fix_normals(obj: bpy.types.Object, merge_dist: float = 1e-4) -> None:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=merge_dist)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def _bake_socket_via_emit(
    hp_source: bpy.types.Object,
    lp_obj: bpy.types.Object,
    socket_name: str,
    target_tex_node: bpy.types.Node,
    lp_nt: bpy.types.NodeTree,
    default_rgba: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
) -> None:
    """Bake any Principled BSDF input socket (e.g. Base Color, Metallic, Roughness) 1:1 via EMIT.

    Crucial for PBR: Cycles DIFFUSE bake returns black wherever Metallic=1.0,
    whereas routing the socket into Emission transfers exact albedo/metallic/roughness.
    """
    scene = bpy.context.scene
    hp_tmp = hp_source.copy()
    hp_tmp.data = hp_source.data.copy()
    hp_tmp.hide_viewport = False
    hp_tmp.hide_render = False
    scene.collection.objects.link(hp_tmp)

    for slot_idx, mat in enumerate(hp_tmp.data.materials):
        if mat is None or not mat.node_tree:
            continue
        m_copy = mat.copy()
        hp_tmp.data.materials[slot_idx] = m_copy
        mnt = m_copy.node_tree
        m_bsdf = next((n for n in mnt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        m_out = next((n for n in mnt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if m_bsdf and m_out:
            emit = mnt.nodes.new("ShaderNodeEmission")
            sock = m_bsdf.inputs.get(socket_name)
            if sock and sock.is_linked:
                mnt.links.new(sock.links[0].from_socket, emit.inputs["Color"])
            elif sock:
                val = sock.default_value
                if hasattr(val, "__len__"):
                    emit.inputs["Color"].default_value = tuple(val)
                else:
                    v = float(val)
                    emit.inputs["Color"].default_value = (v, v, v, 1.0)
            else:
                emit.inputs["Color"].default_value = default_rgba
            mnt.links.new(emit.outputs["Emission"], m_out.inputs["Surface"])

    bpy.ops.object.select_all(action="DESELECT")
    hp_tmp.select_set(True)
    lp_obj.select_set(True)
    bpy.context.view_layer.objects.active = lp_obj
    lp_nt.nodes.active = target_tex_node
    scene.cycles.samples = 4
    bpy.ops.object.bake(type="EMIT")

    bpy.data.objects.remove(hp_tmp, do_unlink=True)


def bake_pbr_from_high_to_low(
    hp_source: bpy.types.Object,
    lp_obj: bpy.types.Object,
    bake_size: int,
    label: str,
) -> None:
    """Unwrap lp_obj and Cycles-bake BaseColor, Normal, Roughness, and Metallic from hp_source."""
    scene = bpy.context.scene
    lp_obj.hide_viewport = False
    lp_obj.hide_render = False

    bpy.ops.object.select_all(action="DESELECT")
    lp_obj.select_set(True)
    bpy.context.view_layer.objects.active = lp_obj
    bpy.ops.object.shade_smooth()
    lp_obj.data.materials.clear()
    while lp_obj.data.uv_layers:
        lp_obj.data.uv_layers.remove(lp_obj.data.uv_layers[0])
    lp_obj.data.uv_layers.new(name="UVMap")

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.015)
    bpy.ops.object.mode_set(mode="OBJECT")

    lp_mat = bpy.data.materials.new(f"BakedMat_{label}")
    nt = lp_mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    lp_obj.data.materials.append(lp_mat)

    img_color = bpy.data.images.new(f"{label}_BaseColor", width=bake_size, height=bake_size, alpha=False)
    img_normal = bpy.data.images.new(f"{label}_Normal", width=bake_size, height=bake_size, alpha=False)
    img_normal.colorspace_settings.name = "Non-Color"
    img_rough = bpy.data.images.new(f"{label}_Roughness", width=bake_size, height=bake_size, alpha=False)
    img_rough.colorspace_settings.name = "Non-Color"
    img_metal = bpy.data.images.new(f"{label}_Metallic", width=bake_size, height=bake_size, alpha=False)
    img_metal.colorspace_settings.name = "Non-Color"

    tex_color = nt.nodes.new("ShaderNodeTexImage")
    tex_color.image = img_color
    tex_normal = nt.nodes.new("ShaderNodeTexImage")
    tex_normal.image = img_normal
    tex_rough = nt.nodes.new("ShaderNodeTexImage")
    tex_rough.image = img_rough
    tex_metal = nt.nodes.new("ShaderNodeTexImage")
    tex_metal.image = img_metal

    scene.render.bake.use_selected_to_active = True
    scene.render.bake.cage_extrusion = 0.04
    scene.render.bake.max_ray_distance = 0.08
    scene.render.bake.margin = 8

    # 1) Base Color (via EMIT so Metallic=1 surfaces never bake black)
    _bake_socket_via_emit(hp_source, lp_obj, "Base Color", tex_color, nt, (0.8, 0.8, 0.8, 1.0))

    # 2) Roughness (via EMIT)
    _bake_socket_via_emit(hp_source, lp_obj, "Roughness", tex_rough, nt, (0.5, 0.5, 0.5, 1.0))

    # 3) Metallic (via EMIT)
    _bake_socket_via_emit(hp_source, lp_obj, "Metallic", tex_metal, nt, (0.0, 0.0, 0.0, 1.0))

    # 4) Tangent-Space Normal
    hp_norm = hp_source.copy()
    hp_norm.data = hp_source.data.copy()
    hp_norm.hide_viewport = False
    hp_norm.hide_render = False
    scene.collection.objects.link(hp_norm)
    bpy.ops.object.select_all(action="DESELECT")
    hp_norm.select_set(True)
    lp_obj.select_set(True)
    bpy.context.view_layer.objects.active = lp_obj
    nt.nodes.active = tex_normal
    scene.cycles.samples = 8
    bpy.ops.object.bake(type="NORMAL")
    bpy.data.objects.remove(hp_norm, do_unlink=True)

    nt.links.new(tex_color.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex_rough.outputs["Color"], bsdf.inputs["Roughness"])
    nt.links.new(tex_metal.outputs["Color"], bsdf.inputs["Metallic"])
    nrm_node = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(tex_normal.outputs["Color"], nrm_node.inputs["Color"])
    nt.links.new(nrm_node.outputs["Normal"], bsdf.inputs["Normal"])

    img_color.pack()
    img_normal.pack()
    img_rough.pack()
    img_metal.pack()


def make_joined_copy(high_meshes: list[bpy.types.Object], name: str) -> bpy.types.Object:
    scene = bpy.context.scene
    bpy.ops.object.select_all(action="DESELECT")
    copies = []
    for obj in high_meshes:
        dup = obj.copy()
        dup.data = obj.data.copy()
        dup.hide_viewport = False
        dup.hide_render = False
        scene.collection.objects.link(dup)
        copies.append(dup)
    for o in copies:
        o.select_set(True)
    bpy.context.view_layer.objects.active = copies[0]
    if len(copies) > 1:
        bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = name
    return joined


def run_decimate_and_bake(
    hp_obj: bpy.types.Object,
    out_dir: Path,
    target_tris: int,
    bake_size: int,
    samples: int,
) -> dict:
    t0 = time.perf_counter()
    scene = bpy.context.scene

    lp_obj = hp_obj.copy()
    lp_obj.data = hp_obj.data.copy()
    lp_obj.name = "LowPolyDecimated"
    lp_obj.hide_viewport = False
    lp_obj.hide_render = False
    scene.collection.objects.link(lp_obj)

    # Weld UV-split vertices so Decimate collapses smoothly across UV seams
    weld_and_fix_normals(lp_obj, merge_dist=1e-4)

    bm = bmesh.new()
    bm.from_mesh(lp_obj.data)
    cur_tris = sum(max(1, len(f.verts) - 2) for f in bm.faces)
    bm.free()

    ratio = min(1.0, target_tris / max(cur_tris, 1))
    bpy.ops.object.select_all(action="DESELECT")
    lp_obj.select_set(True)
    bpy.context.view_layer.objects.active = lp_obj
    if ratio < 0.99:
        mod = lp_obj.modifiers.new("Decimate", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = ratio
        bpy.ops.object.modifier_apply(modifier=mod.name)

    bake_pbr_from_high_to_low(hp_obj, lp_obj, bake_size, "Decimate")

    lp_glb = out_dir / f"retopo_decimate_{target_tris}.glb"
    bpy.ops.object.select_all(action="DESELECT")
    lp_obj.select_set(True)
    bpy.context.view_layer.objects.active = lp_obj
    bpy.ops.export_scene.gltf(filepath=str(lp_glb), use_selection=True, export_format="GLB")

    metrics = inspect_meshes([lp_obj], lp_glb)
    metrics["retopo_bake_s"] = round(time.perf_counter() - t0, 2)
    metrics["target_tris"] = target_tris
    metrics["bake_size"] = bake_size
    metrics["glb"] = str(lp_glb)

    scene.cycles.samples = samples
    renders = render_views([lp_obj], out_dir, "retopo", [("front_3q", 28.0, 16.0), ("back_3q", 208.0, 16.0)])
    renders["wireframe"] = render_wireframe_view([lp_obj], out_dir, "retopo", azim_deg=28.0, elev_deg=16.0)
    metrics["renders"] = renders

    bpy.data.objects.remove(lp_obj, do_unlink=True)
    return metrics


def run_quadriflow_and_bake(
    hp_obj: bpy.types.Object,
    out_dir: Path,
    target_quads: int,
    bake_size: int,
    samples: int,
) -> dict:
    """Test Blender Voxel Remesh + QuadriFlow pure-quad retopology + PBR bake (closest local analog to Tripo P2.0)."""
    t0 = time.perf_counter()
    scene = bpy.context.scene
    qobj = hp_obj.copy()
    qobj.data = hp_obj.data.copy()
    qobj.name = "LowPolyQuadriFlow"
    qobj.hide_viewport = False
    qobj.hide_render = False
    scene.collection.objects.link(qobj)

    try:
        weld_and_fix_normals(qobj, merge_dist=1e-4)
        bpy.ops.object.select_all(action="DESELECT")
        qobj.select_set(True)
        bpy.context.view_layer.objects.active = qobj

        # Try Voxel Remesh + QuadriFlow (start fine, relax voxel size if non-manifold pinch occurs)
        qf_ok = False
        pre_faces = 0
        post_faces = 0
        for vs in (0.018, 0.024, 0.032):
            # Reset qobj mesh from hp_obj for each attempt
            qobj.data = hp_obj.data.copy()
            weld_and_fix_normals(qobj, merge_dist=1e-4)
            bpy.ops.object.select_all(action="DESELECT")
            qobj.select_set(True)
            bpy.context.view_layer.objects.active = qobj

            qobj.data.remesh_voxel_size = vs
            bpy.ops.object.voxel_remesh()
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.delete_loose()
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.object.mode_set(mode="OBJECT")

            pre_faces = len(qobj.data.polygons)
            res = bpy.ops.object.quadriflow_remesh(
                target_faces=target_quads,
                use_preserve_sharp=False,
                use_preserve_boundary=False,
                use_mesh_symmetry=False,
            )
            post_faces = len(qobj.data.polygons)
            if res == {"FINISHED"} and post_faces != pre_faces and post_faces <= target_quads * 2.5:
                qf_ok = True
                break

        if not qf_ok:
            bpy.data.objects.remove(qobj, do_unlink=True)
            return {
                "status": "skipped_nonmanifold",
                "pre_faces": pre_faces,
                "post_faces": post_faces,
                "elapsed_s": round(time.perf_counter() - t0, 2),
            }

        bake_pbr_from_high_to_low(hp_obj, qobj, bake_size, "QuadriFlow")
        q_glb = out_dir / f"retopo_quad_{target_quads}.glb"
        bpy.ops.object.select_all(action="DESELECT")
        qobj.select_set(True)
        bpy.context.view_layer.objects.active = qobj
        bpy.ops.export_scene.gltf(filepath=str(q_glb), use_selection=True, export_format="GLB")

        info = inspect_meshes([qobj], q_glb)
        info["status"] = "ok"
        info["elapsed_s"] = round(time.perf_counter() - t0, 2)
        info["target_quads"] = target_quads
        info["glb"] = str(q_glb)

        scene.cycles.samples = samples
        renders = render_views([qobj], out_dir, "quad", [("front_3q", 28.0, 16.0)])
        renders["wireframe"] = render_wireframe_view([qobj], out_dir, "quad", azim_deg=28.0, elev_deg=16.0)
        info["renders"] = renders

        bpy.data.objects.remove(qobj, do_unlink=True)
        return info
    except Exception as e:
        if qobj.name in bpy.data.objects:
            bpy.data.objects.remove(qobj, do_unlink=True)
        return {"status": "failed", "error": str(e), "elapsed_s": round(time.perf_counter() - t0, 2)}


def main() -> None:
    args = parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    clear_scene()
    configure_cycles(args.render_size, args.samples)
    setup_studio_world_and_lights()

    meshes, bbox_info = import_and_normalize(args.glb)
    raw_metrics = inspect_meshes(meshes, args.glb)
    raw_metrics["bbox"] = bbox_info

    views = [
        ("front_3q", 28.0, 16.0),
        ("right", 90.0, 12.0),
        ("back_3q", 208.0, 16.0),
        ("left_3q", -52.0, 18.0),
    ]
    t_render = time.perf_counter()
    raw_renders = render_views(meshes, args.out_dir, "raw", views)
    raw_renders["wireframe"] = render_wireframe_view(meshes, args.out_dir, "raw", azim_deg=28.0, elev_deg=16.0)
    raw_metrics["render_s"] = round(time.perf_counter() - t_render, 2)
    raw_metrics["renders"] = raw_renders

    report: dict = {"glb": str(args.glb), "raw": raw_metrics}

    if not args.skip_retopo:
        hp_obj = make_joined_copy(meshes, "HighPolyMaster")
        for obj in meshes:
            obj.hide_render = True
            obj.hide_viewport = True
        hp_obj.hide_render = True
        hp_obj.hide_viewport = True

        report["retopo_decimate"] = run_decimate_and_bake(
            hp_obj, args.out_dir, args.retopo_target, args.bake_size, args.samples
        )
        report["retopo_quadriflow"] = run_quadriflow_and_bake(
            hp_obj, args.out_dir, max(1000, args.retopo_target // 2), args.bake_size, args.samples
        )
        bpy.data.objects.remove(hp_obj, do_unlink=True)

    out_json = args.out_dir / "eval_metrics.json"
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[Blender Eval] Saved {out_json}", flush=True)


if __name__ == "__main__":
    main()
