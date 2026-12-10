import { useEffect } from 'react';
import { reportModelStatusOnce } from '../utils/modelStatusLog';

/** Reports once when both models are ready, or once with a failure if one errors. */
export function useReportModelsReady(voskStatus: string, qwenStatus: string): void {
    useEffect(() => {
        if (voskStatus === 'ready' && qwenStatus === 'ready') {
            void reportModelStatusOnce({ voskDe: 'ready', qwen3: 'ready' });
        } else if (voskStatus === 'error' || qwenStatus === 'error') {
            void reportModelStatusOnce({
                voskDe: voskStatus === 'error' ? 'failed' : 'ready',
                qwen3: qwenStatus === 'error' ? 'failed' : 'ready',
            });
        }
    }, [voskStatus, qwenStatus]);
}
