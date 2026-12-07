import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import React from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import StatsScreen from '../app/stats';

// Note: this test lives outside app/, because expo-router turns every file in app/ into a route.

// ---- Fakes ----

// Icons are only decoration; the ESM build of lucide cannot be loaded by jest.
jest.mock('lucide-react-native', () => new Proxy({}, { get: () => () => null }));

jest.mock('react-native-safe-area-context', () => {
    const { View } = require('react-native');
    return { SafeAreaView: View };
});

// Charts are not part of this test.
jest.mock('react-native-chart-kit', () => ({ BarChart: () => null, PieChart: () => null }));

// The latest focus callback, so a test can trigger a second focus.
let mockFocusCallback: (() => void) | null = null;
jest.mock('expo-router', () => {
    const { useEffect } = require('react');
    return {
        useRouter: () => ({ back: jest.fn(), push: jest.fn() }),
        // Runs the callback once on mount, like a real first focus.
        useFocusEffect: (cb: () => void) => {
            mockFocusCallback = cb;
            useEffect(() => cb(), [cb]);
        },
    };
});

const mockFetchUsage = jest.fn<() => Promise<unknown>>();
jest.mock('../utils/usage', () => ({
    ...jest.requireActual<object>('../utils/usage'),
    fetchUsage: () => mockFetchUsage(),
}));

const mockLoadLocalChats = jest.fn<() => Promise<unknown[]>>();
jest.mock('../utils/chatSync', () => ({ loadLocalChats: () => mockLoadLocalChats() }));

jest.mock('../utils/ttsLog', () => ({
    ...jest.requireActual<object>('../utils/ttsLog'),
    getTtsStats: () => Promise.resolve({}),
}));

jest.mock('../utils/stats', () => ({
    ...jest.requireActual<object>('../utils/stats'),
    syncAndLoadTtsStats: () => Promise.resolve({}),
}));

jest.mock('../utils/ttsCache', () => ({
    getCacheStats: () => Promise.resolve({ count: 0, bytes: 0 }),
    clearCache: () => Promise.resolve(),
}));

// ---- Helpers ----

const USAGE = { month: '2026-12', chars: 1234, requests: 5, quotaChars: 300000 };

function oneChat() {
    return [
        {
            id: 'c1',
            title: 'Hallo',
            timestamp: Date.now(),
            messages: [{ id: 'm1', role: 'user', content: 'Hallo Welt', timestamp: Date.now() }],
        },
    ];
}

async function renderScreen() {
    await render(<StatsScreen />);
}

