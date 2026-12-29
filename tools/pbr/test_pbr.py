"""Tiny synthetic GLBs for the CLI. No model weights or Blender required."""
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import unittest

from PIL import Image

EXE = Path(sys.argv.pop(1)).resolve()


def fixture(path, material, pixels=None):
    # XY plane in the GLB, with upper left UV at (0, 0).
    blob = bytearray(struct.pack('<12f8f6H', -1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0,
                                 0, 1, 1, 1, 1, 0, 0, 0, 0, 1, 2, 2, 3, 0))
    views = [{'buffer': 0, 'byteOffset': off, 'byteLength': length}
             for off, length in [(0, 48), (48, 32), (80, 12)]]
    g = {'asset': {'version': '2.0'}, 'bufferViews': views, 'materials': [material],
         'accessors': [{'bufferView': i, 'componentType': kind, 'count': count, 'type': t}
                       for i, kind, count, t in [(0, 5126, 4, 'VEC3'), (1, 5126, 4, 'VEC2'), (2, 5123, 6, 'SCALAR')]],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'indices': 2, 'material': 0}]}],
         'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}]}
    if pixels:
        img = Image.new('RGB', (8, 8))
        img.putdata([pixels[y // 4] for y in range(8) for _ in range(8)])
        encoded = io.BytesIO()
        img.save(encoded, 'PNG')
        png = encoded.getvalue()
        g['textures'] = [{'source': 0}]
        g['images'] = [{'bufferView': 3, 'mimeType': 'image/png'}]
        views.append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(png)})
        blob.extend(png)
    g['buffers'] = [{'byteLength': len(blob)}]
    body = json.dumps(g).encode()
    body += b' ' * (-len(body) % 4)
    blob += b'\0' * (-len(blob) % 4)
    path.write_bytes(struct.pack('<5I', 0x46546C67, 2, 28 + len(body) + len(blob), len(body), 0x4E4F534A)
                     + body + struct.pack('<II', len(blob), 0x004E4942) + blob)


class TestBake(unittest.TestCase):
    def setUp(self):
        self.src = Path(self._testMethodName + '-high.glb')
        self.low = Path(self._testMethodName + '-low.glb')
        self.out = Path(self._testMethodName + '-out.glb')
        self.cmd = [EXE, 'pair', self.src, self.low, self.out]
        fixture(self.low, {'pbrMetallicRoughness': {'metallicFactor': 0.99}})

    def bake(self):
        subprocess.run(self.cmd, check=True, capture_output=True)
        raw = self.out.read_bytes()
        size, = struct.unpack_from('<I', raw, 12)
        self.g = json.loads(raw[20:20 + size])
        self.bin = raw[28 + size:]
        return self.g['materials'][0]

    def sample(self, slot, y):
        img = self.g['images'][self.g['textures'][slot['index']]['source']]
        view = self.g['bufferViews'][img['bufferView']]
        start = view.get('byteOffset', 0)
        with Image.open(io.BytesIO(self.bin[start:start + view['byteLength']])) as texture:
            return texture.getpixel((300, y))

    def test_linear_channels_and_vertical_orientation(self):
        fixture(self.src, {'pbrMetallicRoughness': {'metallicRoughnessTexture': {'index': 0},
                                                     'roughnessFactor': 0.5, 'metallicFactor': 0.25}},
                [(255, 64, 192), (0, 220, 12)])
        mat = self.bake()
        pbr = mat['pbrMetallicRoughness']
        orm = pbr['metallicRoughnessTexture']
        self.assertEqual(orm['index'], mat['occlusionTexture']['index'])
        self.assertEqual((pbr['metallicFactor'], pbr['roughnessFactor']), (1, 1))
        self.assertEqual(self.sample(orm, 128)[1:], (32, 48))
        self.assertEqual(self.sample(orm, 900)[1:], (110, 3))
        self.assertNotIn('emissiveTexture', mat)

    def test_emission_in_linear_light(self):
        fixture(self.src, {'emissiveTexture': {'index': 0}, 'emissiveFactor': [1, 0.5, 0],
                           'extensions': {'KHR_materials_emissive_strength': {'emissiveStrength': 5}}},
                [(128, 255, 255), (0, 0, 0)])
        mat = self.bake()
        self.assertIn('KHR_materials_emissive_strength', self.g['extensionsUsed'])
        self.assertEqual(mat['extensions']['KHR_materials_emissive_strength']['emissiveStrength'], 5)
        self.assertEqual(self.sample(mat['emissiveTexture'], 128), (128, 188, 0))
        self.assertEqual(self.sample(mat['emissiveTexture'], 900), (0, 0, 0))

    def test_factors_only_and_no_overwrite(self):
        fixture(self.src, {'pbrMetallicRoughness': {'baseColorFactor': [1, 0, 0, 1],
                                                     'roughnessFactor': 0.8, 'metallicFactor': 0.2}})
        pbr = self.bake()['pbrMetallicRoughness']
        self.assertEqual(self.sample(pbr['metallicRoughnessTexture'], 512)[1:], (204, 51))
        self.assertEqual(self.sample(pbr['baseColorTexture'], 512), (255, 0, 0))
        self.assertNotEqual(subprocess.run(self.cmd, capture_output=True).returncode, 0)

    def test_invalid_texture_is_not_silently_dropped(self):
        fixture(self.src, {'pbrMetallicRoughness': {'metallicRoughnessTexture': {'index': 3}}})
        result = subprocess.run(self.cmd, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'missing glTF texture', result.stderr)
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
