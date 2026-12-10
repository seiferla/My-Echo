import { describe, expect, it } from '@jest/globals';
import { shouldStartDownload, toConnectivity } from '../modelDownloadPolicy';

const ok = { ready: false, online: true, wifi: true, enoughDisk: true };

describe('shouldStartDownload', () => {
    it('starts when missing, online, on Wi-Fi and enough disk', () => {
        expect(shouldStartDownload(ok)).toBe(true);
    });

    it('skips when the model is already ready', () => {
        expect(shouldStartDownload({ ...ok, ready: true })).toBe(false);
    });

    it('skips when offline', () => {
        expect(shouldStartDownload({ ...ok, online: false })).toBe(false);
    });

    it('skips on mobile data', () => {
        expect(shouldStartDownload({ ...ok, wifi: false })).toBe(false);
    });

    it('skips when disk space is too low', () => {
        expect(shouldStartDownload({ ...ok, enoughDisk: false })).toBe(false);
    });
});

describe('toConnectivity', () => {
    it('detects Wi-Fi with internet', () => {
        expect(toConnectivity({ type: 'WIFI', isConnected: true, isInternetReachable: true })).toEqual({
            online: true,
            wifi: true,
        });
    });

    it('accepts an unknown reachability', () => {
        expect(toConnectivity({ type: 'WIFI', isConnected: true }).wifi).toBe(true);
    });

    it('is offline when not connected or not reachable', () => {
        expect(toConnectivity({ type: 'WIFI', isConnected: false })).toEqual({ online: false, wifi: false });
        expect(toConnectivity({ type: 'WIFI', isConnected: true, isInternetReachable: false }).online).toBe(false);
    });

    it('is online but not Wi-Fi on cellular', () => {
        expect(toConnectivity({ type: 'CELLULAR', isConnected: true, isInternetReachable: true })).toEqual({
            online: true,
            wifi: false,
        });
    });
});
