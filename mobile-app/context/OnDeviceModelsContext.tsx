import React, { createContext, useContext, useMemo } from 'react';
import { useOnDeviceModels, type OnDeviceModels } from '../hooks/useOnDeviceModels';
import { useSpeechToText } from '../hooks/useSpeechToText';

type OnDeviceModelsContextType = OnDeviceModels & {
    /** Last ~30 s heard by the microphone. Only for prediction context, never shown or stored. */
    transcript: string;
};

const OnDeviceModelsContext = createContext<OnDeviceModelsContextType>({
    qwen3Path: null,
    voskPath: null,
    statuses: { qwen3: 'checking', voskDe: 'checking' },
    transcript: '',
});

/**
 * Downloads the on-device models in the background and listens (foreground only) once the
 * speech model is ready. Without the models everything works as before. Used in _layout.tsx.
 */
export function OnDeviceModelsProvider({
    enabled,
    children,
}: Readonly<{ enabled: boolean; children: React.ReactNode }>) {
    const models = useOnDeviceModels(enabled);
    // Mic denied or any error: the hook only sets a status, we do nothing with it.
    const { transcript } = useSpeechToText(enabled ? (models.voskPath ?? '') : '', true);
    const { qwen3Path, voskPath, statuses } = models;
    const value = useMemo(
        () => ({ qwen3Path, voskPath, statuses, transcript }),
        [qwen3Path, voskPath, statuses, transcript],
    );
    return <OnDeviceModelsContext.Provider value={value}>{children}</OnDeviceModelsContext.Provider>;
}

export function useOnDeviceModelsContext(): OnDeviceModelsContextType {
    return useContext(OnDeviceModelsContext);
}
