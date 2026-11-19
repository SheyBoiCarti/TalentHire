'use client';

import type { components } from '@api-types';

type DurationResult = components['schemas']['DurationResult'];

export interface ExperienceBreakdownProps {
  facts: DurationResult;
}

export function ExperienceBreakdown({ facts }: ExperienceBreakdownProps) {
  const upper =
    facts.possible_months === null || facts.possible_months === undefined
      ? 'Unknown'
      : `${facts.possible_months}`;

  const reasons = facts.reasons ?? {};
  const includedIds = facts.included_ids ?? [];
  const excludedIds = facts.excluded_ids ?? [];
  const unresolvedIds = facts.unresolved_ids ?? [];

  return (
    <div className="grid gap-3 rounded border border-[#e5ebe2] bg-[#fbfdfa] p-3 text-xs">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
        <div>
          <dt className="text-[#6e7f71]">Confirmed months</dt>
          <dd className="font-semibold text-[#183930]">{facts.confirmed_months}</dd>
        </div>
        <div>
          <dt className="text-[#6e7f71]">Possible upper months</dt>
          <dd className="font-semibold text-[#183930]">{upper}</dd>
        </div>
        <div>
          <dt className="text-[#6e7f71]">Policy</dt>
          <dd className="font-medium text-[#183930]">{facts.policy}</dd>
        </div>
        <div>
          <dt className="text-[#6e7f71]">As of UTC date</dt>
          <dd className="font-medium text-[#183930]">{facts.as_of_date}</dd>
        </div>
      </dl>

      <p className="text-[11px] text-[#68746a] italic">
        Policy caveat: Calendar month union policy evaluates elapsed calendar months without double-counting overlapping periods. No fractional FTE credit or gap penalties are applied.
      </p>

      {(includedIds.length > 0 || excludedIds.length > 0 || unresolvedIds.length > 0) && (
        <div className="grid gap-2 border-t border-[#e5ebe2] pt-2">
          {includedIds.length > 0 && (
            <div>
              <span className="font-semibold text-[#245346]">Included roles ({includedIds.length}):</span>
              <ul className="list-disc pl-4 text-[#183930]">
                {includedIds.map((id) => (
                  <li key={id}>
                    <span className="font-mono text-[11px]">{id}</span>
                    {reasons[id] ? `: ${reasons[id]}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {excludedIds.length > 0 && (
            <div>
              <span className="font-semibold text-[#9e4b3e]">Excluded roles ({excludedIds.length}):</span>
              <ul className="list-disc pl-4 text-[#68746a]">
                {excludedIds.map((id) => (
                  <li key={id}>
                    <span className="font-mono text-[11px]">{id}</span>
                    {reasons[id] ? `: ${reasons[id]}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {unresolvedIds.length > 0 && (
            <div>
              <span className="font-semibold text-[#8a6d3b]">Unresolved roles ({unresolvedIds.length}):</span>
              <ul className="list-disc pl-4 text-[#8a6d3b]">
                {unresolvedIds.map((id) => (
                  <li key={id}>
                    <span className="font-mono text-[11px]">{id}</span>
                    {reasons[id] ? `: ${reasons[id]}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
