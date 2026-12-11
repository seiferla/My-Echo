import { useCallback, useEffect, useRef, useState } from 'react';
import { addNetworkStateListener, getNetworkStateAsync } from 'expo-network';
import { MODEL_SPECS, type ModelSpec } from '../utils/modelConfig';
import { ensureModel, hasEnoughDiskSpace, modelIsReady, modelLocation } from '../utils/modelDownloader';
import { shouldStartDownload, toConnectivity } from '../utils/modelDownloadPolicy';

export type OnDeviceModelStatus = 'checking' | 'missing' | 'downloading' | 'ready';
export type OnDeviceModelKey = 'qwen3' | 'voskDe';

export type OnDeviceModels = {
    qwen3Path: string | null;
    voskPath: string | null;
    statuses: Record<OnDeviceModelKey, OnDeviceModelStatus>;
};

const TAG = '[myEcho][Models]';
// qwen3 first, then vosk.
const ORDER: OnDeviceModelKey[] = ['qwen3', 'voskDe'];

type Paths = Record<OnDeviceModelKey, string | null>;
type Statuses = Record<OnDeviceModelKey, OnDeviceModelStatus>;

async function isOnWifi(): Promise<{ online: boolean; wifi: boolean }> {
    try {
        return toConnectivity(await getNetworkStateAsync());
    } catch {
        return { online: false, wifi: false };
    }
}

/**
 * Checks the models at start and downloads missing ones in the background, one after another.
 * It only downloads on Wi-Fi with enough free storage. Failures are only logged, a new try
 * happens at the next start or when the connection changes. No error or progress for the user.
 */
export function useOnDeviceModels(enabled = true): OnDeviceModels {
    const [paths, setPaths] = useState<Paths>({ qwen3: null, voskDe: null });
    const [statuses, setStatuses] = useState<Statuses>({ qwen3: 'checking', voskDe: 'checking' });
    const runningRef = useRef(false);
    const rerunRef = useRef(false);
    const aliveRef = useRef(true);

    const setOne = useCallback((key: OnDeviceModelKey, status: OnDeviceModelStatus, path?: string) => {
        if (!aliveRef.current) return;
        setStatuses((s) => ({ ...s, [key]: status }));
        if (path) setPaths((p) => ({ ...p, [key]: path }));
    }, []);

    const syncOne = useCallback(
        async (key: OnDeviceModelKey, spec: ModelSpec) => {
            if (await modelIsReady(spec)) {
                setOne(key, 'ready', modelLocation(spec).uri);
                return;
            }
            const { online, wifi } = await isOnWifi();
            const start = shouldStartDownload({ ready: false, online, wifi, enoughDisk: hasEnoughDiskSpace(spec) });
            if (!start) {
                setOne(key, 'missing');
                return;
            }
            setOne(key, 'downloading');
            try {
                const location = await ensureModel(spec);
                setOne(key, 'ready', location.uri);
            } catch (e) {
                // Silent for the user. The next start or a network change tries again.
                console.warn(`${TAG} Download of ${spec.id} failed: ${e instanceof Error ? e.message : String(e)}`);
                setOne(key, 'missing');
            }
        },
        [setOne],
    );

    const sync = useCallback(async () => {
        if (runningRef.current) {
            rerunRef.current = true;
            return;
        }
        runningRef.current = true;
        // Sequential on purpose: one model after the other (promise chain).
        const runPass = () => {
            rerunRef.current = false;
            return ORDER.reduce<Promise<void>>(async (previous, key) => {
                await previous;
                if (!aliveRef.current) return;
                try {
                    await syncOne(key, MODEL_SPECS[key]);
                } catch (e) {
                    console.warn(`${TAG} Check of ${key} failed: ${e instanceof Error ? e.message : String(e)}`);
                    setOne(key, 'missing');
                }
            }, Promise.resolve());
        };
        // A sync request during a pass causes one more pass.
        const runUntilStable = async (): Promise<void> => {
            await runPass();
            if (rerunRef.current && aliveRef.current) await runUntilStable();
        };
        try {
            await runUntilStable();
        } finally {
            runningRef.current = false;
        }
    }, [syncOne, setOne]);

    useEffect(() => {
        aliveRef.current = true;
        if (!enabled) return;
        void sync();
        // A change to Wi-Fi gives missing models a new chance.
        let sub: { remove: () => void } | null = null;
        try {
            sub = addNetworkStateListener((state) => {
                if (toConnectivity(state).wifi) void sync();
            });
        } catch (e) {
            console.warn(`${TAG} No network listener: ${e instanceof Error ? e.message : String(e)}`);
        }
        return () => {
            aliveRef.current = false;
            sub?.remove();
        };
    }, [enabled, sync]);

    return { qwen3Path: paths.qwen3, voskPath: paths.voskDe, statuses };
}
