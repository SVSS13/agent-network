/**
 * Pure TypeScript 3D vector algebra & perspective projection utilities.
 * Zero WebGL/Three.js overhead — drives crisp 60fps SVG vector visuals.
 */

export interface Vec2 {
  x: number
  y: number
}

export interface Vec3 {
  x: number
  y: number
  z: number
}

export interface ProjectedPoint {
  x: number
  y: number
  z: number
  scale: number
  alpha: number
}

export function rotateX(v: Vec3, angle: number): Vec3 {
  const c = Math.cos(angle)
  const s = Math.sin(angle)
  return {
    x: v.x,
    y: v.y * c - v.z * s,
    z: v.y * s + v.z * c,
  }
}

export function rotateY(v: Vec3, angle: number): Vec3 {
  const c = Math.cos(angle)
  const s = Math.sin(angle)
  return {
    x: v.x * c + v.z * s,
    y: v.y,
    z: -v.x * s + v.z * c,
  }
}

export function rotateZ(v: Vec3, angle: number): Vec3 {
  const c = Math.cos(angle)
  const s = Math.sin(angle)
  return {
    x: v.x * c - v.y * s,
    y: v.x * s + v.y * c,
    z: v.z,
  }
}

export function project3D(
  v: Vec3,
  cx: number,
  cy: number,
  fov = 380,
  viewerDist = 3.2,
  unitPx = 100,
): ProjectedPoint {
  const depth = Math.max(0.4, viewerDist - v.z)
  const scale = fov / (depth * 90)
  const alpha = Math.max(0.18, Math.min(1.0, (v.z + 1.15) / 2.05))
  return {
    x: cx + v.x * scale * unitPx,
    y: cy + v.y * scale * unitPx,
    z: v.z,
    scale,
    alpha,
  }
}

export function normalize3(v: Vec3): Vec3 {
  const len = Math.hypot(v.x, v.y, v.z) || 1
  return { x: v.x / len, y: v.y / len, z: v.z / len }
}

/**
 * True 3D spherical linear interpolation (geodesic great-circle arc on the unit sphere),
 * with optional slight radial lift so signal pulses float crisply above the wireframe.
 */
export function slerpArcPoint(a: Vec3, b: Vec3, t: number, lift = 0.08): Vec3 {
  const va = normalize3(a)
  const vb = normalize3(b)
  const dot = Math.max(-0.9999, Math.min(0.9999, va.x * vb.x + va.y * vb.y + va.z * vb.z))
  const omega = Math.acos(dot)
  const r = 1 + lift * Math.sin(Math.PI * t)

  if (omega < 1e-4) {
    return { x: va.x * r, y: va.y * r, z: va.z * r }
  }
  const sinO = Math.sin(omega)
  const w0 = Math.sin((1 - t) * omega) / sinO
  const w1 = Math.sin(t * omega) / sinO
  return {
    x: (va.x * w0 + vb.x * w1) * r,
    y: (va.y * w0 + vb.y * w1) * r,
    z: (va.z * w0 + vb.z * w1) * r,
  }
}

/**
 * Distribute nodes cleanly across 3 latitude bands (accepted crown, judged belt, pruned south)
 * ordered by real cosine similarity, using golden-angle azimuth so labels never collide.
 */
export function spherePointForBand(
  band: 'accepted' | 'judged_rejected' | 'pruned',
  rankFraction: number,
  index: number,
  radius = 1.0,
): Vec3 {
  const f = Math.max(0, Math.min(1, rankFraction))
  let polar: number
  if (band === 'accepted') {
    polar = 0.42 + f * 0.56 // 24° .. 56° (upper crown around post pole)
  } else if (band === 'judged_rejected') {
    polar = 1.18 + f * 0.72 // 68° .. 109° (equatorial band)
  } else {
    polar = 2.02 + f * 0.68 // 116° .. 155° (southern hemisphere)
  }
  const goldenAngle = Math.PI * (3 - Math.sqrt(5))
  const azimuth = index * goldenAngle + (band === 'accepted' ? 0.35 : 0)

  const sinP = Math.sin(polar)
  return {
    x: radius * sinP * Math.cos(azimuth),
    y: -radius * Math.cos(polar),
    z: radius * sinP * Math.sin(azimuth),
  }
}

export function quadraticBezierPoint(p0: Vec2, p1: Vec2, p2: Vec2, t: number): Vec2 {
  const mt = 1 - t
  return {
    x: mt * mt * p0.x + 2 * mt * t * p1.x + t * t * p2.x,
    y: mt * mt * p0.y + 2 * mt * t * p1.y + t * t * p2.y,
  }
}

export function easeOutCubic(t: number): number {
  const c = Math.max(0, Math.min(1, t))
  return 1 - Math.pow(1 - c, 3)
}

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}
