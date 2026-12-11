import { describe, expect, it } from '@jest/globals';
import { toNativePath } from '../modelPath';

describe('toNativePath', () => {
    it('returns plain paths unchanged', () => {
        expect(toNativePath('/data/model.gguf')).toBe('/data/model.gguf');
    });

    it('strips file:// and decodes percent-encoding', () => {
        expect(toNativePath('file:///data/my%20model.gguf')).toBe('/data/my model.gguf');
    });

    it('returns the raw path without file:// when decoding fails', () => {
        expect(toNativePath('file:///a%E0%A4%A')).toBe('/a%E0%A4%A');
    });
});
