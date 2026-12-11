import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { useOnDeviceModels } from '../useOnDeviceModels';
import { MODEL_SPECS, type ModelSpec } from '../../utils/modelConfig';

type NetState = { type?: string; isConnected?: boolean; isInternetReachable?: boolean };

const WIFI: NetState = { type: 'WIFI', isConnected: true, isInternetReachable: true };
const CELLULAR: NetState = { type: 'CELLULAR', isConnected: true, isInternetReachable: true };
const OFFLINE: NetState = { type: 'NONE', isConnected: false, isInternetReachable: false };

const mockGetNetworkState = jest.fn<() => Promise<NetState>>();
const mockRemove = jest.fn();
let networkListener: ((state: NetState) => void) | null = null;
const mockAddListener = jest.fn((cb: (state: NetState) => void) => {
    networkListener = cb;
    return { remove: mockRemove };
});

jest.mock('expo-network', () => ({
    getNetworkStateAsync: () => mockGetNetworkState(),
    addNetworkStateListener: (cb: (state: NetState) => void) => mockAddListener(cb),
}));

const mockEnsureModel = jest.fn<(spec: ModelSpec) => Promise<{ uri: string }>>();
const mockModelIsReady = jest.fn<(spec: ModelSpec) => Promise<boolean>>();
const mockHasEnoughDisk = jest.fn<(spec: ModelSpec) => boolean>();

jest.mock('../../utils/modelDownloader', () => ({
    ensureModel: (spec: ModelSpec) => mockEnsureModel(spec),
    modelIsReady: (spec: ModelSpec) => mockModelIsReady(spec),
    hasEnoughDiskSpace: (spec: ModelSpec) => mockHasEnoughDisk(spec),
    modelLocation: (spec: ModelSpec) => ({ uri: `file:///models/${spec.id}` }),
}));

let warnSpy: ReturnType<typeof jest.spyOn>;

