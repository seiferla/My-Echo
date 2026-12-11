export type DownloadDecisionInput = {
    ready: boolean;
    online: boolean;
    wifi: boolean;
    enoughDisk: boolean;
};

/** Models download by themselves, but only on Wi-Fi with internet and enough free storage. */
export function shouldStartDownload({ ready, online, wifi, enoughDisk }: DownloadDecisionInput): boolean {
    return !ready && online && wifi && enoughDisk;
}

export type NetworkSnapshot = {
    type?: string;
    isConnected?: boolean;
    isInternetReachable?: boolean;
};

/** expo-network can leave isInternetReachable undefined. Only an explicit false counts as offline. */
export function toConnectivity(state: NetworkSnapshot): { online: boolean; wifi: boolean } {
    const online = state.isConnected === true && state.isInternetReachable !== false;
    return { online, wifi: online && state.type === 'WIFI' };
}
