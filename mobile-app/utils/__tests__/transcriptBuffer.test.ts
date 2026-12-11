import { describe, expect, it } from '@jest/globals';
import { TranscriptBuffer } from '../transcriptBuffer';

describe('TranscriptBuffer', () => {
    it('joins pushed segments in order', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('Wie geht es dir?', 1000);
        buffer.push('Gut, danke.', 2000);
        expect(buffer.text(3000)).toBe('Wie geht es dir? Gut, danke.');
    });

    it('drops segments older than the 30s window', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('alt', 0);
        buffer.push('neu', 25_000);
        expect(buffer.text(30_001)).toBe('neu');
    });

    it('keeps segments exactly at the window edge', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('kante', 0);
        expect(buffer.text(30_000)).toBe('kante');
    });

    it('supports a custom window', () => {
        const buffer = new TranscriptBuffer(10_000);
        buffer.push('alt', 0);
        buffer.push('neu', 5_000);
        expect(buffer.text(10_001)).toBe('neu');
    });

    it('ignores empty and whitespace-only input', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('   ');
        buffer.push('');
        expect(buffer.size).toBe(0);
    });

    it('prunes in place on explicit prune', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('alt', 0);
        buffer.prune(30_001);
        expect(buffer.size).toBe(0);
    });

    it('uses the current time by default', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('hallo');
        expect(buffer.text()).toBe('hallo');
    });

    it('prunes using the current time by default', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('alt', Date.now() - 40_000);
        buffer.prune();
        expect(buffer.size).toBe(0);
    });

    it('clear() removes all segments', () => {
        const buffer = new TranscriptBuffer();
        buffer.push('Hallo', 1000);

        buffer.clear();

        expect(buffer.size).toBe(0);
    });
});
