import { useCallback, useEffect, useRef, useState } from 'react';
import { ensureModel, modelIsReady, modelLocation } from '../utils/modelDownloader';
import type { ModelSpec } from '../utils/modelConfig';

export type ModelDownloadStatus = 'checking' | 'idle' | 'downloading' | 'ready' | 'error';

function isAbort(e: unknown): boolean {
    return e instanceof Error && e.name === 'AbortError';
}

/**
 * Never downloads on its own. On mount it only checks if the model is already on the device.
 * The caller starts the download with start() and can stop it with cancel().
 */
export function useModelDownload(spec: ModelSpec) {
    const [status, setStatus] = useState<ModelDownloadStatus>('checking');
    const [progress, setProgress] = useState(0);
    const [error, setError] = useState<string | null>(null);
    const [uri, setUri] = useState<string | null>(null);
    const controllerRef = useRef<AbortController | null>(null);
    const aliveRef = useRef(true);

    useEffect(() => {
        aliveRef.current = true;
        setStatus('checking');
        modelIsReady(spec)
            .then((ready) => {
                if (!aliveRef.current) return;
                if (ready) {
                    setUri(modelLocation(spec).uri);
                    setStatus('ready');
                } else {
                    setStatus('idle');
                }
            })
            .catch(() => {
                if (aliveRef.current) setStatus('idle');
            });
        return () => {
            aliveRef.current = false;
            controllerRef.current?.abort();
            controllerRef.current = null;
        };
    }, [spec]);

    const start = useCallback(async () => {
        if (controllerRef.current) return;
        const controller = new AbortController();
        controllerRef.current = controller;
        setError(null);
        setProgress(0);
        setStatus('downloading');
        try {
            const location = await ensureModel(
                spec,
                (p) => {
                    if (aliveRef.current) setProgress(p.totalBytes > 0 ? p.receivedBytes / p.totalBytes : 0);
                },
                controller.signal,
            );
            if (!aliveRef.current) return;
            setUri(location.uri);
            setStatus('ready');
        } catch (e) {
            if (!aliveRef.current) return;
            if (isAbort(e) || controller.signal.aborted) {
                setStatus('idle');
                setProgress(0);
                return;
            }
            setError(e instanceof Error ? e.message : String(e));
            setStatus('error');
        } finally {
            if (controllerRef.current === controller) controllerRef.current = null;
        }
    }, [spec]);

    const cancel = useCallback(() => {
        controllerRef.current?.abort();
    }, []);

    return { status, progress, error, uri, start, cancel, retry: start };
}
