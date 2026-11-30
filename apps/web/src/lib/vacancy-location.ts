export type VacancyTab = 'overview' | 'criteria' | 'applicants' | 'shortlist';
export type ApplicantFilter = 'all' | 'no_cv' | 'needs_file' | 'extraction_failed';

export type VacancyLocation = {
  tab: VacancyTab;
  filter?: ApplicantFilter;
  applicationId?: string;
};

const VALID_TABS = new Set<VacancyTab>(['overview', 'criteria', 'applicants', 'shortlist']);
const VALID_FILTERS = new Set<ApplicantFilter>(['all', 'no_cv', 'needs_file', 'extraction_failed']);
const CANONICAL_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function parseUuid(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  const trimmed = value.trim();
  if (!CANONICAL_UUID_RE.test(trimmed)) return undefined;
  return trimmed.toLowerCase();
}

export function readVacancyLocation(
  params: Pick<URLSearchParams, 'get'>,
): VacancyLocation {
  const rawTab = params.get('tab');
  const applicationId = parseUuid(params.get('application'));
  const tab: VacancyTab = rawTab && VALID_TABS.has(rawTab as VacancyTab)
    ? (rawTab as VacancyTab)
    : applicationId
      ? 'applicants'
      : 'overview';

  if (tab === 'shortlist') {
    return {
      tab,
      ...(applicationId ? { applicationId } : {}),
    };
  }

  if (tab !== 'applicants') {
    return { tab };
  }

  const rawFilter = params.get('filter');
  const filter: ApplicantFilter | undefined =
    rawFilter && VALID_FILTERS.has(rawFilter as ApplicantFilter) ? (rawFilter as ApplicantFilter) : undefined;

  return {
    tab,
    ...(filter ? { filter } : {}),
    ...(applicationId ? { applicationId } : {}),
  };
}

export function vacancyHref(id: string, location: VacancyLocation): string {
  const query = new URLSearchParams();
  query.set('tab', location.tab);

  if (location.tab === 'applicants' && location.filter) {
    query.set('filter', location.filter);
  }

  if (location.tab === 'applicants' || location.tab === 'shortlist') {
    const normalizedId = parseUuid(location.applicationId);
    if (normalizedId) {
      query.set('application', normalizedId);
    }
  }

  return `/vacancies/${id}?${query.toString()}`;
}
