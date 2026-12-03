import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fetchUsage, formatNumber, monthLabel } from '../usage';
import { BACKEND_USAGE_URL } from '../config';

jest.mock('../supabase', () => ({
    authHeaders: async () => ({ Authorization: 'Bearer test' }),
}));

let fetchSpy: jest.SpiedFunction<typeof fetch>;

beforeEach(() => {
    fetchSpy = jest.spyOn(globalThis, 'fetch');
});
afterEach(() => {
    jest.restoreAllMocks();
});

function answerWith(status: number, body: unknown = null) {
    fetchSpy.mockResolvedValue({
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
    } as Response);
}

const USAGE = { month: '2026-12', chars: 1234, requests: 17, quotaChars: 300000 };

describe('fetchUsage', () => {
    it('calls /usage with the auth header and returns the body', async () => {
        answerWith(200, USAGE);
        await expect(fetchUsage()).resolves.toEqual(USAGE);
        expect(fetchSpy).toHaveBeenCalledTimes(1);
        const [url, init] = fetchSpy.mock.calls[0];
        expect(url).toBe(BACKEND_USAGE_URL);
        expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer test' });
    });

    it.each([401, 500])('returns null on HTTP %i', async (status) => {
        answerWith(status);
        await expect(fetchUsage()).resolves.toBeNull();
    });

    it('returns null on network error', async () => {
        fetchSpy.mockRejectedValue(new TypeError('Network request failed'));
        await expect(fetchUsage()).resolves.toBeNull();
    });

    it('returns null on timeout', async () => {
        fetchSpy.mockRejectedValue(new DOMException('The operation timed out', 'TimeoutError'));
        await expect(fetchUsage()).resolves.toBeNull();
    });
});

describe('formatNumber', () => {
    it.each([
        [0, '0'],
        [999, '999'],
        [1000, '1.000'],
        [300000, '300.000'],
        [1234567, '1.234.567'],
        [-1234, '-1.234'],
        [-5, '-5'],
    ])('formats %i', (n, expected) => {
        expect(formatNumber(n)).toBe(expected);
    });
});

describe('monthLabel', () => {
    it.each([
        ['2026-01', 'Januar 2026'],
        ['2026-03', 'März 2026'],
        ['2026-12', 'Dezember 2026'],
        ['abc', 'abc'],
    ])('labels %s', (month, expected) => {
        expect(monthLabel(month)).toBe(expected);
    });
});
