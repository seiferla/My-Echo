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

    it('reports ready when both models are ready', async () => {
        await renderHook(() => useReportModelsReady('ready', 'ready'));

        expect(mockReportModelStatusOnce).toHaveBeenCalledWith({ voskDe: 'ready', qwen3: 'ready' });
    });

    it('reports failed vosk when it errors', async () => {
        await renderHook(() => useReportModelsReady('error', 'ready'));

        expect(mockReportModelStatusOnce).toHaveBeenCalledWith({ voskDe: 'failed', qwen3: 'ready' });
    });

    it('reports failed qwen when it errors', async () => {
        await renderHook(() => useReportModelsReady('ready', 'error'));

        expect(mockReportModelStatusOnce).toHaveBeenCalledWith({ voskDe: 'ready', qwen3: 'failed' });
    });

    it('does not report while pending', async () => {
        await renderHook(() => useReportModelsReady('loading', 'loading'));

        expect(mockReportModelStatusOnce).not.toHaveBeenCalled();
    });
});
