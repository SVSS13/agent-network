import { useAnimatedNumber } from '../hooks/useAnimatedNumber'

interface VectorCosineArcProps {
  similarity: number | null
  threshold?: number
  label?: string
}

/**
 * Pure SVG trigonometric visualization of the angle theta = acos(similarity)
 * between the L2-normalized post vector and candidate agent vector.
 */
export function VectorCosineArc({
  similarity,
  threshold = 0.65,
  label = 'cos(θ)',
}: VectorCosineArcProps) {
  const sim = similarity ?? 0
  const animSim = useAnimatedNumber(sim, 480)
  const clamped = Math.max(0, Math.min(1, animSim))
  const angleRad = Math.acos(clamped)
  const angleDeg = (angleRad * 180) / Math.PI

  const threshRad = Math.acos(Math.max(0, Math.min(1, threshold)))

  const ox = 18
  const oy = 74
  const r = 56

  // Post vector points horizontally right (0 deg); agent vector sits at angleRad above horizontal
  const ax = ox + r * Math.cos(angleRad)
  const ay = oy - r * Math.sin(angleRad)

  const tx = ox + r * Math.cos(threshRad)
  const ty = oy - r * Math.sin(threshRad)

  const arcR = 26
  const arcX = ox + arcR * Math.cos(angleRad)
  const arcY = oy - arcR * Math.sin(angleRad)

  const passesCone = clamped >= threshold

  return (
    <div className="flex items-center gap-3 rounded-lg border border-slate-800 bg-slate-900/80 px-3 py-2">
      <svg width="96" height="86" viewBox="0 0 96 86" aria-hidden="true">
        {/* Quarter circle reference */}
        <path
          d={`M ${ox + r} ${oy} A ${r} ${r} 0 0 0 ${ox} ${oy - r}`}
          fill="none"
          stroke="#334155"
          strokeWidth="1"
          strokeDasharray="3 3"
        />
        {/* Shaded acceptance cone [0 .. acos(threshold)] */}
        <path
          d={`M ${ox} ${oy} L ${ox + r} ${oy} A ${r} ${r} 0 0 0 ${tx.toFixed(1)} ${ty.toFixed(1)} Z`}
          fill="#10b981"
          fillOpacity="0.14"
        />
        {/* Threshold ray */}
        <line
          x1={ox}
          y1={oy}
          x2={tx}
          y2={ty}
          stroke="#fbbf24"
          strokeWidth="1.2"
          strokeDasharray="3 2"
        />
        {/* Post unit vector (horizontal) */}
        <line x1={ox} y1={oy} x2={ox + r} y2={oy} stroke="#38bdf8" strokeWidth="2" strokeLinecap="round" />
        <circle cx={ox + r} cy={oy} r="2.5" fill="#38bdf8" />

        {/* Angle arc */}
        {similarity !== null && (
          <path
            d={`M ${ox + arcR} ${oy} A ${arcR} ${arcR} 0 0 0 ${arcX.toFixed(1)} ${arcY.toFixed(1)}`}
            fill="none"
            stroke={passesCone ? '#34d399' : '#fb7185'}
            strokeWidth="1.4"
          />
        )}

        {/* Agent unit vector */}
        {similarity !== null && (
          <>
            <line
              x1={ox}
              y1={oy}
              x2={ax}
              y2={ay}
              stroke={passesCone ? '#34d399' : '#fb7185'}
              strokeWidth="2.2"
              strokeLinecap="round"
            />
            <circle cx={ax} cy={ay} r="3" fill={passesCone ? '#34d399' : '#fb7185'} />
          </>
        )}
        <circle cx={ox} cy={oy} r="2.2" fill="#e2e8f0" />
      </svg>

      <div className="text-xs font-mono">
        <div className="text-slate-300">{label}</div>
        <div className="text-sm font-semibold text-white">
          {similarity !== null ? similarity.toFixed(3) : '—'}
        </div>
        <div className="text-[11px] text-slate-300">
          {similarity !== null ? `θ = ${angleDeg.toFixed(1)}°` : 'unembedded'}
        </div>
      </div>
    </div>
  )
}
