"""Generate the original, dependency-free low-poly UAV used by the 3D demo."""
from __future__ import annotations

import base64
import json
import struct
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "web3d/public/models/aeroweather_uav.gltf"


def main():
    # One unit cube instanced by glTF nodes: body, four arms, four rotors and a nose marker.
    positions = [
        (-.5, -.5, -.5), (.5, -.5, -.5), (.5, .5, -.5), (-.5, .5, -.5),
        (-.5, -.5, .5), (.5, -.5, .5), (.5, .5, .5), (-.5, .5, .5),
    ]
    indices = [0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4,
               1, 2, 6, 1, 6, 5, 2, 3, 7, 2, 7, 6, 3, 0, 4, 3, 4, 7]
    pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    idx_bytes = b"".join(struct.pack("<H", i) for i in indices)
    padding = b"\0" * ((4 - len(pos_bytes) % 4) % 4)
    blob = pos_bytes + padding + idx_bytes
    uri = "data:application/octet-stream;base64," + base64.b64encode(blob).decode()
    nodes = [
        {"name": "carbon body", "mesh": 0, "scale": [1.5, .82, .35]},
        {"name": "front marker", "mesh": 1, "translation": [.88, 0, .02], "scale": [.34, .25, .18]},
    ]
    for i, (x, y) in enumerate(((1, 1), (1, -1), (-1, 1), (-1, -1))):
        nodes.append({"name": f"arm {i+1}", "mesh": 0, "translation": [x*.7, y*.7, 0],
                      "scale": [1.15, .12, .10], "rotation": [0, 0, (1 if x*y>0 else -1)*.3826834, .9238795]})
        nodes.append({"name": f"rotor {i+1}", "mesh": 1, "translation": [x*1.35, y*1.35, .08],
                      "scale": [.72, .72, .045]})
    gltf = {
        "asset": {"version": "2.0", "generator": "AeroWeather original low-poly UAV generator"},
        "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes,
        "materials": [
            {"name": "carbon", "pbrMetallicRoughness": {"baseColorFactor": [.025, .12, .16, 1], "metallicFactor": .65, "roughnessFactor": .28}},
            {"name": "signal cyan", "pbrMetallicRoughness": {"baseColorFactor": [.03, .86, 1, 1], "metallicFactor": .25, "roughnessFactor": .22}, "emissiveFactor": [0, .22, .32]},
        ],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]},
            {"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 1}]},
        ],
        "buffers": [{"uri": uri, "byteLength": len(blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_bytes) + len(padding), "byteLength": len(idx_bytes), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [-.5,-.5,-.5], "max": [.5,.5,.5]},
            {"bufferView": 1, "componentType": 5123, "count": len(indices), "type": "SCALAR"},
        ],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(gltf, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUTPUT.parent / "LICENSE.txt").write_text(
        "AeroWeather UAV model\nCopyright (c) 2026 AeroWeather project contributors.\n"
        "Original project asset. Licensed under CC0 1.0 Universal for project demonstration and redistribution.\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
