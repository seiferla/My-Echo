import { useEffect, useRef, useState } from 'react';
import { loadModel, onError, onPartialResult, onResult, start, stop, unload } from 'react-native-vosk';
import { TranscriptBuffer } from '../utils/transcriptBuffer';

export type SttStatus = 'idle' | 'loading' | 'ready' | 'listening' | 'error';

export function useSpeechToText(modelPath: string) {
    const [status, setStatus] = useState<SttStatus>('idle');
    const [partial, setPartial] = useState('');
    const [transcript, setTranscript] = useState('');
    const [error, setError] = useState<string | null>(null);
    const subsRef = useRef<Array<{ remove: () => void }>>([]);
    const bufferRef = useRef(new TranscriptBuffer());

    useEffect(() => {
        if (!modelPath) {
            setStatus('idle');
            setError(null);
            return;
        }
        let alive = true;
        setStatus('loading');
        setError(null);
        loadModel(modelPath)
            .then(() => {
                if (!alive) return;
                setStatus('ready');
                subsRef.current = [
                    onPartialResult((text) => {
                        if (alive) setPartial(text);
                    }),
                    onResult((text) => {
                        if (!alive) return;
                        bufferRef.current.push(text);
                        setPartial('');
                        setTranscript(bufferRef.current.text());
                    }),
                    onError((e) => {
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
        return () => {
            alive = false;
            subsRef.current.forEach((s) => s.remove());
            subsRef.current = [];
            unload();
        };
    }, [modelPath]);

    const startListening = async () => {
        try {
            await start();
            setStatus('listening');
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
            setStatus('error');
        }
    };

    const stopListening = () => {
        stop();
        setStatus('ready');
    };

    return { status, partial, transcript, error, startListening, stopListening };
}
