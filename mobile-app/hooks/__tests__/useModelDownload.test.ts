import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { useModelDownload } from '../useModelDownload';
import type { ModelSpec } from '../../utils/modelConfig';

type Progress = { receivedBytes: number; totalBytes: number };

const mockEnsureModel =
    jest.fn<(spec: ModelSpec, onProgress?: (p: Progress) => void, signal?: AbortSignal) => Promise<{ uri: string }>>();
const mockModelIsReady = jest.fn<(spec: ModelSpec) => Promise<boolean>>();

jest.mock('../../utils/modelDownloader', () => ({
    ensureModel: (spec: ModelSpec, onProgress?: (p: Progress) => void, signal?: AbortSignal) =>
        mockEnsureModel(spec, onProgress, signal),
    modelIsReady: (spec: ModelSpec) => mockModelIsReady(spec),
    modelLocation: () => ({ uri: 'file:///models/model.gguf' }),
}));

const spec: ModelSpec = {
    id: 'test',
    kind: 'file',
    url: 'https://example.com/model.gguf',
    sha256: '',
    fileName: 'model.gguf',
};

describe('useModelDownload', () => {
    beforeEach(() => {
        mockModelIsReady.mockResolvedValue(false);
        mockEnsureModel.mockResolvedValue({ uri: 'file:///models/model.gguf' });
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('does not download on mount and goes idle when the model is missing', async () => {
        const { result } = await renderHook(() => useModelDownload(spec));

        await waitFor(() => expect(result.current.status).toBe('idle'));
        expect(mockEnsureModel).not.toHaveBeenCalled();
    });

    it('is ready on mount when the model is already on the device', async () => {
        mockModelIsReady.mockResolvedValue(true);

        const { result } = await renderHook(() => useModelDownload(spec));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(result.current.uri).toBe('file:///models/model.gguf');
        expect(mockEnsureModel).not.toHaveBeenCalled();
    });

    it('downloads on start() and exposes the uri', async () => {
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            await result.current.start();
        });

        expect(result.current.status).toBe('ready');
        expect(result.current.uri).toBe('file:///models/model.gguf');
    });

    it('reaches error when the download fails', async () => {
        mockEnsureModel.mockRejectedValue(new Error('boom'));
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            await result.current.start();
        });

        expect(result.current.status).toBe('error');
        expect(result.current.error).toBe('boom');
    });

    it('reports download progress', async () => {
        mockEnsureModel.mockImplementation(async (_spec, onProgress) => {
            onProgress?.({ receivedBytes: 50, totalBytes: 100 });
            return { uri: 'file:///models/model.gguf' };
        });
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            await result.current.start();
        });

        expect(result.current.progress).toBe(0.5);
    });

    it('cancel() aborts the download and returns to idle without an error', async () => {
        mockEnsureModel.mockImplementation(
            (_spec, _onProgress, signal) =>
                new Promise((_resolve, reject) => {
                    signal?.addEventListener('abort', () => {
                        const e = new Error('aborted');
                        e.name = 'AbortError';
                        reject(e);
                    });
                }),
        );
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            void result.current.start();
        });
        expect(result.current.status).toBe('downloading');
        await act(async () => {
            result.current.cancel();
        });

        await waitFor(() => expect(result.current.status).toBe('idle'));
        expect(result.current.error).toBeNull();
    });
});
