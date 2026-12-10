import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { renderHook, waitFor } from '@testing-library/react-native';
import { useModelDownload } from '../useModelDownload';
import type { ModelSpec } from '../../utils/modelConfig';

type Progress = { receivedBytes: number; totalBytes: number };

const mockEnsureModel = jest.fn<(spec: ModelSpec, onProgress?: (p: Progress) => void) => Promise<{ uri: string }>>();

jest.mock('../../utils/modelDownloader', () => ({
    ensureModel: (spec: ModelSpec, onProgress?: (p: Progress) => void) => mockEnsureModel(spec, onProgress),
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
        mockEnsureModel.mockResolvedValue({ uri: 'file:///models/model.gguf' });
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('reaches ready and exposes the uri', async () => {
        const { result } = await renderHook(() => useModelDownload(spec));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(result.current.uri).toBe('file:///models/model.gguf');
    });

    it('reaches error when the download fails', async () => {
        mockEnsureModel.mockRejectedValue(new Error('boom'));

        const { result } = await renderHook(() => useModelDownload(spec));

        await waitFor(() => expect(result.current.status).toBe('error'));
        expect(result.current.error).toBe('boom');
    });

    it('reports download progress', async () => {
        mockEnsureModel.mockImplementation(async (_spec, onProgress) => {
            onProgress?.({ receivedBytes: 50, totalBytes: 100 });
            return { uri: 'file:///models/model.gguf' };
        });

        const { result } = await renderHook(() => useModelDownload(spec));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(result.current.progress).toBe(0.5);
    });
});
