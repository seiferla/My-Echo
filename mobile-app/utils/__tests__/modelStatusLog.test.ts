import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { reportModelStatusOnce } from '../modelStatusLog';

const mockGetItem = jest.fn<(key: string) => Promise<string | null>>();
const mockSetItem = jest.fn<(key: string, value: string) => Promise<void>>();
const mockBackendFetch = jest.fn<(url: string, opts?: unknown) => Promise<Response>>();

jest.mock('../storage', () => ({
    storage: {
        getItem: (key: string) => mockGetItem(key),
        setItem: (key: string, value: string) => mockSetItem(key, value),
    },
}));

jest.mock('../localUser', () => ({
    scoped: (name: string) => `scoped.${name}`,
}));

jest.mock('../backend', () => ({
    backendFetch: (url: string, opts?: unknown) => mockBackendFetch(url, opts),
}));

jest.mock('../config', () => ({
    BACKEND_MODEL_STATUS_URL: 'https://test/stats/models',
}));

describe('reportModelStatusOnce', () => {
    beforeEach(() => {
        mockGetItem.mockResolvedValue(null);
        mockSetItem.mockResolvedValue(undefined);
        mockBackendFetch.mockResolvedValue({} as Response);
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('posts and marks reported when not reported yet', async () => {
        await reportModelStatusOnce({ voskDe: 'ready', qwen3: 'ready' });

        expect(mockBackendFetch).toHaveBeenCalledWith('https://test/stats/models', {
            method: 'POST',
            json: { voskDe: 'ready', qwen3: 'ready' },
        });
        expect(mockSetItem).toHaveBeenCalledWith('scoped.myEchoModelsReported', '1');
    });

    it('skips when already reported', async () => {
        mockGetItem.mockResolvedValue('1');

        await reportModelStatusOnce({ voskDe: 'ready', qwen3: 'ready' });

        expect(mockBackendFetch).not.toHaveBeenCalled();
        expect(mockSetItem).not.toHaveBeenCalled();
    });

    it('does not mark reported when the push fails', async () => {
        mockBackendFetch.mockRejectedValue(new Error('offline'));

        await reportModelStatusOnce({ voskDe: 'ready', qwen3: 'ready' });

        expect(mockSetItem).not.toHaveBeenCalled();
    });
});
