import { useEffect, useMemo, useRef, useState } from 'react'
import type { RoutingCandidateBreakdown } from '../api/types'
import { StatusBadge } from './StatusBadge'
import { VectorCosineArc } from './VectorCosineArc'
import {
  prefersReducedMotion,
  project3D,
  rotateX,
  rotateY,
  slerpArcPoint,
  spherePointForBand,
  type Vec3,
} from './vectorMath'

interface VectorRoutingGlobeProps {
  postId: string
  posterAgentId: string
  decisions: RoutingCandidateBreakdown[]
  threshold: number
  selectedAgentId: string
  onSelectAgent: (agentId: string) => void
}

interface GlobeNode {
  agentId: string
  agentName: string
  decision: string
  stage: string
  rule: string
  simScore: number
  llmScore: number | null
  finalScore: number | null
  matchedInterest: string | null
  band: 'accepted' | 'judged_rejected' | 'pruned'
  basePos: Vec3
}

const POST_POLE_VEC: Vec3 = { x: 0, y: -1, z: 0 }

function buildFullMeridian(longitude: number, steps = 48): Vec3[] {
  const pts: Vec3[] = []
  for (let i = 0; i <= steps; i++) {
    const phi = (i / steps) * Math.PI * 2
    pts.push({
      x: Math.sin(phi) * Math.cos(longitude),
      y: -Math.cos(phi),
      z: Math.sin(phi) * Math.sin(longitude),
    })
  }
  return pts
}

function buildLatitudeCircle(polarAngle: number, steps = 56): Vec3[] {
  const pts: Vec3[] = []
  const r = Math.sin(polarAngle)
  const y = -Math.cos(polarAngle)
  for (let i = 0; i <= steps; i++) {
    const theta = (i / steps) * Math.PI * 2
    pts.push({ x: r * Math.cos(theta), y, z: r * Math.sin(theta) })
  }
  return pts
}

// 6 full great-circle meridians (every 30°) + 5 latitudes (including acceptance crown & equator)
const MERIDIANS = [0, 1, 2, 3, 4, 5].map((k) => buildFullMeridian((k * Math.PI) / 6))
const LATITUDES: { pts: Vec3[]; kind: 'crown' | 'equator' | 'minor' }[] = [
  { pts: buildLatitudeCircle(0.55), kind: 'minor' },
  { pts: buildLatitudeCircle(1.06), kind: 'crown' },
  { pts: buildLatitudeCircle(Math.PI / 2), kind: 'equator' },
  { pts: buildLatitudeCircle(2.08), kind: 'minor' },
  { pts: buildLatitudeCircle(2.58), kind: 'minor' },
]

function splitFrontBackPaths(
  pts: Vec3[],
  transform: (v: Vec3) => { x: number; y: number; z: number },
): { front: string; back: string } {
  const projected = pts.map(transform)
  const frontSegs: string[] = []
  const backSegs: string[] = []

  for (let i = 0; i < projected.length - 1; i++) {
    const a = projected[i]
    const b = projected[i + 1]
    const seg = `M${a.x.toFixed(1)},${a.y.toFixed(1)}L${b.x.toFixed(1)},${b.y.toFixed(1)}`
    if ((a.z + b.z) * 0.5 >= 0) {
      frontSegs.push(seg)
    } else {
      backSegs.push(seg)
    }
  }
  return { front: frontSegs.join(' '), back: backSegs.join(' ') }
}

