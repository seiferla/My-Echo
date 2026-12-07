import { act, renderHook, waitFor } from '@testing-library/react-native';
import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { useFastMode } from '../speedMode';
import { storage } from '../storage';

jest.mock('../storage', () => ({
    storage: { getItem: jest.fn(), setItem: jest.fn() },
}));

const getItem = storage.getItem as jest.MockedFunction<typeof storage.getItem>;
const setItem = storage.setItem as jest.MockedFunction<typeof storage.setItem>;

beforeEach(() => {
    jest.resetAllMocks();
    getItem.mockResolvedValue(null);
    setItem.mockResolvedValue(undefined);
});

describe('useFastMode', () => {
    it('is fast by default', async () => {
        const { result } = await renderHook(() => useFastMode());

        expect(result.current[0]).toBe(true);
        await waitFor(() => expect(getItem).toHaveBeenCalledWith('myEchoFastMode'));
    });

    it('switches to eco after loading a stored "0"', async () => {
        getItem.mockResolvedValue('0');
        const { result } = await renderHook(() => useFastMode());

        await waitFor(() => expect(result.current[0]).toBe(false));
    });

    it.each(['1', null])('stays fast for stored %p', async (stored) => {
        getItem.mockResolvedValue(stored);
        const { result } = await renderHook(() => useFastMode());

        await waitFor(() => expect(getItem).toHaveBeenCalled());
        expect(result.current[0]).toBe(true);
    });

    it('update(false) sets eco and stores "0"', async () => {
        const { result } = await renderHook(() => useFastMode());

        await act(async () => {
            result.current[1](false);
        });

        expect(result.current[0]).toBe(false);
        expect(setItem).toHaveBeenCalledWith('myEchoFastMode', '0');
    });

    it('update(true) stores "1"', async () => {
        getItem.mockResolvedValue('0');
        const { result } = await renderHook(() => useFastMode());
        await waitFor(() => expect(result.current[0]).toBe(false));

        await act(async () => {
            result.current[1](true);
        });

        expect(result.current[0]).toBe(true);
        expect(setItem).toHaveBeenCalledWith('myEchoFastMode', '1');
    });

    it('does not throw when saving fails', async () => {
        setItem.mockRejectedValue(new Error('disk full'));
        const { result } = await renderHook(() => useFastMode());

        await act(async () => {
            expect(() => result.current[1](false)).not.toThrow();
        });

        expect(result.current[0]).toBe(false);
    });
});
