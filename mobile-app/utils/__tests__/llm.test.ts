import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { createFakeStorage } from '../../test/fakeStorage';
import {
    buildWordPrompt,
    normalizeContext,
    completeSentence,
    CRASH_FLAG_KEY,
    CRASH_GUARD_MESSAGE,
    loadCompletionModel,
    parseWords,
    postProcess,
    predictWords,
    releaseCompletionModel,
    resetCrashGuard,
    stopCompletion,
} from '../llm';

type CompletionResult = { content?: string; text?: string };

const mockInitLlama = jest.fn<(...args: unknown[]) => Promise<unknown>>();
const mockCompletion = jest.fn<(...args: unknown[]) => Promise<CompletionResult>>();
const mockRelease = jest.fn<() => Promise<void>>();
const mockStopCompletion = jest.fn<() => Promise<void>>();
const mockStorage = createFakeStorage();

jest.mock(
    'llama.rn',
    () => ({
        initLlama: (...args: unknown[]) => mockInitLlama(...args),
    }),
    { virtual: true },
);
jest.mock('../storage', () => ({
    storage: {
        getItem: (key: string) => mockStorage.module.storage.getItem(key),
        setItem: (key: string, value: string) => mockStorage.module.storage.setItem(key, value),
        removeItem: (key: string) => mockStorage.module.storage.removeItem(key),
    },
}));

const MODEL_PATH = '/m.gguf';
const loadModel = () => loadCompletionModel({ modelPath: MODEL_PATH });
const mockCompletionContent = (content: string, text?: string) => mockCompletion.mockResolvedValue({ content, text });
const expectModelNotLoaded = async () => await expect(completeSentence('Der Himmel')).rejects.toThrow('Model not loaded');

const fakeContext = () => ({ completion: mockCompletion, release: mockRelease, stopCompletion: mockStopCompletion });

describe('postProcess', () => {
    it('trims the text', () => {
        expect(postProcess('  blau.  ', 'Der Himmel ist')).toBe('blau.');
    });

    it('removes a closed think block', () => {
        expect(postProcess('<think>\nhmm\n</think>\n\nblau.', 'x')).toBe('blau.');
    });

    it('removes an unclosed think block', () => {
        expect(postProcess('blau. <think>ich denke noch', 'x')).toBe('blau.');
    });

    it('removes a repeated prefix', () => {
        expect(postProcess('Der Himmel ist blau.', 'Der Himmel ist')).toBe('blau.');
    });

    it('keeps text that does not start with the prefix', () => {
        expect(postProcess('blau.', 'Der Himmel ist')).toBe('blau.');
    });

    it('returns an empty string for empty input', () => {
        expect(postProcess('', 'abc')).toBe('');
    });
});

describe('buildWordPrompt / parseWords', () => {
    it('ends the prompt with the trimmed prefix and an open word list', () => {
        const prompt = buildWordPrompt('  Ich möchte ein ');
        expect(prompt.endsWith('Satz: Ich möchte ein\nWörter:')).toBe(true);
    });

    it('is unchanged without context or with blank context', () => {
        const base = buildWordPrompt('Ich möchte');
        expect(buildWordPrompt('Ich möchte', '')).toBe(base);
        expect(buildWordPrompt('Ich möchte', '   ')).toBe(base);
        expect(base).not.toContain('Gesprächspartner');
    });

    it('adds the heard text just before the sentence', () => {
        const prompt = buildWordPrompt('Ich möchte', '  Was  möchtest du\ntrinken? ');
        expect(prompt.endsWith('Gesprächspartner sagte: Was möchtest du trinken?\nSatz: Ich möchte\nWörter:')).toBe(true);
    });

    it('keeps only the last 200 characters of long context, at a word start', () => {
        const long = Array.from({ length: 100 }, (_, i) => `wort${i}`).join(' ');
        const heard = normalizeContext(long);
        expect(heard.length).toBeLessThanOrEqual(200);
        expect(long.endsWith(heard)).toBe(true);
        expect(heard.startsWith('wort')).toBe(true);
    });

    it('parses up to 3 distinct words', () => {
        expect(parseWords(' Glas, Stück, glas, Bier, Wein')).toEqual(['Glas', 'Stück', 'Bier']);
    });

    it('uses only the first line and the first token of each entry', () => {
        expect(parseWords('Kaffee, heißen Tee.\nSatz: Foo')).toEqual(['Kaffee', 'heißen']);
    });

    it('ignores empty entries, punctuation and think blocks', () => {
        expect(parseWords('<think>x</think> , "Saft", ,')).toEqual(['Saft']);
    });

    it('respects n', () => {
        expect(parseWords('a, b, c', 2)).toEqual(['a', 'b']);
    });

    it('returns an empty list for empty text', () => {
        expect(parseWords('')).toEqual([]);
    });
});

