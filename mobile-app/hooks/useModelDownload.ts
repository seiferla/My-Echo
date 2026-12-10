import { useCallback, useEffect, useState } from 'react';
import { ensureModel } from '../utils/modelDownloader';
import type { ModelSpec } from '../utils/modelConfig';

export type ModelDownloadStatus = 'checking' | 'downloading' | 'ready' | 'error';

export function useModelDownload(spec: ModelSpec) {
    const [status, setStatus] = useState<ModelDownloadStatus>('checking');
    const [progress, setProgress] = useState(0);
    const [error, setError] = useState<string | null>(null);
    const [uri, setUri] = useState<string | null>(null);

    const run = useCallback(async () => {
        setStatus('checking');
        setError(null);
        setProgress(0);
        try {
            const location = await ensureModel(spec, (p) => {
                setStatus('downloading');
                setProgress(p.totalBytes > 0 ? p.receivedBytes / p.totalBytes : 0);
            });
            setUri(location.uri);
            setStatus('ready');
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
            setStatus('error');
        }
    }, [spec]);

    useEffect(() => {
        void run();
    }, [run]);

    return { status, progress, error, uri, retry: run };
}
