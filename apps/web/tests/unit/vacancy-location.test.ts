import { describe, expect, it } from 'vitest';
import { readVacancyLocation, vacancyHref } from '../../src/lib/vacancy-location';

const VACANCY_ID = '11111111-1111-1111-1111-111111111111';
const APP_ID_UPPER = 'AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE';
const APP_ID_LOWER = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';

describe('readVacancyLocation', () => {
  it('defaults to overview when tab is absent or unsupported (unless application is provided)', () => {
    expect(readVacancyLocation(new URLSearchParams())).toEqual({ tab: 'overview' });
    expect(readVacancyLocation(new URLSearchParams('tab=unknown'))).toEqual({ tab: 'overview' });
    expect(readVacancyLocation(new URLSearchParams('tab='))).toEqual({ tab: 'overview' });
    expect(readVacancyLocation(new URLSearchParams(`application=${APP_ID_UPPER}`))).toEqual({
      tab: 'applicants',
      applicationId: APP_ID_LOWER,
    });
  });

  it('parses all valid tabs', () => {
    expect(readVacancyLocation(new URLSearchParams('tab=overview'))).toEqual({ tab: 'overview' });
    expect(readVacancyLocation(new URLSearchParams('tab=criteria'))).toEqual({ tab: 'criteria' });
    expect(readVacancyLocation(new URLSearchParams('tab=applicants'))).toEqual({ tab: 'applicants' });
    expect(readVacancyLocation(new URLSearchParams('tab=shortlist'))).toEqual({ tab: 'shortlist' });
  });

  it('parses no_cv, needs_file, and extraction_failed filters and canonical lowercase UUID on applicants and shortlist tabs', () => {
    expect(
      readVacancyLocation(new URLSearchParams(`tab=applicants&filter=needs_file&application=${APP_ID_UPPER}`)),
    ).toEqual({
      tab: 'applicants',
      filter: 'needs_file',
      applicationId: APP_ID_LOWER,
    });

    expect(
      readVacancyLocation(new URLSearchParams(`tab=applicants&filter=no_cv&application=${APP_ID_UPPER}`)),
    ).toEqual({
      tab: 'applicants',
      filter: 'no_cv',
      applicationId: APP_ID_LOWER,
    });

    expect(
      readVacancyLocation(new URLSearchParams(`tab=applicants&filter=extraction_failed&application=${APP_ID_UPPER}`)),
    ).toEqual({
      tab: 'applicants',
      filter: 'extraction_failed',
      applicationId: APP_ID_LOWER,
    });

    expect(
      readVacancyLocation(new URLSearchParams(`tab=shortlist&application=${APP_ID_UPPER}`)),
    ).toEqual({
      tab: 'shortlist',
      applicationId: APP_ID_LOWER,
    });
  });

  it('ignores unsupported filters and malformed application UUIDs', () => {
    expect(
      readVacancyLocation(new URLSearchParams('tab=applicants&filter=ranked&application=not-a-uuid')),
    ).toEqual({ tab: 'applicants' });

    expect(
      readVacancyLocation(new URLSearchParams('tab=applicants&application=12345678-1234-1234-1234-12345678901z')),
    ).toEqual({ tab: 'applicants' });

    expect(
      readVacancyLocation(new URLSearchParams('tab=applicants&application=12345678123412341234123456789012')),
    ).toEqual({ tab: 'applicants' });
  });

  it('ignores applicant parameters on overview/criteria and filter on shortlist', () => {
    expect(
      readVacancyLocation(new URLSearchParams(`tab=overview&filter=needs_file&application=${APP_ID_LOWER}`)),
    ).toEqual({ tab: 'overview' });
    expect(
      readVacancyLocation(new URLSearchParams(`tab=criteria&filter=needs_file&application=${APP_ID_LOWER}`)),
    ).toEqual({ tab: 'criteria' });
    expect(
      readVacancyLocation(new URLSearchParams(`tab=shortlist&filter=needs_file&application=${APP_ID_LOWER}`)),
    ).toEqual({ tab: 'shortlist', applicationId: APP_ID_LOWER });
  });
});

describe('vacancyHref', () => {
  it('builds hrefs for tabs and applicant/shortlist deep links', () => {
    expect(vacancyHref(VACANCY_ID, { tab: 'overview' })).toBe(`/vacancies/${VACANCY_ID}?tab=overview`);
    expect(vacancyHref(VACANCY_ID, { tab: 'criteria' })).toBe(`/vacancies/${VACANCY_ID}?tab=criteria`);
    expect(vacancyHref(VACANCY_ID, { tab: 'applicants' })).toBe(`/vacancies/${VACANCY_ID}?tab=applicants`);
    expect(vacancyHref(VACANCY_ID, { tab: 'shortlist' })).toBe(`/vacancies/${VACANCY_ID}?tab=shortlist`);
    const allApplicants = vacancyHref(VACANCY_ID, { tab: 'applicants', filter: 'all' });
    expect(allApplicants).toBe(`/vacancies/${VACANCY_ID}?tab=applicants&filter=all`);
    expect(readVacancyLocation(new URL(allApplicants, 'http://localhost').searchParams))
      .toEqual({ tab: 'applicants', filter: 'all' });
    expect(vacancyHref(VACANCY_ID, { tab: 'applicants', filter: 'no_cv' })).toBe(
      `/vacancies/${VACANCY_ID}?tab=applicants&filter=no_cv`,
    );
    expect(vacancyHref(VACANCY_ID, { tab: 'applicants', filter: 'needs_file' })).toBe(
      `/vacancies/${VACANCY_ID}?tab=applicants&filter=needs_file`,
    );
    expect(vacancyHref(VACANCY_ID, { tab: 'applicants', filter: 'extraction_failed' })).toBe(
      `/vacancies/${VACANCY_ID}?tab=applicants&filter=extraction_failed`,
    );
    expect(vacancyHref(VACANCY_ID, { tab: 'applicants', applicationId: APP_ID_UPPER })).toBe(
      `/vacancies/${VACANCY_ID}?tab=applicants&application=${APP_ID_LOWER}`,
    );
    expect(vacancyHref(VACANCY_ID, { tab: 'shortlist', applicationId: APP_ID_UPPER })).toBe(
      `/vacancies/${VACANCY_ID}?tab=shortlist&application=${APP_ID_LOWER}`,
    );
  });

  it('omits applicant parameters when tab is overview/criteria or applicationId is malformed', () => {
    expect(
      vacancyHref(VACANCY_ID, { tab: 'criteria', filter: 'needs_file', applicationId: APP_ID_LOWER }),
    ).toBe(`/vacancies/${VACANCY_ID}?tab=criteria`);
    expect(
      vacancyHref(VACANCY_ID, { tab: 'applicants', applicationId: 'bad-id' }),
    ).toBe(`/vacancies/${VACANCY_ID}?tab=applicants`);
  });
});
