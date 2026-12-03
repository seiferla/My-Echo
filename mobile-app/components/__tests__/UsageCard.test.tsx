import { describe, expect, it } from '@jest/globals';
import React from 'react';
import { render, screen } from '@testing-library/react-native';
import { UsageCard } from '../UsageCard';
import type { Usage } from '../../utils/usage';

const USAGE: Usage = { month: '2026-12', chars: 1234, requests: 17, quotaChars: 300000 };

async function show(usage: Usage | null, loading = false) {
    await render(<UsageCard usage={usage} loading={loading} />);
}

describe('UsageCard', () => {
    it('shows the loading text', async () => {
        await show(null, true);
        expect(screen.getByText('Diesen Monat')).toBeTruthy();
        expect(screen.getByText('Wird geladen…')).toBeTruthy();
    });

    it('shows the offline text', async () => {
        await show(null, false);
        expect(screen.getByText('Gerade nicht verfügbar.')).toBeTruthy();
    });

    it('shows the title with the month', async () => {
        await show(USAGE);
        expect(screen.getByText('Diesen Monat (Dezember 2026)')).toBeTruthy();
    });

    it('shows chars and playbacks', async () => {
        await show(USAGE);
        expect(screen.getByText('1.234')).toBeTruthy();
        expect(screen.getByText('Zeichen gesprochen')).toBeTruthy();
        expect(screen.getByText('17')).toBeTruthy();
        expect(screen.getByText('Wiedergaben')).toBeTruthy();
    });

    it('uses the singular for one playback', async () => {
        await show({ ...USAGE, requests: 1 });
        expect(screen.getByText('1')).toBeTruthy();
        expect(screen.getByText('Wiedergabe')).toBeTruthy();
        expect(screen.queryByText('Wiedergaben')).toBeNull();
    });

    it('formats large numbers', async () => {
        await show({ ...USAGE, chars: 1234567 });
        expect(screen.getByText('1.234.567')).toBeTruthy();
    });

    describe('stays neutral (no quota, no percent, no bar, no warning)', () => {
        const FORBIDDEN = ['Kontingent', 'aufgebraucht', 'Prozent', '%'];
        const STATES: [string, Usage | null, boolean][] = [
            ['loading', null, true],
            ['offline', null, false],
            ['normal', USAGE, false],
            ['over a small quota', { ...USAGE, chars: 5000, quotaChars: 2000 }, false],
            ['quota 0', { ...USAGE, quotaChars: 0 }, false],
        ];

        it.each(STATES)('%s', async (_name, usage, loading) => {
            await show(usage, loading);
            for (const word of FORBIDDEN) {
                expect(screen.queryByText(new RegExp(word))).toBeNull();
            }
            expect(screen.queryByRole('progressbar')).toBeNull();
        });
    });
});
