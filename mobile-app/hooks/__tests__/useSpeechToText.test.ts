import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { useSpeechToText } from '../useSpeechToText';

type Subscription = { remove: () => void };

const mockLoadModel = jest.fn<(path: string) => Promise<void>>();
const mockStart = jest.fn<() => Promise<void>>();
const mockStop = jest.fn();
const mockUnload = jest.fn();
const mockOnPartialResult = jest.fn<(cb: (text: string) => void) => Subscription>();
const mockOnResult = jest.fn<(cb: (text: string) => void) => Subscription>();
const mockOnError = jest.fn<(cb: (e: string) => void) => Subscription>();

jest.mock('react-native-vosk', () => ({
    loadModel: (path: string) => mockLoadModel(path),
    start: () => mockStart(),
    stop: () => mockStop(),
    unload: () => mockUnload(),
    onPartialResult: (cb: (text: string) => void) => mockOnPartialResult(cb),
    onResult: (cb: (text: string) => void) => mockOnResult(cb),
    onError: (cb: (e: string) => void) => mockOnError(cb),
}));

const noopSub = (): Subscription => ({ remove: jest.fn() });

describe('useSpeechToText', () => {
    beforeEach(() => {
        mockLoadModel.mockResolvedValue(undefined);
        mockStart.mockResolvedValue(undefined);
        mockOnPartialResult.mockReturnValue(noopSub());
        mockOnResult.mockReturnValue(noopSub());
        mockOnError.mockReturnValue(noopSub());
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('loads the model and reaches ready state', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(mockLoadModel).toHaveBeenCalledWith('/models/vosk-de');
    });

    it('stays idle without a model path', async () => {
        const { result } = await renderHook(() => useSpeechToText(''));

        expect(result.current.status).toBe('idle');
        expect(mockLoadModel).not.toHaveBeenCalled();
    });

    it('starts listening and switches to listening state', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        await act(async () => {
            await result.current.startListening();
        });

        expect(result.current.status).toBe('listening');
        expect(mockStart).toHaveBeenCalledTimes(1);
    });

    it('unloads the model on unmount', async () => {
        const { result, unmount } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        unmount();

        expect(mockUnload).toHaveBeenCalled();
    });
});