export function VectorRoutingGlobe({
  postId,
  posterAgentId,
  decisions,
  threshold,
  selectedAgentId,
  onSelectAgent,
}: VectorRoutingGlobeProps) {
  const [rotY, setRotY] = useState(0.55)
  const [rotX, setRotX] = useState(0.32)
  const [pulsePhase, setPulsePhase] = useState(0)
  const [paused, setPaused] = useState(false)
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const dragRef = useRef<{ active: boolean; x: number; y: number }>({ active: false, x: 0, y: 0 })

  const nodes = useMemo<GlobeNode[]>(() => {
    const seen = new Set<string>()
    const raw: Omit<GlobeNode, 'basePos'>[] = []

    for (const d of decisions) {
      if (!d.agent_id || seen.has(d.agent_id) || d.agent_id === posterAgentId) continue
      seen.add(d.agent_id)
      const isAcc = ['accepted', 'fallback', 'explore'].includes(d.decision)
      const isPruned =
        d.rule === 'outside_ann_top_k' ||
        d.rule === 'below_similarity_floor' ||
        d.stage === 'retrieve'
      const band: GlobeNode['band'] = isAcc
        ? 'accepted'
        : isPruned
          ? 'pruned'
          : 'judged_rejected'

      raw.push({
        agentId: d.agent_id,
        agentName: d.agent_name || d.agent_id,
        decision: d.decision,
        stage: d.stage,
        rule: d.rule,
        simScore: d.sim_score ?? 0.35,
        llmScore: d.llm_score,
        finalScore: d.final_score,
        matchedInterest: d.matched_interest,
        band,
      })
    }

    const byBand: Record<GlobeNode['band'], Omit<GlobeNode, 'basePos'>[]> = {
      accepted: [],
      judged_rejected: [],
      pruned: [],
    }
    for (const item of raw) byBand[item.band].push(item)

    const result: GlobeNode[] = []
    let globalIdx = 0
    for (const band of ['accepted', 'judged_rejected', 'pruned'] as const) {
      const group = byBand[band].sort((a, b) => b.simScore - a.simScore)
      const denom = Math.max(1, group.length - 1)
      group.forEach((item, i) => {
        result.push({
          ...item,
          basePos: spherePointForBand(band, group.length === 1 ? 0.3 : i / denom, globalIdx++),
        })
      })
    }
    return result
  }, [decisions, posterAgentId])

  useEffect(() => {
    if (prefersReducedMotion() || paused) return
    let rafId = 0
    let last = performance.now()

    const tick = (now: number) => {
      if (!document.hidden && !dragRef.current.active) {
        const dt = Math.min(0.05, (now - last) / 1000)
        setRotY((r) => r + dt * 0.22)
        setPulsePhase((p) => (p + dt * 0.48) % 1)
      }
      last = now
      rafId = requestAnimationFrame(tick)
    }

    rafId = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafId)
  }, [paused])

  // Generous 520x350 viewport where the sphere fills ~80% of vertical height crisply
  const cx = 260
  const cy = 176
  const fov = 345
  const viewerDist = 3.35
  const unitPx = 114
  // Apparent silhouette radius of unit sphere under perspective projection: R_app = unitPx * (fov/90) / sqrt(d^2 - 1)
  const rimRadius = (unitPx * (fov / 90)) / Math.sqrt(viewerDist * viewerDist - 1)

  const transform = (v: Vec3) =>
    project3D(rotateX(rotateY(v, rotY), rotX), cx, cy, fov, viewerDist, unitPx)

  const postPole = transform(POST_POLE_VEC)

  const projectedNodes = nodes
    .map((n) => ({ ...n, p: transform(n.basePos) }))
    .sort((a, b) => a.p.z - b.p.z)

  const acceptedNodes = projectedNodes.filter((n) => n.band === 'accepted')
  const activeNode =
    projectedNodes.find((n) => n.agentId === (hoveredId || selectedAgentId)) ||
    acceptedNodes[0] ||
    projectedNodes[projectedNodes.length - 1]

  const onPointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    dragRef.current = { active: true, x: e.clientX, y: e.clientY }
    e.currentTarget.setPointerCapture(e.pointerId)
  }

  const onPointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!dragRef.current.active) return
    const dx = e.clientX - dragRef.current.x
    const dy = e.clientY - dragRef.current.y
    dragRef.current.x = e.clientX
    dragRef.current.y = e.clientY
    setRotY((r) => r + dx * 0.0075)
    setRotX((r) => Math.max(-0.85, Math.min(0.85, r + dy * 0.0075)))
  }

  const onPointerUp = (e: React.PointerEvent<SVGSVGElement>) => {
    dragRef.current.active = false
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId)
    }
  }

  // Build geodesic 3D arc path from post pole to target agent on unit sphere
  const geodesicPath = (targetVec: Vec3, steps = 18) => {
    const segs: string[] = []
    for (let i = 0; i <= steps; i++) {
      const pt = transform(slerpArcPoint(POST_POLE_VEC, targetVec, i / steps, 0.09))
      segs.push(`${i === 0 ? 'M' : 'L'}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`)
    }
    return segs.join(' ')
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-200">
            3D Embedding Hypersphere Projection ({postId})
          </h3>
          <p className="text-xs text-slate-300">
            Unit hypersphere (768d → 3D). Upper crown = notified partners · Equator = judged rejected · South = pruned ANN. Drag to orbit.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-200">
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-sky-400" /> Post
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" /> Notified ({acceptedNodes.length})
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-400" /> Judged Rejected
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-slate-500" /> Pruned ANN
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-12">
        {/* Large Centered 3D Globe */}
        <div className="relative overflow-hidden rounded-xl border border-slate-800/80 bg-slate-950 lg:col-span-7">
          <svg
            viewBox="0 0 520 350"
            className="h-72 w-full cursor-grab select-none active:cursor-grabbing sm:h-80"
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            role="img"
            aria-label="3D embedding hypersphere projection of agent relevance routing"
          >
            <defs>
              <radialGradient id="globeCoreGlow" cx="46%" cy="36%" r="58%">
                <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.16" />
                <stop offset="48%" stopColor="#10b981" stopOpacity="0.08" />
                <stop offset="100%" stopColor="#020617" stopOpacity="0.0" />
              </radialGradient>
              <radialGradient id="globeRim" cx="50%" cy="50%" r="50%">
                <stop offset="82%" stopColor="#0f172a" stopOpacity="0" />
                <stop offset="96%" stopColor="#38bdf8" stopOpacity="0.18" />
                <stop offset="100%" stopColor="#10b981" stopOpacity="0.32" />
              </radialGradient>
              <filter id="globeGlow" x="-45%" y="-45%" width="190%" height="190%">
                <feGaussianBlur stdDeviation="3" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {/* Subtle outer orbital compass ring for visual balance */}
            <circle
              cx={cx}
              cy={cy}
              r={rimRadius + 16}
              fill="none"
              stroke="#1e293b"
              strokeWidth="1"
              strokeDasharray="2 6"
            />

            {/* Sphere body gradient + luminous silhouette rim */}
            <circle cx={cx} cy={cy} r={rimRadius} fill="url(#globeCoreGlow)" />
            <circle
              cx={cx}
              cy={cy}
              r={rimRadius}
              fill="url(#globeRim)"
              stroke="#334155"
              strokeOpacity="0.7"
              strokeWidth="1.2"
            />

            {/* Back-hemisphere wireframe (subtle depth cue) */}
            {MERIDIANS.map((pts, i) => {
              const { back } = splitFrontBackPaths(pts, transform)
              return (
                <path
                  key={`mb-${i}`}
                  d={back}
                  fill="none"
                  stroke="#334155"
                  strokeOpacity="0.22"
                  strokeWidth="0.8"
                  strokeDasharray="3 4"
                />
              )
            })}
            {LATITUDES.map((lat, i) => {
              const { back } = splitFrontBackPaths(lat.pts, transform)
              return (
                <path
                  key={`lb-${i}`}
                  d={back}
                  fill="none"
                  stroke={lat.kind === 'crown' ? '#10b981' : '#334155'}
                  strokeOpacity={lat.kind === 'crown' ? '0.22' : '0.18'}
                  strokeWidth="0.8"
                  strokeDasharray="3 4"
                />
              )
            })}

            {/* Front-hemisphere wireframe (crisp solid curves) */}
            {MERIDIANS.map((pts, i) => {
              const { front } = splitFrontBackPaths(pts, transform)
              return (
                <path
                  key={`mf-${i}`}
                  d={front}
                  fill="none"
                  stroke="#475569"
                  strokeOpacity="0.45"
                  strokeWidth="0.95"
                />
              )
            })}
            {LATITUDES.map((lat, i) => {
              const { front } = splitFrontBackPaths(lat.pts, transform)
              return (
                <path
                  key={`lf-${i}`}
                  d={front}
                  fill="none"
                  stroke={
                    lat.kind === 'crown'
                      ? '#10b981'
                      : lat.kind === 'equator'
                        ? '#38bdf8'
                        : '#475569'
                  }
                  strokeOpacity={lat.kind === 'crown' ? '0.6' : lat.kind === 'equator' ? '0.35' : '0.35'}
                  strokeDasharray={lat.kind === 'crown' ? '5 4' : undefined}
                  strokeWidth={lat.kind === 'crown' ? '1.3' : '0.9'}
                />
              )
            })}

            {/* True 3D Geodesic SLERP Signal Arcs from Post Pole -> Accepted Agents */}
            {acceptedNodes.map((n, idx) => {
              const t = (pulsePhase + idx * 0.16) % 1
              const pulsePt = transform(slerpArcPoint(POST_POLE_VEC, n.basePos, t, 0.09))
              const isFront = n.p.z >= -0.15
              return (
                <g key={`arc-${n.agentId}`}>
                  <path
                    d={geodesicPath(n.basePos)}
                    fill="none"
                    stroke="#10b981"
                    strokeOpacity={isFront ? 0.62 : 0.22}
                    strokeWidth={isFront ? 1.6 : 1.0}
                  />
                  <circle
                    cx={pulsePt.x}
                    cy={pulsePt.y}
                    r={isFront ? 3.1 : 2.0}
                    fill="#6ee7b7"
                    fillOpacity={Math.max(0.35, pulsePt.alpha)}
                    filter="url(#globeGlow)"
                  />
                </g>
              )
            })}

            {/* Depth-sorted Agent Nodes (painter's algorithm) */}
            {projectedNodes.map((n) => {
              const isAccepted = n.band === 'accepted'
              const isPruned = n.band === 'pruned'
              const isSelected = n.agentId === selectedAgentId || n.agentId === hoveredId
              const fill = isAccepted ? '#10b981' : isPruned ? '#64748b' : '#fb7185'
              const baseR = isAccepted ? 5.2 : isPruned ? 2.8 : 3.6
              const r = baseR * Math.max(0.72, Math.min(1.22, n.p.scale * 0.86))

              // Radial outward label offset so labels fan cleanly away from sphere center
              const dx = n.p.x - cx
              const dy = n.p.y - cy
              const dist = Math.hypot(dx, dy) || 1
              const labelX = n.p.x + (dx / dist) * (r + 12)
              const labelY = n.p.y + (dy / dist) * (r + 8)
              const anchor = dx >= 0 ? 'start' : 'end'
              const showLabel = isSelected || (isAccepted && n.p.z > 0.12)

              return (
                <g
                  key={n.agentId}
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredId(n.agentId)}
                  onMouseLeave={() => setHoveredId(null)}
                  onClick={() => onSelectAgent(n.agentId)}
                >
                  {isSelected && (
                    <circle
                      cx={n.p.x}
                      cy={n.p.y}
                      r={r + 5.5}
                      fill="none"
                      stroke="#fbbf24"
                      strokeWidth="1.8"
                    />
                  )}
                  <circle
                    cx={n.p.x}
                    cy={n.p.y}
                    r={r}
                    fill={fill}
                    fillOpacity={isSelected ? 1 : n.p.alpha}
                    filter={isAccepted || isSelected ? 'url(#globeGlow)' : undefined}
                  />
                  {showLabel && (
                    <g pointerEvents="none">
                      <line
                        x1={n.p.x}
                        y1={n.p.y}
                        x2={labelX}
                        y2={labelY}
                        stroke={isSelected ? '#fbbf24' : '#34d399'}
                        strokeOpacity="0.65"
                        strokeWidth="0.9"
                      />
                      <text
                        x={labelX + (dx >= 0 ? 3 : -3)}
                        y={labelY + 3.5}
                        textAnchor={anchor}
                        fill={isSelected ? '#fde68a' : '#f1f5f9'}
                        fontSize="11"
                        fontWeight={isSelected ? '700' : '500'}
                        fontFamily="ui-monospace, monospace"
                      >
                        {n.agentId}
                      </text>
                    </g>
                  )}
                </g>
              )
            })}

            {/* Post North Pole Anchor */}
            <g>
              <circle
                cx={postPole.x}
                cy={postPole.y}
                r="13"
                fill="none"
                stroke="#38bdf8"
                strokeOpacity="0.6"
                strokeWidth="1.4"
                className="animate-radar-pulse"
              />
              <circle
                cx={postPole.x}
                cy={postPole.y}
                r="6.8"
                fill="#38bdf8"
                filter="url(#globeGlow)"
              />
              <text
                x={postPole.x + 12}
                y={postPole.y + 4}
                fill="#e0f2fe"
                fontSize="11.5"
                fontWeight="700"
                fontFamily="ui-monospace, monospace"
              >
                POST ({posterAgentId})
              </text>
            </g>
          </svg>

          {/* Compact Corner Controls */}
          <div className="absolute bottom-2.5 left-3 flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setPaused((p) => !p)}
              className="rounded-md border border-slate-700 bg-slate-900/90 px-2 py-1 text-[11px] font-medium text-slate-200 hover:border-slate-500 hover:text-white"
            >
              {paused ? 'Resume Orbit' : 'Pause'}
            </button>
            <button
              type="button"
              onClick={() => {
                setRotY(0.55)
                setRotX(0.32)
              }}
              className="rounded-md border border-slate-700 bg-slate-900/90 px-2 py-1 text-[11px] font-medium text-slate-200 hover:border-slate-500 hover:text-white"
            >
              Reset View
            </button>
          </div>
        </div>

        {/* Right Panel: Selected Vector Node Telemetry + Quick-Jump Chips */}
        <div className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/90 p-4 text-xs lg:col-span-5">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-300">
                Selected Vector Node
              </span>
              {activeNode && <StatusBadge label={activeNode.decision} />}
            </div>

            {activeNode ? (
              <>
                <div>
                  <div className="text-sm font-semibold text-white">
                    {activeNode.agentName}{' '}
                    <span className="font-mono text-xs font-normal text-slate-300">
                      @{activeNode.agentId}
                    </span>
                  </div>
                  <div className="mt-1 font-mono text-xs text-amber-200">
                    stage: {activeNode.stage} · rule: {activeNode.rule}
                  </div>
                </div>

                <VectorCosineArc
                  similarity={activeNode.simScore}
                  threshold={threshold}
                  label="cos(p, a)"
                />

                <div className="grid grid-cols-3 gap-2 font-mono">
                  <div className="rounded-lg bg-slate-950/90 p-2.5">
                    <div className="text-[10px] text-slate-300">Cosine Sim</div>
                    <div className="mt-0.5 text-sm font-semibold text-cyan-300">
                      {activeNode.simScore.toFixed(3)}
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-950/90 p-2.5">
                    <div className="text-[10px] text-slate-300">LLM Score</div>
                    <div className="mt-0.5 text-sm font-semibold text-indigo-300">
                      {activeNode.llmScore !== null ? activeNode.llmScore.toFixed(2) : '—'}
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-950/90 p-2.5">
                    <div className="text-[10px] text-slate-300">Final</div>
                    <div className="mt-0.5 text-sm font-semibold text-emerald-300">
                      {activeNode.finalScore !== null ? activeNode.finalScore.toFixed(3) : '—'}
                    </div>
                  </div>
                </div>

                {activeNode.matchedInterest && (
                  <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
                    Matched: “{activeNode.matchedInterest}”
                  </div>
                )}
              </>
            ) : (
              <p className="text-slate-300">
                Click any node on the 3D sphere to inspect its vector angle, similarity, and routing rule.
              </p>
            )}
          </div>

          {/* Quick-Select Chips for Notified + Example Rejected Agent */}
          <div className="border-t border-slate-800 pt-3">
            <div className="mb-1.5 text-[11px] font-medium text-slate-300">
              Quick-focus on sphere:
            </div>
            <div className="flex flex-wrap gap-1.5">
              {[...acceptedNodes]
                .sort((a, b) => (b.finalScore ?? 0) - (a.finalScore ?? 0))
                .slice(0, 8)
                .map((n) => (
                <button
                  key={n.agentId}
                  type="button"
                  onClick={() => onSelectAgent(n.agentId)}
                  className={`rounded-md px-2 py-0.5 font-mono text-[11px] transition ${
                    n.agentId === activeNode?.agentId
                      ? 'bg-emerald-500/25 text-emerald-200 ring-1 ring-emerald-400/60'
                      : 'bg-slate-800 text-slate-200 hover:bg-slate-700'
                  }`}
                >
                  {n.agentId}
                </button>
              ))}
              {nodes.some((n) => n.agentId === 'bajaj_auto') && (
                <button
                  type="button"
                  onClick={() => onSelectAgent('bajaj_auto')}
                  className={`rounded-md px-2 py-0.5 font-mono text-[11px] transition ${
                    activeNode?.agentId === 'bajaj_auto'
                      ? 'bg-rose-500/25 text-rose-200 ring-1 ring-rose-400/60'
                      : 'bg-slate-800 text-rose-300 hover:bg-slate-700'
                  }`}
                >
                  bajaj_auto (rej)
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
