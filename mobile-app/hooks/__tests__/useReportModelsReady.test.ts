import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { renderHook } from '@testing-library/react-native';
import { useReportModelsReady } from '../useReportModelsReady';

const mockReportModelStatusOnce = jest.fn<(status: { voskDe: string; qwen3: string }) => Promise<void>>();

jest.mock('../../utils/modelStatusLog', () => ({
    reportModelStatusOnce: (status: { voskDe: string; qwen3: string }) => mockReportModelStatusOnce(status),
}));

describe('useReportModelsReady', () => {
    beforeEach(() => {
        mockReportModelStatusOnce.mockResolvedValue(undefined);
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it.each([
        ['ready', 'ready', { voskDe: 'ready', qwen3: 'ready' }],
        ['error', 'ready', { voskDe: 'failed', qwen3: 'ready' }],
        ['ready', 'error', { voskDe: 'ready', qwen3: 'failed' }],
    ])('reports for vosk=%s and qwen=%s', async (vosk, qwen, expected) => {
        await renderHook(() => useReportModelsReady(vosk, qwen));

        expect(mockReportModelStatusOnce).toHaveBeenCalledWith(expected);
    });

    it('does not report while pending', async () => {
        await renderHook(() => useReportModelsReady('loading', 'loading'));

        expect(mockReportModelStatusOnce).not.toHaveBeenCalled();
    });
});