describe('StatsScreen usage card', () => {
    beforeEach(() => {
        jest.clearAllMocks();
        mockFocusCallback = null;
        mockLoadLocalChats.mockResolvedValue(oneChat());
        mockFetchUsage.mockResolvedValue(USAGE);
    });

    it('shows the card under "Sprachausgabe" with the monthly numbers', async () => {
        await renderScreen();

        expect(await screen.findByText('Diesen Monat (Dezember 2026)')).toBeTruthy();
        expect(screen.getByText('1.234')).toBeTruthy();
        expect(screen.getByText('Zeichen gesprochen')).toBeTruthy();

        const card = screen.getByTestId('usage-card');
        expect(within(card).getByText('1.234')).toBeTruthy();

        // Order in the rendered tree: section title first, then the card.
        const tree = JSON.stringify(screen.toJSON());
        expect(tree.indexOf('Sprachausgabe')).toBeGreaterThan(-1);
        expect(tree.indexOf('Sprachausgabe')).toBeLessThan(tree.indexOf('usage-card'));
    });

    it('loads /usage exactly once when the page opens', async () => {
        await renderScreen();
        await screen.findByText('1.234');
        // Let all other effects (chats, tts sync) settle.
        await waitFor(() => expect(screen.getByText('Aktivität')).toBeTruthy());

        expect(mockFetchUsage).toHaveBeenCalledTimes(1);
    });

    it('loads again on a second focus and keeps the last value when the refresh fails', async () => {
        await renderScreen();
        await screen.findByText('1.234');
        expect(mockFetchUsage).toHaveBeenCalledTimes(1);

        mockFetchUsage.mockResolvedValue(null);
        await act(async () => {
            mockFocusCallback?.();
        });

        await waitFor(() => expect(mockFetchUsage).toHaveBeenCalledTimes(2));
        expect(screen.getByText('1.234')).toBeTruthy();
        expect(screen.queryByText('Gerade nicht verfügbar.')).toBeNull();
    });

    it('ignores a late refresh result after the page lost focus', async () => {
        await renderScreen();
        await screen.findByText('1.234');

        let resolveLate: (v: unknown) => void = () => {};
        mockFetchUsage.mockReturnValueOnce(new Promise((resolve) => { resolveLate = resolve; }));

        // Second focus: keep the cleanup function that the callback returns.
        let cleanup: unknown;
        await act(async () => {
            cleanup = (mockFocusCallback as unknown as () => unknown)();
        });
        expect(typeof cleanup).toBe('function');

        // The user leaves the page, then the slow request finishes.
        (cleanup as () => void)();
        await act(async () => {
            resolveLate({ month: '2026-12', chars: 9999, requests: 9, quotaChars: 300000 });
        });

        expect(mockFetchUsage).toHaveBeenCalledTimes(2);
        expect(screen.getByText('1.234')).toBeTruthy();
        expect(screen.queryByText('9.999')).toBeNull();
    });

    it('shows the offline text when the first load fails, and the rest of the page still renders', async () => {
        mockFetchUsage.mockResolvedValue(null);
        await renderScreen();

        expect(await screen.findByText('Gerade nicht verfügbar.')).toBeTruthy();
        expect(screen.getByText('Aktivität')).toBeTruthy();
        expect(screen.getByText('Sprachausgabe')).toBeTruthy();
    });

    it('shows the empty state and no usage card when there are no messages', async () => {
        mockLoadLocalChats.mockResolvedValue([]);
        await renderScreen();

        expect(await screen.findByText('Noch keine Daten')).toBeTruthy();
        expect(screen.queryByTestId('usage-card')).toBeNull();
    });

    it('has no quota wording and no progress bar in the normal state', async () => {
        await renderScreen();
        await screen.findByText('1.234');

        expect(screen.queryByText(/Kontingent/i)).toBeNull();
        expect(screen.queryByText(/aufgebraucht/i)).toBeNull();
        expect(screen.queryByRole('progressbar')).toBeNull();
    });
});

describe('StatsScreen time range (rangeFor)', () => {
    const DAY = 24 * 60 * 60 * 1000;

    function chatWithAges(daysAgo: number[]) {
        return [
            {
                id: 'c1',
                title: 'Hallo',
                timestamp: Date.now(),
                messages: daysAgo.map((d, i) => ({
                    id: `m${i}`,
                    role: 'user',
                    content: `Hallo Welt ${i}`,
                    timestamp: Date.now() - d * DAY,
                })),
            },
        ];
    }

    // Value of the "Nachrichten" card.
    function messageCount(): string {
        const card = screen.getByText('Nachrichten').parent!;
        const text = within(card).getAllByText(/^\d+$/)[0];
        return String(text.props.children);
    }

    beforeEach(() => {
        jest.clearAllMocks();
        mockFocusCallback = null;
        mockFetchUsage.mockResolvedValue(USAGE);
    });

    it('"Alles" reaches back to the oldest message, the default 30 days does not', async () => {
        // Oldest first: 60 days ago, 3 days ago, today.
        mockLoadLocalChats.mockResolvedValue(chatWithAges([60, 3, 0]));
        await renderScreen();
        await screen.findByText('Aktivität');
        expect(messageCount()).toBe('2');

        await fireEvent.press(screen.getByText('Alles'));
        expect(messageCount()).toBe('3');
    });

    it('"Alles" works with no messages at all (shows the empty state)', async () => {
        mockLoadLocalChats.mockResolvedValue([]);
        await renderScreen();
        await screen.findByText('Noch keine Daten');

        await fireEvent.press(screen.getByText('Alles'));
        expect(screen.getByText('Noch keine Daten')).toBeTruthy();
    });

    it('day mode counts only the selected day', async () => {
        // Two messages today, one yesterday.
        mockLoadLocalChats.mockResolvedValue(chatWithAges([0, 0, 1]));
        await renderScreen();
        await screen.findByText('Aktivität');
        expect(messageCount()).toBe('3');

        await fireEvent.press(screen.getByText('Tag'));
        expect(messageCount()).toBe('2');
    });
});
