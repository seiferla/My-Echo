import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { completeSentence, loadCompletionModel, releaseCompletionModel } from '../llm';

type CompletionResult = { content?: string; text?: string };

const mockInitLlama = jest.fn<(...args: unknown[]) => Promise<{ completion: jest.Mock; release: jest.Mock }>>();
const mockCompletion = jest.fn<(...args: unknown[]) => Promise<CompletionResult>>();
const mockRelease = jest.fn<() => Promise<void>>();

jest.mock('llama.rn', () => ({
    initLlama: (...args: unknown[]) => mockInitLlama(...args),
}));

describe('llm', () => {
    beforeEach(() => {
        mockInitLlama.mockReset();
        mockCompletion.mockReset();
        mockRelease.mockReset();
        mockInitLlama.mockResolvedValue({ completion: mockCompletion, release: mockRelease });
    });

    afterEach(async () => {
        await releaseCompletionModel();
        jest.clearAllMocks();
    });

    it('loads the model only once', async () => {
        await loadCompletionModel({ modelPath: '/models/qwen.gguf' });
        await loadCompletionModel({ modelPath: '/models/qwen.gguf' });

        expect(mockInitLlama).toHaveBeenCalledTimes(1);
        expect(mockInitLlama).toHaveBeenCalledWith(
            expect.objectContaining({ model: '/models/qwen.gguf', n_ctx: 1024 }),
        );
    });

    it('throws when completing without a loaded model', async () => {
        await expect(completeSentence('Der Himmel')).rejects.toThrow('Model not loaded');
    });

    it('returns the trimmed completion', async () => {
        mockCompletion.mockResolvedValue({ content: '  blau.  ' });

        await loadCompletionModel({ modelPath: '/models/qwen.gguf' });
        const result = await completeSentence('Der Himmel ist');

        expect(mockCompletion).toHaveBeenCalledTimes(1);
        expect(result).toBe('blau.');
    });

    it('falls back to text when content is empty', async () => {
        mockCompletion.mockResolvedValue({ content: '', text: '  hell. ' });

        await loadCompletionModel({ modelPath: '/models/qwen.gguf' });
        const result = await completeSentence('Der Himmel ist');

        expect(result).toBe('hell.');
    });

    it('releases the loaded model', async () => {
        await loadCompletionModel({ modelPath: '/models/qwen.gguf' });
        await releaseCompletionModel();

        expect(mockRelease).toHaveBeenCalledTimes(1);
        await expect(completeSentence('Der Himmel')).rejects.toThrow('Model not loaded');
    });
});
