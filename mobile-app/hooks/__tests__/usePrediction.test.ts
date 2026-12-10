import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { usePrediction } from '../usePrediction';

const mockLoadCompletionModel = jest.fn<() => Promise<void>>();
const mockCompleteSentence = jest.fn<(prefix: string) => Promise<string>>();
const mockSuggestReplies = jest.fn<(input: string) => Promise<string[]>>();
const mockReleaseCompletionModel = jest.fn<() => Promise<void>>();

jest.mock('../../utils/llm', () => ({
    loadCompletionModel: () => mockLoadCompletionModel(),
    completeSentence: (prefix: string) => mockCompleteSentence(prefix),
    suggestReplies: (input: string) => mockSuggestReplies(input),
    releaseCompletionModel: () => mockReleaseCompletionModel(),
}));

describe('usePrediction', () => {
    beforeEach(() => {
        mockLoadCompletionModel.mockResolvedValue(undefined);
        mockCompleteSentence.mockResolvedValue('blau.');
        mockSuggestReplies.mockResolvedValue(['Ja.', 'Nein.']);
        mockReleaseCompletionModel.mockResolvedValue(undefined);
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

    it('suggests replies for a non-empty context', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        let replies: string[] | null = null;
        await act(async () => {
            replies = await result.current.suggest('Wie geht es dir?');
        });

        expect(mockSuggestReplies).toHaveBeenCalledWith('Wie geht es dir?');
        expect(replies).toEqual(['Ja.', 'Nein.']);
    });

    it('returns null when suggestions fail', async () => {
        const { result } = await renderHook(() => usePrediction('/models/qwen.gguf'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        mockSuggestReplies.mockRejectedValue(new Error('boom'));

        let replies: string[] | null = ['x'];
        await act(async () => {
            replies = await result.current.suggest('Wie geht es dir?');
        });

        expect(replies).toBeNull();
    });
});
