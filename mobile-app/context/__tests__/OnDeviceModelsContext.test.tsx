import { afterEach, describe, expect, it, jest } from '@jest/globals';
import React from 'react';
import { renderHook } from '@testing-library/react-native';
import { OnDeviceModelsProvider, useOnDeviceModelsContext } from '../OnDeviceModelsContext';
import type { OnDeviceModels } from '../../hooks/useOnDeviceModels';

const mockUseOnDeviceModels = jest.fn<(enabled?: boolean) => OnDeviceModels>();
const mockUseSpeechToText = jest.fn<(path: string, active?: boolean) => { transcript: string }>();

jest.mock('../../hooks/useOnDeviceModels', () => ({
    useOnDeviceModels: (enabled?: boolean) => mockUseOnDeviceModels(enabled),
}));
jest.mock('../../hooks/useSpeechToText', () => ({
    useSpeechToText: (path: string, active?: boolean) => mockUseSpeechToText(path, active),
}));

const READY: OnDeviceModels = {
    qwen3Path: 'file:///q.gguf',
    voskPath: 'file:///vosk',
    statuses: { qwen3: 'ready', voskDe: 'ready' },
};

function renderContext(enabled: boolean) {
    return renderHook(() => useOnDeviceModelsContext(), {
        wrapper: ({ children }: { children: React.ReactNode }) => (
            <OnDeviceModelsProvider enabled={enabled}>{children}</OnDeviceModelsProvider>
        ),
    });
}

describe('OnDeviceModelsProvider', () => {
    afterEach(() => {
        jest.clearAllMocks();
    });

    it('has safe defaults without a provider', async () => {
        const { result } = await renderHook(() => useOnDeviceModelsContext());

        expect(result.current).toEqual({
            qwen3Path: null,
            voskPath: null,
            statuses: { qwen3: 'checking', voskDe: 'checking' },
            transcript: '',
        });
    });

    it('exposes paths, statuses and transcript when enabled', async () => {
        mockUseOnDeviceModels.mockReturnValue(READY);
        mockUseSpeechToText.mockReturnValue({ transcript: 'hallo welt' });

        const { result } = await renderContext(true);

        expect(mockUseOnDeviceModels).toHaveBeenCalledWith(true);
        expect(mockUseSpeechToText).toHaveBeenCalledWith('file:///vosk', true);
        expect(result.current).toEqual({ ...READY, transcript: 'hallo welt' });
    });

    it('passes an empty model path to speech-to-text when disabled (no session)', async () => {
        mockUseOnDeviceModels.mockReturnValue({
            qwen3Path: null,
            voskPath: null,
            statuses: { qwen3: 'checking', voskDe: 'checking' },
        });
        mockUseSpeechToText.mockReturnValue({ transcript: '' });

        await renderContext(false);

        expect(mockUseOnDeviceModels).toHaveBeenCalledWith(false);
        expect(mockUseSpeechToText).toHaveBeenCalledWith('', true);
    });

    it('uses an empty path while the speech model is not ready', async () => {
        mockUseOnDeviceModels.mockReturnValue({ ...READY, voskPath: null });
        mockUseSpeechToText.mockReturnValue({ transcript: '' });

        await renderContext(true);

        expect(mockUseSpeechToText).toHaveBeenCalledWith('', true);
    });
});