describe('llm', () => {
    beforeEach(() => {
        mockInitLlama.mockReset();
        mockCompletion.mockReset();
        mockRelease.mockReset();
        mockStopCompletion.mockReset();
        mockStorage.clear();
        mockInitLlama.mockResolvedValue(fakeContext());
        mockRelease.mockResolvedValue(undefined);
        mockStopCompletion.mockResolvedValue(undefined);
    });

    afterEach(async () => {
        // Drop all remaining references so tests stay independent.
        for (let i = 0; i < 5; i += 1) await releaseCompletionModel();
        jest.clearAllMocks();
    });

    it('loads with safe defaults and a plain path', async () => {
        await loadCompletionModel({ modelPath: 'file:///models/qwen.gguf' });

        expect(mockInitLlama).toHaveBeenCalledWith(
            expect.objectContaining({ model: '/models/qwen.gguf', n_ctx: 512, use_mlock: false }),
        );
    });

    it('shares one load between parallel callers', async () => {
        await Promise.all([
            loadModel(),
            loadModel(),
            loadModel(),
        ]);
        await loadModel();

        expect(mockInitLlama).toHaveBeenCalledTimes(1);
    });

    it('releases only when the last user lets go', async () => {
        await loadModel();
        await loadModel();

        await releaseCompletionModel();
        expect(mockRelease).not.toHaveBeenCalled();

        await releaseCompletionModel();
        expect(mockRelease).toHaveBeenCalledTimes(1);
        await expectModelNotLoaded();
    });

    it('leaves no context when released during a running load', async () => {
        const loadPromise = loadModel();
        const releasePromise = releaseCompletionModel();
        await Promise.all([loadPromise, releasePromise]);

        expect(mockRelease).toHaveBeenCalledTimes(1);
        await expectModelNotLoaded();
    });

    it('throws when completing without a loaded model', async () => {
        await expectModelNotLoaded();
    });

    it('returns the cleaned completion and turns thinking off', async () => {
        mockCompletionContent('<think></think>\n  blau.  ');

        await loadModel();
        const result = await completeSentence('Der Himmel ist');

        expect(result).toBe('blau.');
        expect(mockCompletion).toHaveBeenCalledWith(expect.objectContaining({ enable_thinking: false }));
    });

    it('falls back to text when content is empty', async () => {
        mockCompletionContent('', '  hell. ');

        await loadModel();

        expect(await completeSentence('Der Himmel ist')).toBe('hell.');
    });

    it('predicts distinct next words', async () => {
        mockCompletionContent(' Glas, Stück, Glas, Bier');

        await loadModel();

        expect(await predictWords('Ich möchte ein')).toEqual(['Glas', 'Stück', 'Bier']);
        expect(mockCompletion).toHaveBeenCalledWith(
            expect.objectContaining({ prompt: expect.stringContaining('Satz: Ich möchte ein') }),
        );
    });

    it('puts the context into the word prompt', async () => {
        mockCompletion.mockResolvedValue({ content: 'Kaffee' });

        await loadCompletionModel({ modelPath: '/m.gguf' });
        await predictWords('Ich möchte', 3, 'Was möchtest du trinken?');

        expect(mockCompletion).toHaveBeenCalledWith(
            expect.objectContaining({ prompt: expect.stringContaining('Gesprächspartner sagte: Was möchtest du trinken?') }),
        );
    });

    it('stopCompletion stops the running job and never throws', async () => {
        await loadModel();
        mockStopCompletion.mockRejectedValue(new Error('nothing running'));

        await expect(stopCompletion()).resolves.toBeUndefined();
        expect(mockStopCompletion).toHaveBeenCalled();
    });

    describe('crash guard', () => {
        it('clears the flag after a successful load', async () => {
            await loadModel();

            expect(mockStorage.items.has(CRASH_FLAG_KEY)).toBe(false);
        });

        it('clears the flag when initLlama throws a JS error', async () => {
            mockInitLlama.mockRejectedValueOnce(new Error('bad file'));

            await expect(loadModel()).rejects.toThrow('bad file');
            expect(mockStorage.items.has(CRASH_FLAG_KEY)).toBe(false);
        });

        it('sets the flag while initLlama runs', async () => {
            let flagDuringInit: string | undefined;
            mockInitLlama.mockImplementation(async () => {
                flagDuringInit = mockStorage.items.get(CRASH_FLAG_KEY);
                return fakeContext();
            });

            await loadModel();

            expect(flagDuringInit).toBe('1');
        });

        it('skips loading when a flag is left over, until it is reset', async () => {
            mockStorage.items.set(CRASH_FLAG_KEY, '1');

            await expect(loadModel()).rejects.toThrow(CRASH_GUARD_MESSAGE);
            expect(mockInitLlama).not.toHaveBeenCalled();

            await resetCrashGuard();
            await loadModel();
            expect(mockInitLlama).toHaveBeenCalledTimes(1);
        });
    });
});
