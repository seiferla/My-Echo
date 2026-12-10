import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, PermissionsAndroid, Platform } from 'react-native';
import { loadModel, onError, onPartialResult, onResult, start, stop, unload } from 'react-native-vosk';
import { toNativePath } from '../utils/modelPath';
import { TranscriptBuffer } from '../utils/transcriptBuffer';

export type SttStatus = 'idle' | 'loading' | 'ready' | 'listening' | 'denied' | 'error';

const PRUNE_INTERVAL_MS = 5_000;
export const MIC_DENIED_MESSAGE = 'Ohne Mikrofon-Zugriff kann die Spracherkennung nicht zuhören.';

async function requestMicPermission(): Promise<boolean> {
    if (Platform.OS !== 'android') return true;
    const result = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO);
    return result === PermissionsAndroid.RESULTS.GRANTED;
}

/**
 * On-device speech to text. The text stays in RAM only and only the last 30 seconds are kept.
 * With active = true it listens continuously, but only while the app is in the foreground.
 */
export function useSpeechToText(modelPath: string, active = false) {
    const [status, setStatus] = useState<SttStatus>('idle');
    const [partial, setPartial] = useState('');
    const [transcript, setTranscript] = useState('');
    const [error, setError] = useState<string | null>(null);
    const [foreground, setForeground] = useState(AppState.currentState !== 'background');
    const subsRef = useRef<Array<{ remove: () => void }>>([]);
    const bufferRef = useRef(new TranscriptBuffer());
    const mountedRef = useRef(true);
    const autoStartedRef = useRef(false);

    useEffect(() => {
        mountedRef.current = true;
        return () => {
            mountedRef.current = false;
        };
    }, []);

    useEffect(() => {
        const sub = AppState.addEventListener('change', (state) => setForeground(state === 'active'));
        return () => sub.remove();
    }, []);

    useEffect(() => {
        if (!modelPath) {
            setStatus('idle');
            setError(null);
            return;
        }
        let alive = true;
        const buffer = bufferRef.current;
        setStatus('loading');
        setError(null);
        loadModel(toNativePath(modelPath))
            .then(() => {
                if (!alive) return;
                setStatus('ready');
                subsRef.current = [
                    onPartialResult((text: string) => {
                        if (alive) setPartial(text);
                    }),
                    onResult((text: string) => {
                        if (!alive) return;
                        buffer.push(text);
                        setPartial('');
                        setTranscript(buffer.text());
                    }),
                    onError((e: unknown) => {
                        if (!alive) return;
                        setError(String(e));
                        setStatus('error');
                    }),
                ];
            })
            .catch((e: unknown) => {
                if (!alive) return;
                setError(e instanceof Error ? e.message : String(e));
                setStatus('error');
            });
        // Drop old words even when nothing new is said.
        const timer = setInterval(() => {
            buffer.prune();
            setTranscript(buffer.text());
        }, PRUNE_INTERVAL_MS);
        return () => {
            alive = false;
            clearInterval(timer);
            subsRef.current.forEach((s) => s.remove());
            subsRef.current = [];
            buffer.clear();
            // Stop the recorder before the model is freed.
            try {
                stop();
            } catch {
                // Was not listening.
            }
            unload();
        };
    }, [modelPath]);

    const startListening = useCallback(async () => {
        try {
            if (!(await requestMicPermission())) {
                if (!mountedRef.current) return;
                setError(MIC_DENIED_MESSAGE);
                setStatus('denied');
                return;
            }
            await start();
            if (mountedRef.current) setStatus('listening');
        } catch (e) {
            if (!mountedRef.current) return;
            setError(e instanceof Error ? e.message : String(e));
            setStatus('error');
        }
    }, []);

    const stopListening = useCallback(() => {
        stop();
        bufferRef.current.clear();
        setTranscript('');
        setPartial('');
        setStatus('ready');
    }, []);

    const shouldListen = active && foreground;
    useEffect(() => {
        if (status === 'ready' && shouldListen) {
            autoStartedRef.current = true;
            void startListening();
        } else if (status === 'listening' && !shouldListen && autoStartedRef.current) {
            // Only undo what active started, a manual start() stays under manual control.
            autoStartedRef.current = false;
            stopListening();
        }
    }, [status, shouldListen, startListening, stopListening]);

    return { status, partial, transcript, error, startListening, stopListening };
}
