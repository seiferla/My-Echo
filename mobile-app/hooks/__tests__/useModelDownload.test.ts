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
    it('goes idle when the readiness check throws', async () => {
        mockModelIsReady.mockRejectedValue(new Error('fs error'));

        const { result } = await renderHook(() => useModelDownload(spec));

        await waitFor(() => expect(result.current.status).toBe('idle'));
    });

    it('ignores the readiness result after unmount', async () => {
        let resolveReady: (v: boolean) => void = () => {};
        mockModelIsReady.mockReturnValue(new Promise<boolean>((r) => (resolveReady = r)));

        const { result, unmount } = await renderHook(() => useModelDownload(spec));
        await unmount();
        await act(async () => {
            resolveReady(true);
        });

        expect(result.current.status).toBe('checking');
        expect(result.current.uri).toBeNull();
    });

    it('ignores a readiness error after unmount', async () => {
        let rejectReady: (e: Error) => void = () => {};
        mockModelIsReady.mockReturnValue(new Promise<boolean>((_r, rej) => (rejectReady = rej)));

        const { result, unmount } = await renderHook(() => useModelDownload(spec));
        await unmount();
        await act(async () => {
            rejectReady(new Error('late'));
        });

        expect(result.current.status).toBe('checking');
    });

    it('stringifies errors that are not Error instances', async () => {
        mockEnsureModel.mockRejectedValue('plain failure');
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            await result.current.start();
        });

        expect(result.current.status).toBe('error');
        expect(result.current.error).toBe('plain failure');
    });

    it('treats any error as a cancel when the signal was aborted', async () => {
        mockEnsureModel.mockImplementation(
            (_spec, _onProgress, signal) =>
                new Promise((_resolve, reject) => {
                    signal?.addEventListener('abort', () => reject(new Error('network died')));
                }),
        );
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            void result.current.start();
        });
        await act(async () => {
            result.current.cancel();
        });

        await waitFor(() => expect(result.current.status).toBe('idle'));
        expect(result.current.error).toBeNull();
    });

    it('treats an AbortError as a cancel even if the signal is not aborted', async () => {
        const abortError = new Error('aborted');
        abortError.name = 'AbortError';
        mockEnsureModel.mockRejectedValue(abortError);
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            await result.current.start();
        });

        expect(result.current.status).toBe('idle');
        expect(result.current.error).toBeNull();
    });

    it('ignores a second start() while a download is running', async () => {
        mockEnsureModel.mockReturnValue(new Promise(() => {}));
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            void result.current.start();
        });
        await act(async () => {
            await result.current.start();
        });

        expect(mockEnsureModel).toHaveBeenCalledTimes(1);
    });

    it('shows zero progress when the total size is unknown', async () => {
        mockEnsureModel.mockImplementation(async (_spec, onProgress) => {
            onProgress?.({ receivedBytes: 50, totalBytes: 0 });
            return { uri: 'file:///models/model.gguf' };
        });
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            await result.current.start();
        });

        expect(result.current.progress).toBe(0);
    });

    it('can retry after an error', async () => {
        mockEnsureModel.mockRejectedValueOnce(new Error('boom'));
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));
        await act(async () => {
            await result.current.start();
        });
        expect(result.current.status).toBe('error');

        await act(async () => {
            await result.current.retry();
        });

        expect(result.current.status).toBe('ready');
        expect(result.current.error).toBeNull();
    });

    it('cancel() without a running download does nothing', async () => {
        const { result } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));

        await act(async () => {
            result.current.cancel();
        });

        expect(result.current.status).toBe('idle');
    });

    it('aborts a running download on unmount and ignores late progress and results', async () => {
        let signal: AbortSignal | undefined;
        let progressCb: ((p: Progress) => void) | undefined;
        let resolveEnsure: (v: { uri: string }) => void = () => {};
        mockEnsureModel.mockImplementation((_spec, onProgress, s) => {
            signal = s;
            progressCb = onProgress;
            return new Promise((r) => (resolveEnsure = r));
        });
        const { result, unmount } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));
        await act(async () => {
            void result.current.start();
        });

        await unmount();
        expect(signal?.aborted).toBe(true);
        await act(async () => {
            progressCb?.({ receivedBytes: 10, totalBytes: 100 });
            resolveEnsure({ uri: 'file:///late' });
        });

        expect(result.current.status).toBe('downloading');
        expect(result.current.uri).toBeNull();
        expect(result.current.progress).toBe(0);
    });

    it('ignores a download error after unmount', async () => {
        let rejectEnsure: (e: Error) => void = () => {};
        mockEnsureModel.mockReturnValue(new Promise((_r, rej) => (rejectEnsure = rej)));
        const { result, unmount } = await renderHook(() => useModelDownload(spec));
        await waitFor(() => expect(result.current.status).toBe('idle'));
        await act(async () => {
            void result.current.start();
        });

        await unmount();
        await act(async () => {
            rejectEnsure(new Error('late boom'));
        });

        expect(result.current.error).toBeNull();
        expect(result.current.status).toBe('downloading');
    });
});
