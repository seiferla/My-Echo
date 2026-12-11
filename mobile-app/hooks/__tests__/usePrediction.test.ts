import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { usePrediction } from '../usePrediction';

const mockLoadCompletionModel = jest.fn<() => Promise<void>>();
const mockCompleteSentence = jest.fn<(prefix: string) => Promise<string>>();
const mockReleaseCompletionModel = jest.fn<() => Promise<void>>();
const mockPredictWords = jest.fn<(prefix: string, n?: number) => Promise<string[]>>();
const mockStopCompletion = jest.fn<() => Promise<void>>();
const mockResetCrashGuard = jest.fn<() => Promise<void>>();

jest.mock('../../utils/llm', () => ({
    loadCompletionModel: () => mockLoadCompletionModel(),
    completeSentence: (prefix: string) => mockCompleteSentence(prefix),
    releaseCompletionModel: () => mockReleaseCompletionModel(),
    predictWords: (prefix: string, n?: number) => mockPredictWords(prefix, n),
    stopCompletion: () => mockStopCompletion(),
    resetCrashGuard: () => mockResetCrashGuard(),
}));

describe('usePrediction', () => {
    beforeEach(() => {
        mockLoadCompletionModel.mockResolvedValue(undefined);
        mockCompleteSentence.mockResolvedValue('blau.');
        mockReleaseCompletionModel.mockResolvedValue(undefined);
        mockPredictWords.mockResolvedValue(['Glas']);
        mockStopCompletion.mockResolvedValue(undefined);
        mockResetCrashGuard.mockResolvedValue(undefined);
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('loads the model and reaches ready state', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(mockLoadCompletionModel).toHaveBeenCalledTimes(1);
    });

    it('stays idle without a model path', async () => {
        const { result } = await renderHook(() => usePrediction(''));

        expect(result.current.status).toBe('idle');
        expect(mockLoadCompletionModel).not.toHaveBeenCalled();
    });

    it('returns the completion for a non-empty prefix', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        let completion: string | null = '';
        await act(async () => {
            completion = await result.current.predict('Der Himmel ist');
        });

        expect(mockCompleteSentence).toHaveBeenCalledWith('Der Himmel ist');
        expect(completion).toBe('blau.');
    });

    it('returns null for an empty prefix without calling the model', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        let completion: string | null = 'x';
        await act(async () => {
            completion = await result.current.predict('   ');
        });

        expect(completion).toBeNull();
        expect(mockCompleteSentence).not.toHaveBeenCalled();
    });

    it('releases the model on unmount', async () => {
        const { unmount } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(mockLoadCompletionModel).toHaveBeenCalled());

        unmount();

        expect(mockReleaseCompletionModel).toHaveBeenCalled();
    });

    it('surfaces a load failure as error state', async () => {
        mockLoadCompletionModel.mockRejectedValue(new Error('load failed'));

        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));

        await waitFor(() => expect(result.current.status).toBe('error'));
        expect(result.current.error).toBe('load failed');
    });

    it('returns null when completion fails', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        mockCompleteSentence.mockRejectedValue(new Error('boom'));

        let completion: string | null = 'x';
        await act(async () => {
            completion = await result.current.predict('Der Himmel ist');
        });

        expect(completion).toBeNull();
    });

    it('predicts words', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        let words: string[] | null = null;
        await act(async () => {
            words = await result.current.predictWords('Ich möchte ein');
        });

        expect(words).toEqual(['Glas']);
        expect(mockPredictWords).toHaveBeenCalledWith('Ich möchte ein', 3);
    });

    it('latest wins: the last prefix always gets a result, older ones are dropped', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        const resolvers: Array<(w: string[]) => void> = [];
        mockPredictWords.mockImplementation(() => new Promise<string[]>((resolve) => resolvers.push(resolve)));

        let first: Promise<string[] | null> = Promise.resolve(null);
        let second: Promise<string[] | null> = Promise.resolve(null);
        let third: Promise<string[] | null> = Promise.resolve(null);
        await act(async () => {
            first = result.current.predictWords('a');
            second = result.current.predictWords('ab');
            third = result.current.predictWords('abc');
        });

        // Only the first job started, the running job was asked to stop.
        expect(mockPredictWords).toHaveBeenCalledTimes(1);
        expect(mockStopCompletion).toHaveBeenCalled();

        await act(async () => {
            resolvers[0](['stale']);
        });
        await waitFor(() => expect(mockPredictWords).toHaveBeenCalledTimes(2));
        expect(mockPredictWords).toHaveBeenLastCalledWith('abc', 3);
        await act(async () => {
            resolvers[1](['fresh']);
        });

        expect(await first).toBeNull();
        expect(await second).toBeNull();
        expect(await third).toEqual(['fresh']);
    });

    it('reset clears the crash guard and reloads the model', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        await act(async () => {
            await result.current.reset();
        });

        expect(mockResetCrashGuard).toHaveBeenCalled();
        await waitFor(() => expect(mockLoadCompletionModel).toHaveBeenCalledTimes(2));
    });
});