describe('useOnDeviceModels', () => {
    beforeEach(() => {
        networkListener = null;
        mockGetNetworkState.mockResolvedValue(WIFI);
        mockModelIsReady.mockResolvedValue(false);
        mockHasEnoughDisk.mockReturnValue(true);
        mockEnsureModel.mockImplementation(async (spec) => ({ uri: `file:///models/${spec.id}` }));
        warnSpy = jest.spyOn(console, 'warn').mockImplementation(() => {});
    });

    afterEach(() => {
        jest.clearAllMocks();
        warnSpy.mockRestore();
    });

    it('downloads qwen3 before vosk and exposes both paths when ready', async () => {
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'ready', voskDe: 'ready' }));
        expect(mockEnsureModel.mock.calls.map(([spec]) => spec.id)).toEqual([
            MODEL_SPECS.qwen3.id,
            MODEL_SPECS.voskDe.id,
        ]);
        expect(result.current.qwen3Path).toBe(`file:///models/${MODEL_SPECS.qwen3.id}`);
        expect(result.current.voskPath).toBe(`file:///models/${MODEL_SPECS.voskDe.id}`);
    });

    it('starts as checking with no paths', async () => {
        mockModelIsReady.mockReturnValue(new Promise(() => {}));
        const { result } = await renderHook(() => useOnDeviceModels());

        expect(result.current.statuses).toEqual({ qwen3: 'checking', voskDe: 'checking' });
        expect(result.current.qwen3Path).toBeNull();
        expect(result.current.voskPath).toBeNull();
    });

    it('does not download models that are already on the device', async () => {
        mockModelIsReady.mockResolvedValue(true);
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses.voskDe).toBe('ready'));
        expect(mockEnsureModel).not.toHaveBeenCalled();
        expect(result.current.qwen3Path).toBe(`file:///models/${MODEL_SPECS.qwen3.id}`);
    });

    it.each([
        ['not on Wi-Fi', CELLULAR],
        ['offline', OFFLINE],
    ])('does not download when %s', async (_name, state) => {
        mockGetNetworkState.mockResolvedValue(state);
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'missing', voskDe: 'missing' }));
        expect(mockEnsureModel).not.toHaveBeenCalled();
        expect(result.current.qwen3Path).toBeNull();
    });

    it('treats a failing network check as offline', async () => {
        mockGetNetworkState.mockRejectedValue(new Error('no network module'));
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses.qwen3).toBe('missing'));
        expect(mockEnsureModel).not.toHaveBeenCalled();
    });

    it('does not download without enough disk space', async () => {
        mockHasEnoughDisk.mockReturnValue(false);
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'missing', voskDe: 'missing' }));
        expect(mockEnsureModel).not.toHaveBeenCalled();
    });

    it('fails silently with console.warn and continues with the next model', async () => {
        mockEnsureModel.mockImplementation(async (spec) => {
            if (spec.id === MODEL_SPECS.qwen3.id) throw new Error('boom');
            return { uri: `file:///models/${spec.id}` };
        });
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'missing', voskDe: 'ready' }));
        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('boom'));
        expect(result.current.qwen3Path).toBeNull();
    });

    it('also handles a non-Error failure', async () => {
        mockEnsureModel.mockRejectedValue('plain string');
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses.voskDe).toBe('missing'));
        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('plain string'));
    });

    it('marks a model as missing when the check itself throws', async () => {
        mockModelIsReady.mockRejectedValue(new Error('fs broken'));
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'missing', voskDe: 'missing' }));
        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('Check of qwen3 failed: fs broken'));
    });

    it('retries when the network changes to Wi-Fi', async () => {
        mockGetNetworkState.mockResolvedValue(CELLULAR);
        const { result } = await renderHook(() => useOnDeviceModels());
        await waitFor(() => expect(result.current.statuses.voskDe).toBe('missing'));

        mockGetNetworkState.mockResolvedValue(WIFI);
        await act(async () => {
            networkListener?.(WIFI);
        });

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'ready', voskDe: 'ready' }));
    });

    it('ignores network changes that are not Wi-Fi', async () => {
        mockGetNetworkState.mockResolvedValue(CELLULAR);
        const { result } = await renderHook(() => useOnDeviceModels());
        await waitFor(() => expect(result.current.statuses.voskDe).toBe('missing'));
        const calls = mockGetNetworkState.mock.calls.length;

        await act(async () => {
            networkListener?.(CELLULAR);
        });

        expect(mockGetNetworkState.mock.calls).toHaveLength(calls);
    });

    it('runs one more round when a sync is requested while one is running', async () => {
        let release: (v: { uri: string }) => void = () => {};
        mockEnsureModel.mockImplementationOnce(() => new Promise((res) => (release = res)));
        const { result } = await renderHook(() => useOnDeviceModels());
        await waitFor(() => expect(result.current.statuses.qwen3).toBe('downloading'));

        await act(async () => {
            networkListener?.(WIFI);
        });
        await act(async () => {
            release({ uri: 'file:///models/qwen3' });
        });

        await waitFor(() => expect(result.current.statuses).toEqual({ qwen3: 'ready', voskDe: 'ready' }));
        // Second round re-checks models: more readiness checks than one round (2).
        expect(mockModelIsReady.mock.calls.length).toBeGreaterThan(2);
    });

    it('does nothing when disabled', async () => {
        const { result } = await renderHook(() => useOnDeviceModels(false));

        expect(mockModelIsReady).not.toHaveBeenCalled();
        expect(mockAddListener).not.toHaveBeenCalled();
        expect(result.current.statuses).toEqual({ qwen3: 'checking', voskDe: 'checking' });
    });

    it('warns when the network listener cannot be added', async () => {
        mockAddListener.mockImplementationOnce(() => {
            throw new Error('no listener');
        });
        const { result } = await renderHook(() => useOnDeviceModels());

        await waitFor(() => expect(result.current.statuses.voskDe).toBe('ready'));
        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('No network listener: no listener'));
    });

    it('removes the listener on unmount', async () => {
        const { unmount } = await renderHook(() => useOnDeviceModels());
        await unmount();

        expect(mockRemove).toHaveBeenCalled();
    });
});
