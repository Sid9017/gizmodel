"""Headless CPU inspection of the single-mesh GLBs produced by gizmodel."""
from pathlib import Path
from time import perf_counter

import numpy as np
from numba import njit
from PIL import Image
import trimesh


@njit(cache=True)
def _raster(vertices, faces, size):
    """Store only the frontmost triangle and two barycentric coordinates per pixel."""
    depth = np.full((size, size), -np.inf)
    ids = np.full((size, size), -1, np.int32)
    weights = np.zeros((size, size, 2), np.float32)
    for i, (ia, ib, ic) in enumerate(faces):
        a, b, c = vertices[ia], vertices[ib], vertices[ic]
        u, v = b - a, c - a
        det = u[0] * v[1] - u[1] * v[0]
        if abs(det) < 1e-9:
            continue
        xmin = max(0, int(min(a[0], b[0], c[0])))
        xmax = min(size, 1 + int(max(a[0], b[0], c[0])))
        ymin = max(0, int(min(a[1], b[1], c[1])))
        ymax = min(size, 1 + int(max(a[1], b[1], c[1])))
        for y in range(ymin, ymax):
            for x in range(xmin, xmax):
                dx, dy = x + .5 - a[0], y + .5 - a[1]
                h = (dx * v[1] - dy * v[0]) / det
                k = (dy * u[0] - dx * u[1]) / det
                z = a[2] + h * u[2] + k * v[2]
                if h >= 0 and k >= 0 and h + k <= 1 and z > depth[y, x]:
                    depth[y, x] = z
                    ids[y, x] = i
                    weights[y, x, 0] = h
                    weights[y, x, 1] = k
    return ids, weights


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _edges(faces):
    # Encode undirected edges without building a graph of Python objects.
    a = faces.ravel().astype(np.uint64)
    b = faces[:, [1, 2, 0]].ravel().astype(np.uint64)
    _, counts = np.unique((np.minimum(a, b) << 32) | np.maximum(a, b), return_counts=True)
    return len(counts), int((counts == 1).sum()), int((counts > 2).sum())


def _metrics(mesh, path, maps):
    # Exact-position weld for reporting only. UV and hard-edge splits otherwise
    # look like open seams even on a closed surface.
    _, inverse = np.unique(mesh.vertices, axis=0, return_inverse=True)
    faces = inverse.ravel()[mesh.faces]
    edges, boundary, nonmanifold = _edges(faces)
    return {
        'mesh_objects': 1, 'vertices': len(mesh.vertices), 'edges': edges,
        'welded_vertices': int(inverse.max()) + 1, 'faces': len(faces),
        'triangulated_faces': len(faces), 'triangles_raw': len(faces), 'quads_raw': 0,
        'boundary_edges': boundary, 'non_manifold_edges': nonmanifold,
        'is_watertight': boundary == 0 and nonmanifold == 0,
        'glb_size_mb': round(path.stat().st_size / 2**20, 2),
        'has_uv': getattr(mesh.visual, 'uv', None) is not None,
        'textures': [{'name': name, 'width': image.width, 'height': image.height}
                     for name, image in maps.items()],
    }


def _render(mesh, maps, azimuth, elevation, size):
    az, el = np.radians([azimuth, elevation])
    eye = np.array([np.sin(az)*np.cos(el), np.sin(el), np.cos(az)*np.cos(el)])
    right = _unit(np.cross([0, 1, 0], eye))
    coords = mesh.vertices @ np.stack([right, np.cross(right, eye), eye]).T
    xy = coords[:, :2]
    xy -= (xy.min(0) + xy.max(0)) * .5
    xy *= size * .90 / max(np.ptp(xy, axis=0).max(), 1e-6)
    xy += size / 2
    ids, weights = _raster(np.asarray(coords), np.asarray(mesh.faces), size)
    mask = ids >= 0
    if not mask.any():
        raise ValueError('mesh has no visible triangles')
    faces = mesh.faces[ids[mask]]
    w = weights[mask]
    bary = np.column_stack((1 - w.sum(1), w))

    def interpolate(values):
        return np.einsum('ijk,ij->ik', np.asarray(values)[faces], bary)

    normal = _unit(interpolate(mesh.vertex_normals))
    base, metal, roughness = .55, 0., .8
    if 'baseColorTexture' in maps:
        uv = interpolate(mesh.visual.uv)

        def sample(image):
            # Trimesh's UV origin is bottom left. Pillow's is top left.
            x = np.clip((uv[:, 0] * image.width).astype(int), 0, image.width - 1)
            y = np.clip(((1 - uv[:, 1]) * image.height).astype(int), 0, image.height - 1)
            return np.asarray(image.convert('RGB'))[y, x].astype(np.float32) / 255

        base = sample(maps['baseColorTexture']) ** 2.2
        if 'metallicRoughnessTexture' in maps:
            orm = sample(maps['metallicRoughnessTexture'])
            metal, roughness = orm[:, 2:3], orm[:, 1:2]

    # A fast inspection light rig. The GLB viewer remains the PBR reference.
    reflectance = .04 * (1 - metal) + base * metal
    shade = (.38 + .14 * normal[:, 1:2]) * (base * (1 - metal) + reflectance * .85)
    for direction, power in [([.45, .82, .65], .85), ([-.8, .3, .4], .35), ([.2, .55, -.9], .65)]:
        light = _unit(np.array(direction))
        exponent = 2 + 50 * (1 - roughness)**2
        diffuse = np.clip((normal @ light)[:, None], 0, 1)
        spec = np.clip((normal @ _unit(light + eye))[:, None], 0, 1)**exponent
        shade += power * diffuse * (base * (1 - metal) + reflectance * (.32 + spec * (exponent + 2) / 6))
    rgb = np.full((size, size, 3), [34, 48, 61], np.uint8)
    rgb[mask] = np.clip((shade / (1 + .48 * shade))**(1/2.2) * 255, 0, 255).astype(np.uint8)
    return rgb, ids


def inspect_glb(path: Path, out: Path, prefix: str, size: int) -> dict:
    mesh = trimesh.load_mesh(path, process=False)
    if mesh.is_empty or not np.isfinite(mesh.vertices).all():
        raise ValueError(f'Invalid GLB geometry: {path}')
    material = getattr(mesh.visual, 'material', None)
    slots = ('baseColorTexture', 'metallicRoughnessTexture', 'normalTexture', 'emissiveTexture')
    maps = {name: getattr(material, name) for name in slots if getattr(material, name, None) is not None}
    summary = _metrics(mesh, path, maps)
    started = perf_counter()
    renders = {}
    views = [('front_3q', 28), ('back_3q', 208)]
    if prefix == 'raw':
        views += [('right', 90), ('left_3q', -52)]
    for label, azimuth in views:
        pixels, ids = _render(mesh, maps, azimuth, 16, size)
        filename = f'{prefix}_{label}.png'
        Image.fromarray(pixels).save(out / filename)
        renders[label] = filename
        if label == 'front_3q':
            edges = (ids != np.roll(ids, 1, axis=0)) | (ids != np.roll(ids, 1, axis=1))
            pixels[ids >= 0] = [191, 204, 208]
            pixels[edges] = [35, 51, 60]
            renders['wireframe'] = f'{prefix}_wireframe.png'
            Image.fromarray(pixels).save(out / renders['wireframe'])
    summary.update(renders=renders, render_s=round(perf_counter() - started, 3))
    return summary
