import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { ensureModel, hasEnoughDiskSpace, modelIsReady, verifyIntegrity } from '../modelDownloader';
import type { ModelSpec } from '../modelConfig';

const mockState = {
    fileExists: false,
    dirExists: false,
    fileSize: 0,
    freeSpace: 10_000_000_000,
};
const mockDownloadFileAsync = jest.fn<(...args: unknown[]) => Promise<void>>();
const mockUnzipSync = jest.fn<(data: Uint8Array) => Record<string, Uint8Array>>();
const mockDigest = jest.fn<(algorithm: string) => Promise<string>>();
const mockWrite = jest.fn<(content: unknown) => Promise<void>>();
const mockCreate = jest.fn();
const mockDelete = jest.fn();
const mockMove = jest.fn();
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
            move: (...args: unknown[]) => {
                mockMove(...args);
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
            delete: () => {
                mockDelete();
            },
            move: (...args: unknown[]) => {
                mockMove(...args);
            },
        };
    }
    return {
        File: Object.assign(FakeFile, {
            downloadFileAsync: (...args: unknown[]) => mockDownloadFileAsync(...args),
        }),
        Directory: FakeDirectory,
        Paths: {
            document: {},
            cache: {},
            get availableDiskSpace(): number {
                return mockState.freeSpace;
            },
        },
    };
});

jest.mock(
    'fflate',
    () => ({
        unzipSync: (data: Uint8Array) => mockUnzipSync(data),
    }),
    { virtual: true },
);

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
        mockState.freeSpace = 10_000_000_000;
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

    it('downloads to a .part file, verifies it and moves it into place', async () => {
        const result = await ensureModel(spec());

        expect(mockDownloadFileAsync).toHaveBeenCalledTimes(1);
        expect(mockMove).toHaveBeenCalledTimes(1);
        expect(mockDigest).toHaveBeenCalledWith('SHA-256');
        expect(mockWrite).toHaveBeenCalledWith('abc123');
        expect(result.uri).toBe('file:///models/file');
    });

    it('leaves nothing behind on a checksum mismatch', async () => {
        mockDigest.mockResolvedValue('wrong');

        await expect(ensureModel(spec())).rejects.toThrow('Integrity check failed');
        expect(mockDelete).toHaveBeenCalled();
        expect(mockMove).not.toHaveBeenCalled();
        expect(mockWrite).not.toHaveBeenCalled();
    });

    it('fails early when there is not enough free disk space', async () => {
        mockState.freeSpace = 100;

        await expect(ensureModel(spec({ sizeBytes: 1_000_000 }))).rejects.toThrow('Not enough free storage');
        expect(mockDownloadFileAsync).not.toHaveBeenCalled();
    });

    it('refuses an empty checksum outside of development', async () => {
        const globals = globalThis as unknown as { __DEV__: boolean };
        globals.__DEV__ = false;
        try {
            await expect(ensureModel(spec({ sha256: '' }))).rejects.toThrow('No checksum');
            expect(mockDownloadFileAsync).not.toHaveBeenCalled();
        } finally {
            globals.__DEV__ = true;
        }
    });

    it('shares one download between parallel callers', async () => {
        let finish: () => void = () => {};
        mockDownloadFileAsync.mockImplementation(() => new Promise<void>((resolve) => (finish = () => resolve())));
        const onProgressA = jest.fn();

        const a = ensureModel(spec(), onProgressA);
        const b = ensureModel(spec());
        await new Promise<void>((resolve) => setImmediate(() => resolve()));
        finish();
        await Promise.all([a, b]);

        expect(mockDownloadFileAsync).toHaveBeenCalledTimes(1);
    });

    it('cancels the download when the signal is aborted and cleans up', async () => {
        mockDownloadFileAsync.mockImplementation(
            (_url, _dest, options) =>
                new Promise<void>((_resolve, reject) => {
                    const signal = (options as { signal: AbortSignal }).signal;
                    signal.addEventListener('abort', () => {
                        const error = new Error('aborted');
                        error.name = 'AbortError';
                        reject(error);
                    });
                }),
        );
        const controller = new AbortController();

        const promise = ensureModel(spec(), undefined, controller.signal);
        await new Promise<void>((resolve) => setImmediate(() => resolve()));
        controller.abort();

        await expect(promise).rejects.toThrow('aborted');
        expect(mockDelete).toHaveBeenCalled();
        expect(mockMove).not.toHaveBeenCalled();
    });

    it('starts a new download after a failed one', async () => {
        mockDownloadFileAsync.mockRejectedValueOnce(new Error('network'));

        await expect(ensureModel(spec())).rejects.toThrow('network');
        await ensureModel(spec());

        expect(mockDownloadFileAsync).toHaveBeenCalledTimes(2);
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

    it('removes the partial directory when extraction fails', async () => {
        mockUnzipSync.mockImplementation(() => {
            throw new Error('bad zip');
        });

        await expect(ensureModel(spec({ kind: 'archive', fileName: 'model-dir' }))).rejects.toThrow('bad zip');
        expect(mockDelete).toHaveBeenCalled();
        expect(mockMove).not.toHaveBeenCalled();
        expect(mockWrite).not.toHaveBeenCalled();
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

describe('hasEnoughDiskSpace', () => {
    afterEach(() => {
        mockState.freeSpace = 10_000_000_000;
    });

    it('is true when the size is unknown', () => {
        mockState.freeSpace = 0;
        expect(hasEnoughDiskSpace(spec({ sizeBytes: undefined }))).toBe(true);
    });

    it('needs 1.2x the size for a file', () => {
        mockState.freeSpace = 119;
        expect(hasEnoughDiskSpace(spec({ sizeBytes: 100 }))).toBe(false);
        mockState.freeSpace = 120;
        expect(hasEnoughDiskSpace(spec({ sizeBytes: 100 }))).toBe(true);
    });

    it('needs 2.5x the size for an archive', () => {
        mockState.freeSpace = 249;
        expect(hasEnoughDiskSpace(spec({ kind: 'archive', sizeBytes: 100 }))).toBe(false);
        mockState.freeSpace = 250;
        expect(hasEnoughDiskSpace(spec({ kind: 'archive', sizeBytes: 100 }))).toBe(true);
    });
});
