import { backendFetch } from './backend';
import { BACKEND_USAGE_URL } from './config';

export interface Usage {
    month: string;
    chars: number;
    requests: number;
    quotaChars: number;
}

/** Loads the monthly TTS usage. Returns null on any error (offline, 401, 5xx). Never throws. */
export async function fetchUsage(): Promise<Usage | null> {
    try {
        const response = await backendFetch(BACKEND_USAGE_URL);
        return (await response.json()) as Usage;
    } catch {
        return null;
    }
}

const MONTHS = [
    'Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
    'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember',
];

export function formatNumber(n: number): string {
    const sign = n < 0 ? '-' : '';
    return sign + String(Math.abs(Math.trunc(n))).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

/** "2026-12" → "Dezember 2026". Unknown formats come back unchanged. */
export function monthLabel(month: string): string {
    const [year, mm] = month.split('-');
    const name = MONTHS[parseInt(mm, 10) - 1];
    return name ? `${name} ${year}` : month;
}
