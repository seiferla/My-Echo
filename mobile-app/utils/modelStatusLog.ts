import { storage } from './storage';
import { scoped } from './localUser';
import { backendFetch } from './backend';
import { BACKEND_MODEL_STATUS_URL } from './config';

const TAG = '[myEcho][ModelStatus]';
const REPORTED_KEY = 'myEchoModelsReported';

export type ModelStatus = 'pending' | 'ready' | 'failed';

/**
 * Reports once per account: a persistent flag prevents re-reporting on every
 * screen mount or app restart. The flag is only set after a successful push,
 * so a failed (offline) report is retried next time.
 */
export async function reportModelStatusOnce(status: { voskDe: ModelStatus; qwen3: ModelStatus }): Promise<void> {
    const key = scoped(REPORTED_KEY);
    if (await storage.getItem(key)) return;

    try {
        await backendFetch(BACKEND_MODEL_STATUS_URL, { method: 'POST', json: status });
        await storage.setItem(key, '1');
    } catch (e) {
        console.warn(`${TAG} Push failed:`, e);
    }
}
