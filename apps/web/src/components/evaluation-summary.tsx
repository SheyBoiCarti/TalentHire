import type { components } from '@api-types';

type EvaluationRead = components['schemas']['EvaluationRead'];
type EvaluationMetricsRead = components['schemas']['EvaluationMetricsRead'];

export function MetricValue({
  value,
  className = '',
}: {
  value?: string | number | null;
  className?: string;
}) {
  if (value == null || value === '') {
    return (
      <span className={`text-[#8c988e] ${className}`} title="Unassessed" aria-label="Unassessed">
        -
      </span>
    );
  }
  return <span className={className}>{value}%</span>;
}

export function ReviewFlags({
  metrics,
}: {
  metrics?: EvaluationMetricsRead | null;
}) {
  if (!metrics) {
    return <span className="text-xs text-[#8c988e]">—</span>;
  }
  const flags: { label: string; desc: string }[] = [];
  if (metrics.mandatory_unresolved) {
    flags.push({ label: 'Mandatory unresolved', desc: 'A mandatory criterion could not be verified' });
  }
  if (metrics.coverage_review) {
    flags.push({ label: 'Coverage review', desc: 'Criterion evidence coverage requires review' });
  }

  if (flags.length === 0) {
    return <span className="text-xs text-[#53816e]">Clear</span>;
  }

  return (
    <div className="flex flex-wrap gap-1">
      {flags.map((flag) => (
        <span
          key={flag.label}
          title={flag.desc}
          className="rounded border border-[#e5c9b8] bg-[#fdf4ee] px-1.5 py-0.5 text-xs text-[#9e4b3e]"
        >
          {flag.label}
        </span>
      ))}
    </div>
  );
}

export function EvaluationSummary({
  evaluation,
}: {
  evaluation?: EvaluationRead | null;
}) {
  if (!evaluation) {
    return (
      <div className="text-xs text-[#8c988e]" aria-label="Unassessed">
        Unassessed
      </div>
    );
  }

  const { metrics, as_of_date } = evaluation;

  return (
    <div className="grid grid-cols-3 gap-2 text-xs">
      <div>
        <span className="block text-[#6e7f71]">Assessed</span>
        <MetricValue value={metrics.assessed_match} className="font-semibold text-[#183930]" />
      </div>
      <div>
        <span className="block text-[#6e7f71]">Demonstrated</span>
        <MetricValue value={metrics.demonstrated_match} className="font-semibold text-[#183930]" />
      </div>
      <div>
        <span className="block text-[#6e7f71]">Coverage</span>
        <MetricValue value={metrics.coverage} className="font-semibold text-[#183930]" />
      </div>
      <div className="col-span-3 text-[11px] text-[#8c988e]">
        Evaluated on {as_of_date} (UTC)
      </div>
    </div>
  );
}
