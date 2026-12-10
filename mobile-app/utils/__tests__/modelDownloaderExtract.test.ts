import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { strToU8, zipSync } from 'fflate';
import { extract } from '../modelDownloader';

const mockWritten = new Map<string, Uint8Array>();
let mockZipBytes: Uint8Array = new Uint8Array();

jest.mock('expo-file-system', () => {
    function join(parts: Array<string | { uri: string }>): string {
        return parts.map((p) => (typeof p === 'string' ? p : p.uri)).join('/');
    }

    function FakeFile(...parts: Array<string | { uri: string }>) {
        const uri = join(parts);
        return {
            get uri(): string {
                return uri;
            },
            get exists(): boolean {
                return false;
            },
            get size(): number {
                return 0;
            },
            create(): void {},
            async write(content: Uint8Array): Promise<void> {
                mockWritten.set(uri, content);
            },
            async bytes(): Promise<Uint8Array> {
                return mockZipBytes;
            },
            delete(): void {},
            async digest(): Promise<string> {
                return '';
            },
            async text(): Promise<string> {
                return '';
            },
        };
    }

    function FakeDirectory(...parts: Array<string | { uri: string }>) {
        return {
            get uri(): string {
                return join(parts);
            },
            get exists(): boolean {
                return false;
            },
            create(): void {},
        };
    }

    return {
        File: FakeFile,
        Directory: FakeDirectory,
        Paths: { document: {}, cache: {} },
    };
});

describe('extract (real fflate)', () => {
    beforeEach(() => {
        mockWritten.clear();
        mockZipBytes = zipSync({
            'conf/model.conf': strToU8('model=1'),
            'am/final.mdl': strToU8('final'),
        });
    });

    it('extracts nested files into the target directory', async () => {
        const zipFile = { bytes: async () => mockZipBytes } as unknown as Parameters<typeof extract>[0];
        const targetDir = { uri: '/models/vosk-de' } as unknown as Parameters<typeof extract>[1];

        await extract(zipFile, targetDir);

        expect(mockWritten.size).toBe(2);
        expect(mockWritten.get('/models/vosk-de/conf/model.conf')).toEqual(strToU8('model=1'));
        expect(mockWritten.get('/models/vosk-de/am/final.mdl')).toEqual(strToU8('final'));
    });

    it('skips directory entries', async () => {
        mockZipBytes = zipSync({
            'conf/': new Uint8Array(0),
            'conf/model.conf': strToU8('model=1'),
        });

        const zipFile = { bytes: async () => mockZipBytes } as unknown as Parameters<typeof extract>[0];
        const targetDir = { uri: '/models/vosk-de' } as unknown as Parameters<typeof extract>[1];

        await extract(zipFile, targetDir);

        expect(mockWritten.size).toBe(1);
        expect(mockWritten.get('/models/vosk-de/conf/model.conf')).toEqual(strToU8('model=1'));
    });
});
