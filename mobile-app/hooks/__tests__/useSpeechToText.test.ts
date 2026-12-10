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

    it('appends finalized results to the transcript', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        const onResult = mockOnResult.mock.calls[0][0];
        await act(async () => {
            onResult('Wie geht es dir?');
        });
        await act(async () => {
            onResult('Gut, danke.');
        });

        expect(result.current.transcript).toBe('Wie geht es dir? Gut, danke.');
    });

    it('shows the partial result', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        const onPartialResult = mockOnPartialResult.mock.calls[0][0];
        await act(async () => {
            onPartialResult('Wie geht');
        });

        expect(result.current.partial).toBe('Wie geht');
    });

    it('surfaces recognition errors', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        const onError = mockOnError.mock.calls[0][0];
        await act(async () => {
            onError('boom');
        });

        expect(result.current.status).toBe('error');
        expect(result.current.error).toBe('boom');
    });

    it('surfaces start failures', async () => {
        mockStart.mockRejectedValue(new Error('mic denied'));
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        await act(async () => {
            await result.current.startListening();
        });

        expect(result.current.status).toBe('error');
        expect(result.current.error).toBe('mic denied');
    });

    it('unloads the model on unmount', async () => {
        const { result, unmount } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        unmount();

        expect(mockUnload).toHaveBeenCalled();
    });

    it('surfaces load failures', async () => {
        mockLoadModel.mockRejectedValue(new Error('load boom'));
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));

        await waitFor(() => expect(result.current.status).toBe('error'));
        expect(result.current.error).toBe('load boom');
    });

    it('stops listening and returns to ready', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        await act(async () => {
            await result.current.startListening();
        });
        await act(async () => {
            result.current.stopListening();
        });

        expect(mockStop).toHaveBeenCalled();
        expect(result.current.status).toBe('ready');
    });
});
