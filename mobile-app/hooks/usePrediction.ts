import { useCallback, useEffect, useRef, useState } from 'react';
import { completeSentence, loadCompletionModel, releaseCompletionModel, suggestReplies } from '../utils/llm';

export type PredictionStatus = 'idle' | 'loading' | 'ready' | 'error';

export function usePrediction(modelPath: string) {
    const [status, setStatus] = useState<PredictionStatus>('idle');
    const [error, setError] = useState<string | null>(null);
    const busyRef = useRef(false);

    useEffect(() => {
        if (!modelPath) {
            setStatus('idle');
            setError(null);
            return;
        }
        let alive = true;
        setStatus('loading');
        setError(null);
        loadCompletionModel({ modelPath })
            .then(() => {
                if (alive) setStatus('ready');
            })
            .catch((e: unknown) => {
                if (!alive) return;
                setError(e instanceof Error ? e.message : String(e));
                setStatus('error');
            });
        return () => {
            alive = false;
            void releaseCompletionModel();
        };
    }, [modelPath]);

    const predict = useCallback(async (prefix: string): Promise<string | null> => {
        const trimmed = prefix.trim();
        if (!trimmed || busyRef.current) return null;
        busyRef.current = true;
        try {
            return await completeSentence(trimmed);
        } catch {
            return null;
        } finally {
            busyRef.current = false;
        }
    }, []);

    const suggest = useCallback(async (contextText: string): Promise<string[] | null> => {
        const trimmed = contextText.trim();
        if (!trimmed || busyRef.current) return null;
        busyRef.current = true;
        try {
            return await suggestReplies(trimmed);
        } catch {
            return null;
        } finally {
            busyRef.current = false;
        }
    }, []);

    return { status, error, predict, suggest };
}
