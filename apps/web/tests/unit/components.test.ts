import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { getStatusLabel, isDurationFacts } from '../../src/lib/evaluation';
import { badgeTokens, getBadgeClass } from '../../src/lib/colors';

let capturedEffect: (() => (() => void) | void) | null = null;
vi.mock('react', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react')>();
  return {
    ...actual,
    useEffect: (effect: () => (() => void) | void) => {
      capturedEffect = effect;
    },
  };
});

// Import hook after mock
import { useEscapeKey } from '../../src/lib/use-escape-key';

describe('colors design tokens (ISSUE-043)', () => {
  it('defines semantic badge tokens for success, info, warning, error, and neutral', () => {
    expect(badgeTokens.success).toBe('bg-[#e9f5ed] text-[#245346] border-[#b2d9be]');
    expect(badgeTokens.info).toBe('bg-[#eef4f0] text-[#2c5e43] border-[#bcdbc7]');
    expect(badgeTokens.warning).toBe('bg-[#fff9e6] text-[#8a6d3b] border-[#e0cf87]');
    expect(badgeTokens.warningSubtle).toBe('bg-[#fff2e8] text-[#a05e2d] border-[#e0b087]');
    expect(badgeTokens.error).toBe('bg-[#fdf4ee] text-[#9e4b3e] border-[#e5c9b8]');
    expect(badgeTokens.neutral).toBe('bg-[#f4f6f3] text-[#6e7f71] border-[#dce2d9]');
  });

  it('getBadgeClass returns correct token or falls back to neutral', () => {
    expect(getBadgeClass('success')).toBe(badgeTokens.success);
    expect(getBadgeClass('error')).toBe(badgeTokens.error);
    expect(getBadgeClass('nonexistent' as unknown as keyof typeof badgeTokens)).toBe(badgeTokens.neutral);
  });
});

describe('getStatusLabel and isDurationFacts (DUP-006)', () => {
  it('formats supported state with points', () => {
    const res100 = getStatusLabel('supported', 100);
    expect(res100.label).toBe('Supported (100 pts)');
    expect(res100.badgeClass).toBe(badgeTokens.success);

    const resNull = getStatusLabel('supported', null);
    expect(resNull.label).toBe('Supported (100 pts)');
    expect(resNull.badgeClass).toBe(badgeTokens.success);
  });

  it('formats partially_supported state with points', () => {
    const res = getStatusLabel('partially_supported', 50);
    expect(res.label).toBe('Partially Supported (50 pts)');
    expect(res.badgeClass).toBe(badgeTokens.info);

    const resNull = getStatusLabel('partially_supported', null);
    expect(resNull.label).toBe('Partially Supported (50 pts)');
  });

  it('formats contradicted state', () => {
    const res = getStatusLabel('contradicted', 0);
    expect(res.label).toBe('Contradicted (0 pts)');
    expect(res.badgeClass).toBe(badgeTokens.error);
  });

  it('formats needs_review state', () => {
    const res = getStatusLabel('needs_review', null);
    expect(res.label).toBe('Needs Review (—)');
    expect(res.badgeClass).toBe(badgeTokens.warning);
  });

  it('formats conflicting_evidence state', () => {
    const res = getStatusLabel('conflicting_evidence', null);
    expect(res.label).toBe('Conflicting Evidence (—)');
    expect(res.badgeClass).toBe(badgeTokens.warningSubtle);
  });

  it('formats not_demonstrated or unrecognized state', () => {
    const res = getStatusLabel('not_demonstrated', null);
    expect(res.label).toBe('Not Demonstrated (—)');
    expect(res.badgeClass).toBe(badgeTokens.neutral);

    const resUnknown = getStatusLabel('unknown', null);
    expect(resUnknown.label).toBe('Not Demonstrated (—)');
    expect(resUnknown.badgeClass).toBe(badgeTokens.neutral);
  });

  it('identifies duration facts correctly', () => {
    expect(isDurationFacts({ confirmed_months: 12 })).toBe(true);
    expect(isDurationFacts({ confirmed_months: 0 })).toBe(true);
    expect(isDurationFacts({})).toBe(false);
    expect(isDurationFacts(null)).toBe(false);
    expect(isDurationFacts(undefined)).toBe(false);
    expect(isDurationFacts('months')).toBe(false);
    expect(isDurationFacts(12)).toBe(false);
  });
});

describe('useEscapeKey hook (DUP-007)', () => {
  let listeners: Record<string, ((event: KeyboardEvent | { key: string }) => void)[]> = {};
  const originalWindow = globalThis.window;

  beforeEach(() => {
    capturedEffect = null;
    listeners = {};
    const mockWindow = {
      addEventListener: vi.fn((event: string, handler: (event: KeyboardEvent | { key: string }) => void) => {
        if (!listeners[event]) listeners[event] = [];
        listeners[event].push(handler);
      }),
      removeEventListener: vi.fn((event: string, handler: (event: KeyboardEvent | { key: string }) => void) => {
        if (listeners[event]) {
          listeners[event] = listeners[event].filter((h) => h !== handler);
        }
      }),
    };
    // @ts-expect-error mock window
    globalThis.window = mockWindow;
  });

  afterEach(() => {
    globalThis.window = originalWindow;
    vi.restoreAllMocks();
  });

  it('attaches keydown listener and calls onClose when Escape is pressed', () => {
    const onClose = vi.fn();

    useEscapeKey(onClose);
    expect(capturedEffect).toBeDefined();

    // Run effect
    const cleanup = capturedEffect!();

    expect(window.addEventListener).toHaveBeenCalledWith('keydown', expect.any(Function));
    expect(listeners['keydown']).toBeDefined();
    expect(listeners['keydown'].length).toBe(1);

    // Trigger non-Escape key
    listeners['keydown'][0]({ key: 'Enter' });
    expect(onClose).not.toHaveBeenCalled();

    // Trigger Escape key
    listeners['keydown'][0]({ key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    // Call cleanup
    cleanup?.();
    expect(window.removeEventListener).toHaveBeenCalledWith('keydown', expect.any(Function));
  });

  it('does nothing when onClose is undefined', () => {
    useEscapeKey(undefined);
    expect(capturedEffect).toBeDefined();

    const cleanup = capturedEffect!();
    expect(window.addEventListener).not.toHaveBeenCalled();
    expect(listeners['keydown']).toBeUndefined();
    cleanup?.();
  });
});

describe('active criteria weight total logic (ISSUE-030)', () => {
  function computeActiveTotal(rows: { priority: string; weight: number }[]) {
    return rows
      .filter((r) => r.priority !== 'optional' || r.weight > 0)
      .reduce((sum, r) => sum + r.weight, 0);
  }

  it('includes mandatory and preferred criteria in active total', () => {
    const rows = [
      { priority: 'mandatory', weight: 60 },
      { priority: 'preferred', weight: 40 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });

  it('excludes optional criteria with weight 0', () => {
    const rows = [
      { priority: 'mandatory', weight: 100 },
      { priority: 'optional', weight: 0 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });

  it('includes optional criteria if weight > 0 (aligning with backend active definition)', () => {
    const rows = [
      { priority: 'mandatory', weight: 80 },
      { priority: 'optional', weight: 20 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });

  it('treats mandatory with weight 0 as active (filtered into active sum as 0)', () => {
    const rows = [
      { priority: 'mandatory', weight: 0 },
      { priority: 'mandatory', weight: 100 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });
});
