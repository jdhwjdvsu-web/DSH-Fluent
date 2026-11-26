"""Read-only thermal and velocity post-processing from saved Fluent CFF fields."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import h5py
import numpy as np

from .material_study import file_sha256

EDGE_PAIRS = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
TEMPERATURE_COLORS = ((32, 44, 92), (32, 122, 136), (117, 188, 118), (250, 230, 123), (202, 60, 45))
VELOCITY_COLORS = ((25, 34, 65), (28, 86, 149), (38, 153, 172), (108, 204, 173), (251, 239, 135))
SLICE_Z = .04


def _ranges(table):
    names = table["name"][0].decode().split(";")
    columns = [table[key][()] for key in ("id", "minId", "maxId")]
    if len(names) != len(columns[0]):
        raise ValueError("CFF_ZONE_TOPOLOGY_INVALID")
    return {name: tuple(map(int, values)) for name, values in zip(names, zip(*columns))}


def _partitioned(group, size, dimensions=1):
    shape = (size,) if dimensions == 1 else (size, dimensions)
    output = np.full(shape, np.nan)
    for segment in group.values():
        begin, end = (int(segment.attrs[k][0]) for k in ("minId", "maxId"))
        if not 1 <= begin <= end <= size or np.any(np.isfinite(output[begin - 1:end])):
            raise ValueError("CFF_OVERLAPPING_OR_INVALID_NATIVE_PARTITIONS")
        output[begin - 1:end] = segment[()]
    return output


def _cells(mesh):
    coordinates = _partitioned(mesh["nodes/coords"], int(mesh["nodes/zoneTopology/maxId"][-1]), 3)
    face_blocks = list(mesh["faces/nodes"].values())
    if len(face_blocks) != 1 or np.any(face_blocks[0]["nnodes"][()] != 3):
        raise ValueError("CFF_TRIANGULAR_FACE_TOPOLOGY_REQUIRED")
    triangles = face_blocks[0]["nodes"][()].reshape(-1, 3).astype(np.int64) - 1
    cell_ranges = _ranges(mesh["cells/zoneTopology"])
    cells_count = max(row[2] for row in cell_ranges.values())
    if not np.all(np.isfinite(coordinates)) or np.any(triangles < 0) or np.any(triangles >= len(coordinates)):
        raise ValueError("CFF_INVALID_NATIVE_NODE_IDS")
    cell0 = _partitioned(mesh["faces/c0"], len(triangles)).astype(np.int64) - 1
    c1_values = _partitioned(mesh["faces/c1"], len(triangles))
    cell1 = np.where(np.isfinite(c1_values), c1_values, 0).astype(np.int64) - 1
    if np.any(cell0 < 0) or np.any(cell0 >= cells_count) or np.any(cell1 >= cells_count):
        raise ValueError("CFF_INVALID_NATIVE_CELL_IDS")
    interior = cell1 >= 0
    connected = np.concatenate((cell0, cell1[interior]))
    incidences = np.concatenate((np.arange(len(cell0)), np.flatnonzero(interior)))
    count = np.bincount(connected, minlength=cells_count)
    if np.any(count != 4):
        raise ValueError("CFF_TETRAHEDRAL_CELL_TOPOLOGY_REQUIRED")
    faces = incidences[np.argsort(connected, kind="stable")].reshape(-1, 4)
    corner_faces = triangles[faces]
    base, another = corner_faces[:, 0], corner_faces[:, 1]
    novel = ~np.any(another[:, :, None] == base[:, None, :], axis=2)
    if np.any(novel.sum(axis=1) != 1):
        raise ValueError("CFF_TETRAHEDRAL_CELL_CONNECTIVITY_INVALID")
    corners = np.column_stack((base, another[novel]))
    if not np.all(np.any(corner_faces[:, :, :, None] == corners[:, None, None, :], axis=3)):
        raise ValueError("CFF_TETRAHEDRAL_CELL_VERTEX_SET_INVALID")
    return coordinates, triangles, cell0, cell1, corners, faces, cell_ranges


def _gradient(coordinates, triangles, cell0, cell1, corners, faces, temperature, face_temperature, housing):
    vertices = coordinates[corners]
    centers = vertices.mean(axis=1)
    xyz_faces = coordinates[triangles]
    normals = np.cross(xyz_faces[:, 1] - xyz_faces[:, 0], xyz_faces[:, 2] - xyz_faces[:, 0]) * .5
    centroids = xyz_faces.mean(axis=1)
    volumes = np.abs(np.einsum("ij,ij->i", vertices[:, 1] - vertices[:, 0],
        np.cross(vertices[:, 2] - vertices[:, 0], vertices[:, 3] - vertices[:, 0]))) / 6
    owned = faces[housing]
    valid = cell1 >= 0
    inner = owned[valid[owned]]
    d0 = np.linalg.norm(centroids[inner] - centers[cell0[inner]], axis=1)
    d1 = np.linalg.norm(centroids[inner] - centers[cell1[inner]], axis=1)
    estimates = face_temperature.copy()
    estimates[inner] = (temperature[cell0[inner]] * d1 + temperature[cell1[inner]] * d0) / (d0 + d1)
    if not np.all(np.isfinite(estimates[owned])) or np.any(volumes[housing] <= 0):
        raise ValueError("CFF_HOUSING_GRADIENT_INPUT_INCOMPLETE")
    outward = np.sign(np.einsum("ijk,ijk->ij", normals[owned], centroids[owned] - centers[housing, None]))
    # Subtract the local constant part to reduce roundoff in the face sum.
    delta = estimates[owned] - temperature[housing, None]
    sums = (normals[owned] * (outward * delta)[:, :, None]).sum(axis=1)
    gradients = np.linalg.norm(sums, axis=1) / volumes[housing]
    return {"status": "SAVED_MESH_GREEN_GAUSS_RECONSTRUCTION", "unit": "K/m",
            "volume_weighted_mean": float(np.average(gradients, weights=volumes[housing])),
            "max": float(np.max(gradients)), "cells": len(housing),
            "volume_m3": float(volumes[housing].sum()),
            "fields": ["cells/SV_T", "faces/SV_T"],
            "method": "Tetrahedral mesh Green–Gauss, distance-weighted internal face temperatures, native boundary-face temperatures"}


def _polygons(vertices, values, ids):
    z = vertices[ids, :, 2]
    candidates = ids[(z.min(axis=1) < SLICE_Z) & (z.max(axis=1) >= SLICE_Z)]
    polygons = []
    kept = []
    for cell in candidates:
        points = vertices[cell]
        sides = points[:, 2] >= SLICE_Z
        boundary = []
        for i, j in EDGE_PAIRS:
            if sides[i] != sides[j]:
                left, right = points[i], points[j]
                fraction = (SLICE_Z - left[2]) / (right[2] - left[2])
                boundary.append((left + fraction * (right - left))[:2])
        boundary = np.unique(np.asarray(boundary), axis=0)
        if len(boundary) < 3:
            continue
        radial = boundary - boundary.mean(axis=0)
        order = np.argsort(np.arctan2(radial[:, 1], radial[:, 0]))
        polygons.append([float(value) for value in boundary[order].flatten()])
        kept.append(float(values[cell]))
    if not polygons or not np.all(np.isfinite(kept)):
        raise ValueError("CFF_SECTION_HAS_NO_VALID_FIELD")
    return {"polygons_xy_m": polygons, "values": kept}


def extract(case, data, *, case_sha256, data_sha256, base_temperature, volume_m3):
    if file_sha256(case) != case_sha256 or file_sha256(data) != data_sha256:
        raise ValueError("CFF_JOB_SNAPSHOT_HASH_CHANGED")
    with h5py.File(case, "r") as geometry, h5py.File(data, "r") as state:
        mesh = geometry["meshes/1"]
        coords, triangles, c0, c1, corners, faces, cells = _cells(mesh)
        if cells["solid_housing"][0] != 3:
            raise ValueError("CFF_PROTECTED_HOUSING_ID_CHANGED")
        housing = np.arange(cells["solid_housing"][1] - 1, cells["solid_housing"][2])
        fluid = np.concatenate([np.arange(first - 1, last) for name, (_, first, last) in cells.items()
                                if name in {"fluid_air", "fluid_upstream_minus", "fluid_upstream_plus"}])
        fields = state["results/1/phase-1"]
        temperature = _partitioned(fields["cells/SV_T"], len(corners))
        face_temperature = _partitioned(fields["faces/SV_T"], len(triangles))
        face_id, lo, hi = _ranges(mesh["faces/zoneTopology"])["interface-3_s_54"]
        if face_id != 60:
            raise ValueError("CFF_PROTECTED_BASE_FACE_CHANGED")
        base_xyz = coords[triangles[lo - 1:hi]]
        weights = np.linalg.norm(np.cross(base_xyz[:, 1] - base_xyz[:, 0], base_xyz[:, 2] - base_xyz[:, 0]), axis=1) * .5
        check = float(np.average(face_temperature[lo - 1:hi], weights=weights))
        if not np.isclose(check, base_temperature, rtol=0, atol=.001) or not np.isclose(weights.sum(), .0036, rtol=1e-8):
            raise ValueError("CFF_BASE_FACE_TEMPERATURE_OR_AREA_MISMATCH")
        gradient = _gradient(coords, triangles, c0, c1, corners, faces, temperature, face_temperature, housing)
        if not np.isclose(gradient["volume_m3"], volume_m3, rtol=1e-8):
            raise ValueError("CFF_HOUSING_VOLUME_MISMATCH")
        speed = np.linalg.norm(np.column_stack([_partitioned(fields[f"cells/SV_{axis}"], len(corners))
                                               for axis in "UVW"]), axis=1)
        vertices = coords[corners]
        return {"gradient": gradient, "reference_base_temperature_K": check, "slice_z_m": SLICE_Z,
                "temperature": _polygons(vertices, temperature, housing),
                "velocity": _polygons(vertices, speed, fluid)}


def _rgb(value, limits, palette):
    low, high = limits
    span = max(high - low, np.finfo(float).eps)
    index = np.clip((value - low) / span, 0, 1) * (len(palette) - 1)
    left = min(int(index), len(palette) - 2)
    fraction = index - left
    return "#" + "".join(f"{int(round((1 - fraction) * a + fraction * b)):02x}"
                          for a, b in zip(palette[left], palette[left + 1]))


def plot(field, data, limits):
    offsets = np.asarray([xy for polygon in data["polygons_xy_m"]
                          for xy in zip(polygon[::2], polygon[1::2])])
    origin, end = offsets.min(axis=0), offsets.max(axis=0)
    scale = min(720 / max(end[0] - origin[0], 1e-10), 460 / max(end[1] - origin[1], 1e-10))
    palette = TEMPERATURE_COLORS if field == "temperature" else VELOCITY_COLORS
    label = "Housing temperature (K)" if field == "temperature" else "Air speed (m/s)"
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 620">',
             '<rect width="920" height="620" fill="white"/>',
             f'<text x="36" y="40" font-family="sans-serif" font-size="21">{label} | XY section, z = 0.040 m</text>']
    for raw, value in zip(data["polygons_xy_m"], data["values"]):
        points = " ".join(f"{75 + (x - origin[0]) * scale:.2f},{525 - (y - origin[1]) * scale:.2f}"
                          for x, y in zip(raw[::2], raw[1::2]))
        fill = _rgb(value, limits, palette)
        lines.append(f'<polygon points="{points}" fill="{fill}" stroke="{fill}" stroke-width="0.7"/>')
    low, high = limits
    for i in range(100):
        value = low + (high - low) * i / 99
        lines.append(f'<rect x="{93 + 6 * i}" y="565" width="6.2" height="12" fill="{_rgb(value, limits, palette)}"/>')
    lines.extend([f'<text x="93" y="602" font-family="sans-serif" font-size="14">{low:.4g}</text>',
                  f'<text x="658" y="602" font-family="sans-serif" font-size="14">{high:.4g}</text>',
                  '<text x="80" y="545" font-family="sans-serif" font-size="12">+X → · +Y ↑ · cell values at the mesh section</text>',
                  '</svg>'])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    cases = {group: extract(**inputs) for group, inputs in request.items()}
    limits = {key: (min(min(x[key]["values"]) for x in cases.values()),
                    max(max(x[key]["values"]) for x in cases.values())) for key in ("temperature", "velocity")}
    closeout = {}
    for group, result in cases.items():
        folder = args.output / group
        folder.mkdir()
        images = {}
        for field in ("temperature", "velocity"):
            path = folder / (field + ".svg")
            path.write_text(plot(field, result[field], limits[field]), encoding="utf-8")
            images[field + "_image"] = {"path": str(path), "bytes": path.stat().st_size, "sha256": file_sha256(path),
                                        "type": "image/svg+xml", "color_limits": limits[field]}
        closeout[group] = {"gradient": result["gradient"], "temperature_reference_K": result["reference_base_temperature_K"],
                           "images": images, "slice_z_m": result["slice_z_m"]}
    print(json.dumps(closeout, allow_nan=False))


if __name__ == "__main__":
    main()
