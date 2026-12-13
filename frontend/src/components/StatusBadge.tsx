const COLOR_MAP: Record<string, string> = {
  routed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  accepted: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  active: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  judge: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',

  pending: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  explore: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  fallback: 'bg-orange-500/15 text-orange-300 border-orange-500/30',

  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  flagged: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  suspended: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  expired: 'bg-slate-500/20 text-slate-300 border-slate-500/40',
  duplicate: 'bg-purple-500/15 text-purple-300 border-purple-500/30',
  opted_out: 'bg-slate-500/20 text-slate-300 border-slate-500/40',

  tag: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  vector: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  'tag+vector': 'bg-teal-500/15 text-teal-300 border-teal-500/30',

  offer: 'bg-amber-500/15 text-amber-200 border-amber-500/30',
  announcement: 'bg-blue-500/15 text-blue-200 border-blue-500/30',
  market_update: 'bg-fuchsia-500/15 text-fuchsia-200 border-fuchsia-500/30',
}

export function StatusBadge({ label }: { label: string }) {
  const cls =
    COLOR_MAP[label] || 'bg-slate-700/60 text-slate-200 border-slate-600/60'
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${cls}`}
    >
      {label}
    </span>
  )
}
