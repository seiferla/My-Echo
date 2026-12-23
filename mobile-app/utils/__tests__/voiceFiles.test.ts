import { describe, expect, it } from '@jest/globals';
import { addFiles, MAX_FILE_BYTES, MAX_TOTAL_BYTES, PickedFile } from '../voiceFiles';

const MB = 1024 * 1024;
const file = (name: string, size?: number, uri = `file:///cache/${name}`): PickedFile => ({
    uri, name, size, mimeType: 'audio/mp4',
});
const names = (files: PickedFile[]) => files.map((f) => f.name);

describe('addFiles', () => {
    it('appends in the picked order without a hint', () => {
        const result = addFiles([file('a', 1)], [file('b', 2), file('c', 3)]);

        expect(names(result.files)).toEqual(['a', 'b', 'c']);
        expect(result.hint).toBeNull();
    });

    it('skips the same uri, and the same name and size under a new uri', () => {
        const current = [file('a', 1), file('b')];

        const result = addFiles(current, [file('a', 1, 'file:///new/a'), file('b'), file('a', 2, 'file:///other/a')]);

        expect(names(result.files)).toEqual(['a', 'b', 'a']);
        expect(result.hint).toBeNull();
    });

    it('keeps unknown sizes apart by uri', () => {
        expect(addFiles([file('a')], [file('a', undefined, 'file:///new/a')]).files).toHaveLength(2);
    });

    it('leaves out a file over 10 MB and names it', () => {
        const result = addFiles([], [file('gross.wav', MAX_FILE_BYTES + 1), file('ok', MAX_FILE_BYTES)]);

        expect(names(result.files)).toEqual(['ok']);
        expect(result.hint).toContain('höchstens 10 MB');
        expect(result.hint).toContain('gross.wav');
    });

    it('leaves out the files that would exceed 25 MB together', () => {
        const current = [file('a', 10 * MB), file('b', 10 * MB)];

        const result = addFiles(current, [file('c', 6 * MB), file('d', 5 * MB)]);

        expect(names(result.files)).toEqual(['a', 'b', 'd']);
        expect(result.files.reduce((sum, f) => sum + f.size!, 0)).toBe(MAX_TOTAL_BYTES);
        expect(result.hint).toContain('25 MB');
        expect(result.hint).toContain(': c');
    });

    it('accepts an unknown size', () => {
        expect(addFiles([], [file('a')])).toEqual({ files: [file('a')], hint: null });
    });

    it('keeps at most 5 files', () => {
        const result = addFiles([], ['1', '2', '3', '4', '5', '6'].map((n) => file(n, 1)));

        expect(result.files).toHaveLength(5);
        expect(result.hint).toContain('bis zu 5 Dateien');
    });

    it('collects all reasons in one hint', () => {
        const picked = [file('x', 11 * MB), file('a', 10 * MB), file('b', 10 * MB), file('c', 10 * MB),
            file('1', 1), file('2', 1), file('3', 1), file('4', 1)];

        const { hint } = addFiles([], picked);

        expect(hint).toContain('10 MB');
        expect(hint).toContain('25 MB');
        expect(hint).toContain('bis zu 5');
    });
});
