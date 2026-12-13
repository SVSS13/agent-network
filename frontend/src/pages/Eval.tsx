import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ErrorState, LoadingState } from '../components/StateBox'
import { VectorCosineArc } from '../components/VectorCosineArc'
import { useEvalLatest, useHeldoutEval } from '../hooks/useMetrics'

function wilson95(k: number, n: number): [number, number] {
  if (n <= 0) return [0, 0]
  const z = 1.96
  const p = k / n
  const denom = 1 + (z * z) / n
  const center = p + (z * z) / (2 * n)
  const half = z * Math.sqrt((p * (1 - p) + (z * z) / (4 * n)) / n)
  return [Math.max(0, (center - half) / denom), Math.min(1, (center + half) / denom)]
}

function computeMcc(tp: number, fp: number, tn: number, fn: number): number {
  const denom = Math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
  return denom > 0 ? (tp * tn - fp * fn) / denom : 0
}

export function Eval() {
  const { data: report, isLoading, error } = useEvalLatest()
  const { data: heldout } = useHeldoutEval()

  if (isLoading) return <LoadingState label="Loading latest evaluation report..." />
  if (error) return <ErrorState error={error} />
  if (!report) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-300">
        No evaluation report available yet. Run <code className="text-emerald-300">make eval</code> first.
      </div>
    )
  }

  const embBest = report.comparison.embeddings_only_best
  const judgeBest = report.comparison.embeddings_plus_judge_best
  const totalPairs = report.dataset.pairs || 1
  const reviewedCount = report.dataset.human_reviewed ?? 0
  const allReviewed = Boolean(
    report.dataset.all_reviewed && reviewedCount === report.dataset.pairs && report.dataset.pairs > 0,
  )
  const labelStatus = allReviewed ? 'hand-labeled' : 'draft labels'
  const embMcc = computeMcc(embBest.tp, embBest.fp, embBest.tn, embBest.fn)
  const judgeMcc = computeMcc(judgeBest.tp, judgeBest.fp, judgeBest.tn, judgeBest.fn)
  const judgePrecCi = wilson95(judgeBest.tp, judgeBest.tp + judgeBest.fp)
  const judgeRecCi = wilson95(judgeBest.tp, judgeBest.tp + judgeBest.fn)

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-white">Offline Evaluation</h2>
        <p className="text-sm text-slate-300">
          {report.dataset.pairs} pairs across {report.dataset.posts} posts ({labelStatus}:{' '}
          {reviewedCount} of {report.dataset.pairs} human-reviewed · {report.dataset.positives}{' '}
          positive / {report.dataset.negatives} negative) · Model:{' '}
          <code className="text-emerald-300">{report.config.models_seen.join(', ')}</code> ·
          Prompt: <code className="text-emerald-300">{report.config.prompt_version}</code>
        </p>
      </div>

      <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-100">
        <div className="font-semibold text-amber-200">
          Evaluation Scope &amp; Split Caveat
        </div>
        <p className="mt-1 leading-relaxed text-amber-100/95">
          Measured on <strong>{report.dataset.pairs} pairs across {report.dataset.posts} posts</strong>{' '}
          (<code>{report.dataset.eval_csv}</code>) —{' '}
          <strong>
            {reviewedCount} of {report.dataset.pairs} labels human-reviewed ({labelStatus})
          </strong>
          . The chosen threshold (
          <code className="font-semibold text-amber-200">t = {report.recommended_threshold.toFixed(2)}</code>)
          was tuned on this <strong>same dataset</strong> (in-sample).
          {!allReviewed && (
            <>
              {' '}
              Run <code className="text-amber-200">make review-labels</code> to review labels
              before treating these numbers as hand-labeled.
            </>
          )}
        </p>
      </div>

      {/* Headline Comparison Cards */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-300">
            Baseline: Embeddings-Only (t={embBest.threshold.toFixed(2)})
          </div>
          <div className="mt-2 flex items-baseline gap-4 font-mono">
            <div>
              <div className="text-2xl font-bold text-slate-100">{embBest.f1.toFixed(3)}</div>
              <div className="text-xs text-slate-300">F1</div>
            </div>
            <div className="text-xs text-slate-200">
              P={embBest.precision.toFixed(3)} · R={embBest.recall.toFixed(3)}
            </div>
          </div>
          <div className="mt-2 font-mono text-xs text-slate-300">
            TP={embBest.tp} · FP={embBest.fp} · TN={embBest.tn} · FN={embBest.fn} · MCC={embMcc.toFixed(3)}
          </div>
        </div>

        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-5">
          <div className="text-xs font-medium uppercase tracking-wide text-emerald-200">
            Embeddings + LLM Judge (t={report.recommended_threshold.toFixed(2)})
          </div>
          <div className="mt-2 flex items-baseline gap-4 font-mono">
            <div>
              <div className="text-2xl font-bold text-emerald-300">{judgeBest.f1.toFixed(3)}</div>
              <div className="text-xs text-emerald-200">
                F1 (+{report.comparison.delta_f1.toFixed(3)})
              </div>
            </div>
            <div className="text-xs text-emerald-100">
              P={judgeBest.precision.toFixed(3)} · R={judgeBest.recall.toFixed(3)} · MCC={judgeMcc.toFixed(3)}
            </div>
          </div>
          <div className="mt-2 font-mono text-xs text-emerald-200">
            TP={judgeBest.tp} · FP={judgeBest.fp} · TN={judgeBest.tn} · FN={judgeBest.fn} · Injection FPs:{' '}
            {report.operational.injection_false_positives}
          </div>
          <div className="mt-1 font-mono text-[11px] text-emerald-200/90">
            95% Wilson CI · P [{judgePrecCi[0].toFixed(2)}, {judgePrecCi[1].toFixed(2)}] · R [{judgeRecCi[0].toFixed(2)}, {judgeRecCi[1].toFixed(2)}]
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-300">
            Operational Cost &amp; Latency
          </div>
          <div className="mt-2 space-y-1 font-mono text-xs text-slate-100">
            <div>Shadow cost / post: ${report.operational.avg_cost_per_post_usd.toFixed(6)}</div>
            <div>
              p50 / p95 latency: {report.operational.p50_latency_ms.toFixed(0)}ms /{' '}
              {report.operational.p95_latency_ms.toFixed(0)}ms
            </div>
            <div className="text-slate-300">
              Tokens/post: {report.operational.avg_prompt_tokens_per_post.toFixed(0)} in /{' '}
              {report.operational.avg_output_tokens_per_post.toFixed(0)} out /{' '}
              {report.operational.avg_thoughts_tokens_per_post.toFixed(0)} think
            </div>
            <div className="pt-1 font-sans text-[11px] text-slate-300">
              Mean shadow judge cost across {report.dataset.posts} eval posts (
              {(report.dataset.pairs / Math.max(1, report.dataset.posts)).toFixed(0)} labeled
              candidates/post; same unit prices as Metrics, which routes ~20–25 retrieved candidates).
            </div>
          </div>
        </div>
      </div>

      {/* Separate Held-Out Card (Frozen Pipeline, Never Used for Tuning) */}
      <section className="rounded-xl border border-sky-500/40 bg-sky-950/20 p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-sky-200">
              Held-out (not used for tuning)
            </h3>
            <p className="text-xs text-slate-300">
              Frozen pipeline evaluated on unseen blind-labeled posts, kept separate from in-sample numbers above.
            </p>
          </div>
          {heldout?.available && heldout.report && (
            <div className="font-mono text-xs text-slate-300">
              commit {heldout.report.git_commit.slice(0, 10)} · model:{' '}
              {heldout.report.config.models_seen.join(', ') || 'none'} · prompt:{' '}
              {heldout.report.config.prompt_version} · t={heldout.report.config.threshold.toFixed(2)}
            </div>
          )}
        </div>

        {!heldout?.available || !heldout.report ? (
          <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-xs text-slate-300">
            <span className="font-semibold text-slate-100">not run yet</span> — create blind-labeled
            unseen posts with <code className="text-sky-300">make heldout</code>, then run the
            frozen pipeline with <code className="text-sky-300">make eval-heldout</code>.
          </div>
        ) : (
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5 font-mono">
              <div className="text-[11px] uppercase text-slate-300">Frozen Pipeline Score</div>
              <div className="mt-1 flex items-baseline gap-3">
                <span className="text-xl font-bold text-sky-300">
                  {heldout.report.metrics.f1.toFixed(3)}
                </span>
                <span className="text-xs text-slate-200">
                  F1 · P={heldout.report.metrics.precision.toFixed(3)} · R=
                  {heldout.report.metrics.recall.toFixed(3)} · MCC=
                  {heldout.report.metrics.mcc.toFixed(3)}
                </span>
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5 font-mono text-xs">
              <div className="text-[11px] uppercase text-slate-300">Confusion Counts</div>
              <div className="mt-1.5 text-slate-100">
                TP={heldout.report.metrics.tp} · FP={heldout.report.metrics.fp} · TN=
                {heldout.report.metrics.tn} · FN={heldout.report.metrics.fn}
              </div>
              <div className="mt-0.5 text-slate-300">
                {heldout.report.dataset.posts} unseen posts · {heldout.report.dataset.pairs} pairs
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5 font-mono text-xs">
              <div className="text-[11px] uppercase text-slate-300">Held-Out Cost &amp; Latency</div>
              <div className="mt-1.5 text-slate-100">
                ${heldout.report.operational.avg_cost_per_post_usd.toFixed(6)}/post
              </div>
              <div className="mt-0.5 text-slate-300">
                p50 {heldout.report.operational.p50_latency_ms.toFixed(0)}ms · p95{' '}
                {heldout.report.operational.p95_latency_ms.toFixed(0)}ms
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Confusion Matrix Card */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">
              Confusion Matrix — Embeddings + Judge at t = {report.recommended_threshold.toFixed(2)}
            </h3>
            <p className="text-xs text-slate-300">
              Accuracy: {(((judgeBest.tp + judgeBest.tn) / totalPairs) * 100).toFixed(1)}% ({judgeBest.tp + judgeBest.tn}/{report.dataset.pairs} pairs) ·
              Baseline Embeddings-Only had {embBest.fp} FP / {embBest.fn} FN at t={embBest.threshold.toFixed(2)}.
            </p>
          </div>
          <VectorCosineArc
            similarity={embBest.threshold}
            threshold={embBest.threshold}
            label="Embed Cone"
          />
        </div>

        <div className="mt-4 overflow-x-auto">
          <div className="grid min-w-[460px] grid-cols-3 gap-2 text-center text-xs">
            <div />
            <div className="rounded-lg bg-slate-950/70 py-2 font-semibold text-slate-200">
              Predicted Relevant
            </div>
            <div className="rounded-lg bg-slate-950/70 py-2 font-semibold text-slate-200">
              Predicted Not Relevant
            </div>

            <div className="flex items-center justify-end rounded-lg bg-slate-950/70 px-3 font-semibold text-slate-200">
              Actual Relevant ({judgeBest.tp + judgeBest.fn})
            </div>
            <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 p-4">
              <div className="font-mono text-2xl font-bold text-emerald-300">{judgeBest.tp}</div>
              <div className="mt-0.5 text-xs font-medium text-emerald-200">
                True Positive ({((judgeBest.tp / totalPairs) * 100).toFixed(1)}%)
              </div>
            </div>
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/15 p-4">
              <div className="font-mono text-2xl font-bold text-amber-300">{judgeBest.fn}</div>
              <div className="mt-0.5 text-xs font-medium text-amber-200">
                False Negative ({((judgeBest.fn / totalPairs) * 100).toFixed(1)}%)
              </div>
            </div>

            <div className="flex items-center justify-end rounded-lg bg-slate-950/70 px-3 font-semibold text-slate-200">
              Actual Not Relevant ({judgeBest.fp + judgeBest.tn})
            </div>
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4">
              <div className="font-mono text-2xl font-bold text-rose-300">{judgeBest.fp}</div>
              <div className="mt-0.5 text-xs font-medium text-rose-200">
                False Positive ({((judgeBest.fp / totalPairs) * 100).toFixed(1)}%)
              </div>
            </div>
            <div className="rounded-lg border border-sky-500/40 bg-sky-500/15 p-4">
              <div className="font-mono text-2xl font-bold text-sky-300">{judgeBest.tn}</div>
              <div className="mt-0.5 text-xs font-medium text-sky-200">
                True Negative ({((judgeBest.tn / totalPairs) * 100).toFixed(1)}%)
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Threshold Sweep Charts with Vertical Threshold ReferenceLine */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <h3 className="mb-4 text-sm font-semibold text-white">
            Embeddings + Judge: Precision / Recall / F1 by Threshold
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={report.embeddings_plus_judge_sweep}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="threshold" stroke="#cbd5e1" fontSize={11} />
                <YAxis stroke="#cbd5e1" fontSize={11} domain={[0, 1]} />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155' }} />
                <Legend />
                <ReferenceLine
                  x={report.recommended_threshold}
                  stroke="#fbbf24"
                  strokeDasharray="4 4"
                  strokeWidth={2}
                  label={{
                    value: `chosen t=${report.recommended_threshold.toFixed(2)}`,
                    position: 'top',
                    fill: '#fde68a',
                    fontSize: 11,
                  }}
                />
                <Line type="monotone" dataKey="precision" stroke="#10b981" strokeWidth={2} />
                <Line type="monotone" dataKey="recall" stroke="#38bdf8" strokeWidth={2} />
                <Line type="monotone" dataKey="f1" stroke="#f59e0b" strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5">
          <h3 className="mb-4 text-sm font-semibold text-white">
            Baseline Embeddings-Only: Precision / Recall / F1 by Threshold
          </h3>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={report.embeddings_only_sweep}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="threshold" stroke="#cbd5e1" fontSize={11} />
                <YAxis stroke="#cbd5e1" fontSize={11} domain={[0, 1]} />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155' }} />
                <Legend />
                <ReferenceLine
                  x={embBest.threshold}
                  stroke="#fbbf24"
                  strokeDasharray="4 4"
                  strokeWidth={2}
                  label={{
                    value: `best t=${embBest.threshold.toFixed(2)}`,
                    position: 'top',
                    fill: '#fde68a',
                    fontSize: 11,
                  }}
                />
                <Line type="monotone" dataKey="precision" stroke="#10b981" strokeWidth={2} />
                <Line type="monotone" dataKey="recall" stroke="#38bdf8" strokeWidth={2} />
                <Line type="monotone" dataKey="f1" stroke="#f59e0b" strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Error Analysis */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5 space-y-3">
          <h3 className="text-sm font-semibold text-rose-300">
            False Positives at t={report.error_analysis.threshold.toFixed(2)} (
            {report.error_analysis.false_positives.length})
          </h3>
          {report.error_analysis.false_positives.length === 0 ? (
            <p className="text-xs text-slate-300">Zero false positives at this threshold.</p>
          ) : (
            report.error_analysis.false_positives.map((fp, idx) => (
              <div key={idx} className="rounded-lg bg-slate-950/80 p-3 text-xs space-y-1">
                <div className="font-mono text-rose-300">
                  {fp.post_id} → {fp.agent_id} (final={fp.final_score.toFixed(3)}, llm={fp.llm_score}, sim={fp.sim_score})
                </div>
                <div className="text-slate-200">Judge: {fp.reason}</div>
                <div className="text-slate-300">Expected why: {fp.expected_why}</div>
              </div>
            ))
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-5 space-y-3">
          <h3 className="text-sm font-semibold text-amber-300">
            False Negatives at t={report.error_analysis.threshold.toFixed(2)} (
            {report.error_analysis.false_negatives.length})
          </h3>
          {report.error_analysis.false_negatives.length === 0 ? (
            <p className="text-xs text-slate-300">Zero false negatives at this threshold.</p>
          ) : (
            report.error_analysis.false_negatives.map((fn, idx) => (
              <div key={idx} className="rounded-lg bg-slate-950/80 p-3 text-xs space-y-1">
                <div className="font-mono text-amber-300">
                  {fn.post_id} → {fn.agent_id} (final={fn.final_score.toFixed(3)}, llm={fn.llm_score}, sim={fn.sim_score})
                </div>
                <div className="text-slate-200">Judge: {fn.reason}</div>
                <div className="text-slate-300">Expected why: {fn.expected_why}</div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
