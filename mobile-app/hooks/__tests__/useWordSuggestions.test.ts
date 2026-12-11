import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook } from '@testing-library/react-native';
import { appendWord, useWordSuggestions } from '../useWordSuggestions';

const mockPredict = jest.fn<(prefix: string, n?: number, context?: string) => Promise<string[] | null>>();

describe('appendWord', () => {
    it('adds the word and a trailing space', () => {
        expect(appendWord('Ich möchte', 'ein')).toBe('Ich möchte ein ');
    });

    it('does not double the space', () => {
        expect(appendWord('Ich möchte ', 'ein')).toBe('Ich möchte ein ');
    });

    it('works for empty text', () => {
        expect(appendWord('', 'Hallo')).toBe('Hallo ');
    });
});

describe('useWordSuggestions', () => {
    beforeEach(() => {
        jest.useFakeTimers();
        mockPredict.mockResolvedValue(['Glas', 'Stück', 'Bier']);
    });

    afterEach(() => {
        jest.useRealTimers();
        jest.clearAllMocks();
    });

    it('waits 300 ms and predicts only once for fast typing', async () => {
        const { result, rerender } = await renderHook(
            ({ text }: { text: string }) => useWordSuggestions(text, true, mockPredict),
            { initialProps: { text: 'Ich' } },
        );
        await rerender({ text: 'Ich m' });
        await rerender({ text: 'Ich möchte' });
        await act(async () => {
            jest.advanceTimersByTime(299);
        });
        expect(mockPredict).not.toHaveBeenCalled();
        await act(async () => {
            jest.advanceTimersByTime(1);
        });
        expect(mockPredict).toHaveBeenCalledTimes(1);
        expect(mockPredict).toHaveBeenCalledWith('Ich möchte', 3, undefined);
        expect(result.current).toEqual(['Glas', 'Stück', 'Bier']);
    });

    it('passes the context when there is one', async () => {
        await renderHook(() => useWordSuggestions('Ich', true, mockPredict, 'Was trinkst du?'));
        await act(async () => {
            jest.advanceTimersByTime(300);
        });
        expect(mockPredict).toHaveBeenCalledWith('Ich', 3, 'Was trinkst du?');
    });

    it('is empty and never predicts when the model is missing', async () => {
        const { result } = await renderHook(() => useWordSuggestions('Ich', false, mockPredict));
        await act(async () => {
            jest.advanceTimersByTime(1000);
        });
        expect(mockPredict).not.toHaveBeenCalled();
        expect(result.current).toEqual([]);
    });

    it('is empty for empty text', async () => {
        const { result } = await renderHook(() => useWordSuggestions('  ', true, mockPredict));
        await act(async () => {
            jest.advanceTimersByTime(1000);
        });
        expect(mockPredict).not.toHaveBeenCalled();
        expect(result.current).toEqual([]);
    });

    it('hides the chips silently on an error', async () => {
        mockPredict.mockRejectedValue(new Error('boom'));
        const { result } = await renderHook(() => useWordSuggestions('Ich', true, mockPredict));
        await act(async () => {
            jest.advanceTimersByTime(300);
        });
        expect(result.current).toEqual([]);
    });
});
