import { useCallback, useEffect, useRef, useState } from 'react';
import {
    completeSentence,
    loadCompletionModel,
    predictWords as predictWordsRaw,
    releaseCompletionModel,
    resetCrashGuard,
    stopCompletion,
} from '../utils/llm';

export type PredictionStatus = 'idle' | 'loading' | 'ready' | 'error';

type Job = {
    id: number;
    run: () => Promise<unknown>;
    resolve: (value: never) => void;
};

export function usePrediction(modelPath: string) {
    const [status, setStatus] = useState<PredictionStatus>('idle');
    const [error, setError] = useState<string | null>(null);
    const [attempt, setAttempt] = useState(0);
    const latestIdRef = useRef(0);
    const pendingRef = useRef<Job | null>(null);
    const runningRef = useRef(false);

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
            // Nobody is waiting for the open request anymore.
            pendingRef.current?.resolve(null as never);
            pendingRef.current = null;
            void releaseCompletionModel();
        };
    }, [modelPath, attempt]);

    // Latest wins: only the newest request is kept. A running job is asked to stop,
    // its (partial) result is dropped, and the newest request runs next.
    const pump = useCallback(async () => {
        runningRef.current = true;
        // Recursive helper: one job per call, then the next pending (newest) job.
        const runNext = async (): Promise<void> => {
            const job = pendingRef.current;
            if (!job) return;
            pendingRef.current = null;
            try {
                const value = await job.run();
                job.resolve((job.id === latestIdRef.current ? value : null) as never);
            } catch {
                job.resolve(null as never);
            }
            return runNext();
        };
        try {
            await runNext();
        } finally {
            runningRef.current = false;
        }
    }, []);

    const enqueue = useCallback(
        <T,>(run: () => Promise<T>): Promise<T | null> =>
            new Promise<T | null>((resolve) => {
                latestIdRef.current += 1;
                pendingRef.current?.resolve(null as never);
                pendingRef.current = { id: latestIdRef.current, run, resolve: resolve as (value: never) => void };
                if (runningRef.current) void stopCompletion();
                else void pump();
            }),
        [pump],
    );

    const predict = useCallback(
        async (prefix: string): Promise<string | null> => {
            const trimmed = prefix.trim();
            if (!trimmed) return null;
            return enqueue(() => completeSentence(trimmed));
        },
        [enqueue],
    );

    const predictWords = useCallback(
        async (prefix: string, n = 3, context?: string): Promise<string[] | null> => {
            const trimmed = prefix.trim();
            if (!trimmed) return null;
            return enqueue(() => predictWordsRaw(trimmed, n, context));
        },
        [enqueue],
    );

    // Clears the crash guard and tries to load the model again.
    const reset = useCallback(async () => {
        await resetCrashGuard();
        setAttempt((a) => a + 1);
    }, []);

    return { status, error, predict, predictWords, reset };
}
