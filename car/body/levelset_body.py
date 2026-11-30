"""levelset_body.py -- the 3-D level-set body (owner 2026-11-28: "try both millable surfaces and a 3-D level set").

The body (and nose) is the zero level of a field phi(x, |y|, z) (mm, negative inside): a cubic B-spline on a regular
lattice of spacing h over the car's box, y >= 0 (the car is symmetric). Unlike freeform.Freeform's top / bottom /
side surfaces it can draw any topology the field can: channels, undercuts, bridges, holes through the body. Whatever
the ball mill cannot reach is closed by param_body's milling exactly as for any body; what the rules forbid or
require is applied by the rule masks as for any body. carhybrid/genome.py projects the genome onto the rules before
a build (so the masks rarely act) and fills enclosed voids (a body has none: owner 2026-11-28).

phi is LINEAR in the coefficients (B-spline evaluation without prefilter), so the adjoint's surface sensitivity
maps exactly onto them: d phi / d c_j = B_j(x), normal speed V_j = -B_j / |grad phi| (carhybrid/genome_grad.py).

freeform.Freeform.from_dict returns a LevelSetBody for {"kind": "levelset", ...}, and freeform.field evaluates it,
so run_car, param_body, the nose and nose_split use it unchanged.
"""
from __future__ import annotations

import base64
import dataclasses
from dataclasses import dataclass

import numpy as np

KIND = "levelset"


