export type VacancyTab = 'overview' | 'criteria' | 'applicants' | 'shortlist';
export type ApplicantFilter = 'needs_file' | 'extraction_failed';

export type VacancyLocation = {
  tab: VacancyTab;
  filter?: ApplicantFilter;
  applicationId?: string;
};

const VALID_TABS = new Set<VacancyTab>(['overview', 'criteria', 'applicants', 'shortlist']);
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
  const tab: VacancyTab = rawTab && VALID_TABS.has(rawTab as VacancyTab)
    ? (rawTab as VacancyTab)
    : 'applicants';

  if (tab !== 'applicants') {
    return { tab };
  }

  const rawFilter = params.get('filter');
  const filter: ApplicantFilter | undefined =
    rawFilter === 'needs_file' || rawFilter === 'extraction_failed' ? rawFilter : undefined;
  const applicationId = parseUuid(params.get('application'));

  return {
    tab,
    ...(filter ? { filter } : {}),
    ...(applicationId ? { applicationId } : {}),
  };
}

export function vacancyHref(id: string, location: VacancyLocation): string {
  const query = new URLSearchParams();
  query.set('tab', location.tab);

  if (location.tab === 'applicants') {
    if (location.filter === 'needs_file' || location.filter === 'extraction_failed') {
      query.set('filter', location.filter);
    }
    const normalizedId = parseUuid(location.applicationId);
    if (normalizedId) {
      query.set('application', normalizedId);
    }
  }

  return `/vacancies/${id}?${query.toString()}`;
}
