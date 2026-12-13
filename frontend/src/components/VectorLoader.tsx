import { useEffect, useState } from 'react'
import {
  prefersReducedMotion,
  project3D,
  rotateX,
  rotateY,
  type Vec3,
} from './vectorMath'

// Unit octahedron vertices & edges for crisp lightweight 3D wireframe loader
const OCTA_VERTS: Vec3[] = [
  { x: 0, y: -1, z: 0 },
  { x: 1, y: 0, z: 0 },
  { x: 0, y: 0, z: 1 },
  { x: -1, y: 0, z: 0 },
  { x: 0, y: 0, z: -1 },
  { x: 0, y: 1, z: 0 },
]

const OCTA_EDGES: [number, number][] = [
  [0, 1], [0, 2], [0, 3], [0, 4],
  [5, 1], [5, 2], [5, 3], [5, 4],
  [1, 2], [2, 3], [3, 4], [4, 1],
]

export function VectorLoader({ size = 52 }: { size?: number }) {
  const [angle, setAngle] = useState(0.55)

  useEffect(() => {
    if (prefersReducedMotion()) return
    let rafId = 0
    let last = performance.now()

    const tick = (now: number) => {
      if (!document.hidden) {
        const dt = Math.min(0.05, (now - last) / 1000)
        setAngle((a) => a + dt * 1.35)
      }
      last = now
      rafId = requestAnimationFrame(tick)
    }

    rafId = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafId)
  }, [])

  const cx = 50
  const cy = 50
  const projected = OCTA_VERTS.map((v) => {
    const r = rotateX(rotateY(v, angle), 0.42 + Math.sin(angle * 0.6) * 0.18)
    return project3D(r, cx, cy, 118, 3.0)
  })

  // Orbiting vector node along tilted ellipse
  const orbitVec = rotateX(
    rotateY({ x: Math.cos(angle * 2.1) * 1.22, y: 0, z: Math.sin(angle * 2.1) * 1.22 }, 0.35),
    0.55,
  )
  const orbitPt = project3D(orbitVec, cx, cy, 118, 3.0)

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 100 100"
      className="mx-auto overflow-visible"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id="vecLoaderGlow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#10b981" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#10b981" stopOpacity="0" />
        </radialGradient>
      </defs>

      <circle cx={cx} cy={cy} r="40" fill="url(#vecLoaderGlow)" />
      <ellipse
        cx={cx}
        cy={cy}
        rx="41"
        ry="17"
        fill="none"
        stroke="#38bdf8"
        strokeOpacity="0.35"
        strokeWidth="1.2"
        strokeDasharray="4 4"
        transform="rotate(-18 50 50)"
      />

      {OCTA_EDGES.map(([i, j], idx) => {
        const a = projected[i]
        const b = projected[j]
        const depthAlpha = Math.max(0.25, Math.min(0.95, (a.alpha + b.alpha) * 0.5))
        return (
          <line
            key={idx}
            x1={a.x}
            y1={a.y}
            x2={b.x}
            y2={b.y}
            stroke="#10b981"
            strokeOpacity={depthAlpha}
            strokeWidth={1.3 + depthAlpha * 0.7}
            strokeLinecap="round"
          />
        )
      })}

      {projected.map((p, idx) => (
        <circle
          key={idx}
          cx={p.x}
          cy={p.y}
          r={2.1 * p.scale}
          fill={idx === 0 || idx === 5 ? '#38bdf8' : '#34d399'}
          fillOpacity={p.alpha}
        />
      ))}

      <circle cx={orbitPt.x} cy={orbitPt.y} r="3.4" fill="#38bdf8" fillOpacity={orbitPt.alpha} />
    </svg>
  )
}

export function VectorMiniPulse({ color = '#10b981' }: { color?: string }) {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" className="inline-block shrink-0" aria-hidden="true">
      <circle cx="8" cy="8" r="5" fill="none" stroke={color} strokeWidth="1.5" className="animate-radar-pulse" />
      <circle cx="8" cy="8" r="2.8" fill={color} />
    </svg>
  )
}