@dataclass(frozen=True)
class LevelSetBody:
    origin: tuple = (0.0, 0.0, 0.0)     # mm: the lattice's first node (x, |y|, z)
    h: float = 4.0                      # mm between nodes
    shape: tuple = (1, 1, 1)            # nodes along x, |y|, z
    coef: bytes = b""                   # float32 B-spline coefficients, C order, base64 in JSON
    x_tip_mm: float = 0.0               # the body + nose run from here ...
    x_rear_mm: float = 240.0            # ... to the rear face (as Freeform)
    blend_mm: float = 1.5               # unused: kept so code reading Freeform.blend_mm runs
    kind: str = KIND

    # ------------------------------------------------------------------ data
    def c(self) -> np.ndarray:
        return np.frombuffer(self.coef, dtype=np.float32).reshape(self.shape).astype(float)

    @classmethod
    def from_coef(cls, origin, h, c, x_tip_mm, x_rear_mm):
        c = np.asarray(c, np.float32)
        return cls(tuple(float(v) for v in origin), float(h), tuple(int(v) for v in c.shape), c.tobytes(),
                   float(x_tip_mm), float(x_rear_mm))

    def with_coef(self, c):
        return dataclasses.replace(self, coef=np.asarray(c, np.float32).reshape(self.shape).tobytes())

    def as_dict(self):
        return {"kind": KIND, "origin": list(self.origin), "h": self.h, "shape": list(self.shape),
                "coef_f32_b64": base64.b64encode(self.coef).decode(), "x_tip_mm": self.x_tip_mm,
                "x_rear_mm": self.x_rear_mm, "blend_mm": self.blend_mm}

    @classmethod
    def from_dict(cls, d):
        return cls(tuple(d["origin"]), float(d["h"]), tuple(d["shape"]), base64.b64decode(d["coef_f32_b64"]),
                   float(d["x_tip_mm"]), float(d["x_rear_mm"]), float(d.get("blend_mm", 1.5)))

    # ------------------------------------------------------------------ the field
    def lattice_coords(self, X, Y, Z):
        o = self.origin
        return [(np.asarray(X, float) - o[0]) / self.h, (np.abs(np.asarray(Y, float)) - o[1]) / self.h,
                (np.asarray(Z, float) - o[2]) / self.h]

    def phi(self, X, Y, Z, x_tip=None, x_rear=None):
        """The field at points (any shape), mm, negative inside; positive outside the lattice and outside
        x_tip .. x_rear (the planes every body ends at)."""
        from scipy import ndimage
        X = np.asarray(X, float)
        shp = X.shape
        q = [a.ravel() for a in self.lattice_coords(X, Y, Z)]
        f = ndimage.map_coordinates(self.c(), q, order=3, mode="nearest", prefilter=False)
        # outside the lattice: air (the box's own distance, so the field stays continuous at its faces)
        out = np.full(f.shape, -np.inf)                     # (a 0 start clamped phi >= 0 everywhere: an empty body)
        for ax, (a, n) in enumerate(zip(q, self.shape)):
            # y is |y| (the car is mirrored): its low face is the centre plane, never "outside" -- a wall there held
            # phi >= -|y|, air on the centre plane of every level-set car (audit 2026-11-29)
            lo_wall = -np.inf if ax == 1 else (1.0 - a)
            out = np.maximum(out, np.maximum(lo_wall, a - (n - 2.0)) * self.h)
        f = np.maximum(f, out)
        x_tip = self.x_tip_mm if x_tip is None else x_tip
        x_rear = self.x_rear_mm if x_rear is None else x_rear
        f = np.maximum(f, np.maximum(x_tip - X.ravel(), X.ravel() - x_rear))
        return f.reshape(shp)

    def basis(self, P):
        """(rows, cols, vals): the B-spline weights of each point's 64 coefficients (point i, flat coefficient j,
        B_j(P_i)): d phi(P_i) / d c_j, for the adjoint map and the metric. Zeroed where phi() is clamped by
        the lattice box or x_tip/x_rear."""
        from scipy import ndimage
        P = np.asarray(P, float)
        q_list = self.lattice_coords(P[:, 0], P[:, 1], P[:, 2])
        q = np.stack(q_list, 1)
        f_raw = ndimage.map_coordinates(self.c(), [a.ravel() for a in q_list], order=3, mode="nearest", prefilter=False)
        clamp = np.maximum(self.x_tip_mm - P[:, 0], P[:, 0] - self.x_rear_mm)
        for ax, (a, n) in enumerate(zip(q_list, self.shape)):
            lo_wall = -np.inf if ax == 1 else (1.0 - a)
            clamp = np.maximum(clamp, np.maximum(lo_wall, a - (n - 2.0)) * self.h)
        active = (f_raw >= clamp).astype(float)
        base = np.floor(q).astype(int) - 1
        t = q - np.floor(q)
        w = [_bspline_w(t[:, d]) for d in range(3)]          # (N, 4) each
        rows, cols, vals = [], [], []
        nx, ny, nz = self.shape
        for a in range(4):
            for b in range(4):
                for c in range(4):
                    i = np.clip(base[:, 0] + a, 0, nx - 1)
                    j = np.clip(base[:, 1] + b, 0, ny - 1)
                    k = np.clip(base[:, 2] + c, 0, nz - 1)
                    rows.append(np.arange(len(P))); cols.append((i * ny + j) * nz + k)
                    vals.append(active * w[0][:, a] * w[1][:, b] * w[2][:, c])
        return np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)


def _bspline_w(t):
    """Cubic B-spline weights of the four nodes floor(q)-1 .. floor(q)+2 at fraction t."""
    t = np.asarray(t, float)
    return np.stack([(1 - t) ** 3 / 6, (3 * t ** 3 - 6 * t ** 2 + 4) / 6, (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6,
                     t ** 3 / 6], 1)


def fit_coef(field_fn, origin, h, shape, iters=0):
    """Coefficients whose B-spline interpolates field_fn at the nodes (ndimage.spline_filter)."""
    from scipy import ndimage
    nx, ny, nz = shape
    X, Y, Z = np.meshgrid(origin[0] + h * np.arange(nx), origin[1] + h * np.arange(ny), origin[2] + h * np.arange(nz),
                          indexing="ij")
    f = field_fn(X, Y, Z)
    return ndimage.spline_filter(np.asarray(f, float), order=3, mode="nearest")
