import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { ensureModel, modelIsReady, verifyIntegrity } from '../modelDownloader';
import type { ModelSpec } from '../modelConfig';

const mockState = {
    fileExists: false,
    dirExists: false,
    fileSize: 0,
};
const mockDownloadFileAsync = jest.fn<(...args: unknown[]) => Promise<void>>();
const mockUnzipSync = jest.fn<(data: Uint8Array) => Record<string, Uint8Array>>();
const mockDigest = jest.fn<(algorithm: string) => Promise<string>>();
const mockWrite = jest.fn<(content: unknown) => Promise<void>>();
const mockCreate = jest.fn();
const mockDelete = jest.fn();
const mockText = jest.fn<() => Promise<string>>();
const mockBytes = jest.fn<() => Promise<Uint8Array>>();

jest.mock('expo-file-system', () => {
    function FakeFile(..._args: unknown[]) {
        return {
            get uri(): string {
                return 'file:///models/file';
            },
            get exists(): boolean {
                return mockState.fileExists;
            },
            get size(): number {
                return mockState.fileSize;
            },
            digest: (algorithm: string) => mockDigest(algorithm),
            write: (content: unknown) => mockWrite(content),
            create: (options?: unknown) => {
                mockCreate(options);
            },
            delete: () => {
                mockDelete();
            },
            text: () => mockText(),
            bytes: () => mockBytes(),
        };
    }
    function FakeDirectory(..._args: unknown[]) {
        return {
            get uri(): string {
                return 'file:///models/dir';
            },
            get exists(): boolean {
                return mockState.dirExists;
            },
            create: (options?: unknown) => {
                mockCreate(options);
            },
        };
    }
    return {
        File: Object.assign(FakeFile, {
            downloadFileAsync: (...args: unknown[]) => mockDownloadFileAsync(...args),
        }),
        Directory: FakeDirectory,
        Paths: { document: {}, cache: {} },
    };
});

jest.mock('fflate', () => ({
    unzipSync: (data: Uint8Array) => mockUnzipSync(data),
}));

function spec(overrides: Partial<ModelSpec> = {}): ModelSpec {
    return {
        id: 'test',
        kind: 'file',
        url: 'https://example.com/model.gguf',
        sha256: 'abc123',
        fileName: 'model.gguf',
        sizeBytes: 100,
        ...overrides,
    };
}

describe('verifyIntegrity', () => {
    it('accepts matching size and hash', () => {
        expect(verifyIntegrity(100, 100, 'abc123', 'abc123')).toBe(true);
    });

    it('accepts hash case-insensitively', () => {
        expect(verifyIntegrity(100, 100, 'ABC123', 'abc123')).toBe(true);
    });

    it('rejects a size mismatch', () => {
        expect(verifyIntegrity(99, 100, 'abc123', 'abc123')).toBe(false);
    });

    it('rejects a hash mismatch', () => {
        expect(verifyIntegrity(100, 100, 'wrong', 'abc123')).toBe(false);
    });

    it('skips the hash check when no expected hash is given', () => {
        expect(verifyIntegrity(100, 100, 'anything', '')).toBe(true);
    });

    it('skips the size check when no expected size is given', () => {
        expect(verifyIntegrity(100, undefined, 'abc123', 'abc123')).toBe(true);
    });
});

describe('ensureModel', () => {
    beforeEach(() => {
        mockState.fileExists = false;
        mockState.dirExists = false;
        mockState.fileSize = 100;
        mockDownloadFileAsync.mockResolvedValue(undefined);
        mockUnzipSync.mockReturnValue({});
        mockDigest.mockResolvedValue('abc123');
        mockWrite.mockResolvedValue(undefined);
        mockText.mockResolvedValue('abc123');
        mockBytes.mockResolvedValue(new Uint8Array());
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('throws when no download URL is configured', async () => {
        await expect(ensureModel(spec({ url: '' }))).rejects.toThrow('No download URL');
        expect(mockDownloadFileAsync).not.toHaveBeenCalled();
    });

    it('downloads a file and writes the marker', async () => {
        const result = await ensureModel(spec());

        expect(mockDownloadFileAsync).toHaveBeenCalledTimes(1);
        expect(mockDigest).toHaveBeenCalledWith('SHA-256');
        expect(mockWrite).toHaveBeenCalledWith('abc123');
        expect(result.uri).toBe('file:///models/file');
    });

    it('deletes the file and throws on a checksum mismatch', async () => {
        mockDigest.mockResolvedValue('wrong');

        await expect(ensureModel(spec())).rejects.toThrow('Integrity check failed');
        expect(mockDelete).toHaveBeenCalled();
    });

    it('reports download progress', async () => {
        type ProgressOptions = { onProgress?: (d: { bytesWritten: number; totalBytes: number }) => void };
        mockDownloadFileAsync.mockImplementation(async (_url, _dest, options) => {
            (options as ProgressOptions).onProgress?.({ bytesWritten: 50, totalBytes: 100 });
        });

        const onProgress = jest.fn();
        await ensureModel(spec(), onProgress);

        expect(onProgress).toHaveBeenCalledWith({ receivedBytes: 50, totalBytes: 100 });
    });

    it('extracts an archive and writes the marker', async () => {
        mockUnzipSync.mockReturnValue({ 'conf/model.conf': new Uint8Array([1, 2, 3]) });

        const result = await ensureModel(spec({ kind: 'archive', fileName: 'model-dir' }));

        expect(mockUnzipSync).toHaveBeenCalled();
        expect(mockWrite).toHaveBeenCalledWith(new Uint8Array([1, 2, 3]));
        expect(mockDelete).toHaveBeenCalled();
        expect(result.uri).toBe('file:///models/dir');
    });
});

describe('modelIsReady', () => {
    beforeEach(() => {
        mockState.fileExists = false;
        mockState.dirExists = false;
        mockText.mockResolvedValue('abc123');
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('is false when the model location is missing', async () => {
        await expect(modelIsReady(spec())).resolves.toBe(false);
    });

    it('is true when the marker matches', async () => {
        mockState.fileExists = true;
        await expect(modelIsReady(spec())).resolves.toBe(true);
    });
});
