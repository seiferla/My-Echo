import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { PermissionsAndroid, Platform } from 'react-native';
import { useSpeechToText } from '../useSpeechToText';

type Subscription = { remove: () => void };

const mockLoadModel = jest.fn<(path: string) => Promise<void>>();
const mockStart = jest.fn<() => Promise<void>>();
const mockStop = jest.fn();
const mockUnload = jest.fn();
const mockOnPartialResult = jest.fn<(cb: (text: string) => void) => Subscription>();
const mockOnResult = jest.fn<(cb: (text: string) => void) => Subscription>();
const mockOnError = jest.fn<(cb: (e: string) => void) => Subscription>();

jest.mock(
    'react-native-vosk',
    () => ({
        loadModel: (path: string) => mockLoadModel(path),
        start: () => mockStart(),
        stop: () => mockStop(),
        unload: () => mockUnload(),
        onPartialResult: (cb: (text: string) => void) => mockOnPartialResult(cb),
        onResult: (cb: (text: string) => void) => mockOnResult(cb),
        onError: (cb: (e: string) => void) => mockOnError(cb),
    }),
    { virtual: true },
);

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

    it('strips the file:// prefix from the model path', async () => {
        const { result } = await renderHook(() => useSpeechToText('file:///data/models/vosk-de'));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(mockLoadModel).toHaveBeenCalledWith('/data/models/vosk-de');
    });

    it('stops before it unloads on unmount', async () => {
        const order: string[] = [];
        mockStop.mockImplementation(() => order.push('stop'));
        mockUnload.mockImplementation(() => order.push('unload'));
        const { result, unmount } = await renderHook(() => useSpeechToText('/models/vosk-de'));
        await waitFor(() => expect(result.current.status).toBe('ready'));

        await unmount();

        expect(order).toEqual(['stop', 'unload']);
        mockStop.mockReset();
        mockUnload.mockReset();
    });

    it('listens on its own when active and stops when paused', async () => {
        const { result, rerender } = await renderHook(
            ({ active }: { active: boolean }) => useSpeechToText('/models/vosk-de', active),
            { initialProps: { active: true } },
        );

        await waitFor(() => expect(result.current.status).toBe('listening'));
        expect(mockStart).toHaveBeenCalledTimes(1);

        await rerender({ active: false });

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(mockStop).toHaveBeenCalled();
    });

    it('does not listen by default', async () => {
        const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));

        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(mockStart).not.toHaveBeenCalled();
    });

    describe('Android microphone permission', () => {
        const originalOs = Platform.OS;

        beforeEach(() => {
            Platform.OS = 'android';
        });

        afterEach(() => {
            Platform.OS = originalOs;
            jest.restoreAllMocks();
        });

        it('sets status denied and does not start when the permission is denied', async () => {
            jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue(PermissionsAndroid.RESULTS.DENIED);
            const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
            await waitFor(() => expect(result.current.status).toBe('ready'));

            await act(async () => {
                await result.current.startListening();
            });

            expect(result.current.status).toBe('denied');
            expect(result.current.error).toContain('Mikrofon');
            expect(mockStart).not.toHaveBeenCalled();
        });

        it('starts when the permission is granted', async () => {
            const request = jest
                .spyOn(PermissionsAndroid, 'request')
                .mockResolvedValue(PermissionsAndroid.RESULTS.GRANTED);
            const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
            await waitFor(() => expect(result.current.status).toBe('ready'));

            await act(async () => {
                await result.current.startListening();
            });

            expect(request).toHaveBeenCalledWith(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO);
            expect(result.current.status).toBe('listening');
        });
    });

    describe('30 second window', () => {
        beforeEach(() => {
            jest.useFakeTimers();
        });

        afterEach(() => {
            jest.useRealTimers();
        });

        it('empties the transcript after the window, even without new speech', async () => {
            const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
            await act(async () => {
                await jest.advanceTimersByTimeAsync(0);
            });
            expect(result.current.status).toBe('ready');

            const onResult = mockOnResult.mock.calls[0][0];
            await act(async () => {
                onResult('Wie geht es dir?');
            });
            expect(result.current.transcript).toBe('Wie geht es dir?');

            await act(async () => {
                await jest.advanceTimersByTimeAsync(36_000);
            });

            expect(result.current.transcript).toBe('');
        });

        it('clears the transcript on stop', async () => {
            const { result } = await renderHook(() => useSpeechToText('/models/vosk-de'));
            await act(async () => {
                await jest.advanceTimersByTimeAsync(0);
            });
            const onResult = mockOnResult.mock.calls[0][0];
            await act(async () => {
                onResult('Hallo');
            });

            await act(async () => {
                result.current.stopListening();
            });

            expect(result.current.transcript).toBe('');
        });
    });
});
