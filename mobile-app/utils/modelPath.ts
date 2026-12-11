// Native libs (llama.rn, react-native-vosk) expect a plain file path, not a file:// URI.
// expo-file-system gives us URIs, so we normalise here. Spaces etc. come back percent-encoded.
export function toNativePath(uriOrPath: string): string {
    if (!uriOrPath.startsWith('file://')) return uriOrPath;
    const path = uriOrPath.slice('file://'.length);
    try {
        return decodeURIComponent(path);
    } catch {
        return path;
    }
}
