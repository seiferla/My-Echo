import { Directory, File, Paths } from 'expo-file-system';
import { unzipSync } from 'fflate';
import type { ModelSpec } from './modelConfig';

export type DownloadProgress = {
    receivedBytes: number;
    totalBytes: number;
};

const MODELS_DIR = 'models';

function modelsDir(): Directory {
    const dir = new Directory(Paths.document, MODELS_DIR);
    dir.create({ intermediates: true, idempotent: true });
    return dir;
}

export function modelLocation(spec: ModelSpec): File | Directory {
    if (spec.kind === 'file') return new File(modelsDir(), spec.fileName);
    return new Directory(modelsDir(), spec.fileName);
}

function markerFile(spec: ModelSpec): File {
    return new File(modelsDir(), `${spec.fileName}.complete`);
}

export function verifyIntegrity(
    actualSize: number | null,
    expectedSize: number | undefined,
    actualHash: string,
    expectedHash: string,
): boolean {
    if (expectedSize !== undefined && actualSize !== expectedSize) return false;
    if (expectedHash && actualHash.toLowerCase() !== expectedHash.toLowerCase()) return false;
    return true;
}

async function verifyFile(file: File, spec: ModelSpec): Promise<void> {
    const hash = spec.sha256 ? await file.digest('SHA-256') : '';
    if (!verifyIntegrity(file.size, spec.sizeBytes, hash, spec.sha256)) {
        throw new Error(`Integrity check failed for ${spec.id}`);
    }
}

// Best effort: cleaning up must never hide the real error.
function safeDelete(entry: File | Directory): void {
    try {
        entry.delete();
    } catch {
        // Already gone.
    }
}

// An archive needs the zip plus the extracted files at the same time.
const DISK_FACTOR = { file: 1.2, archive: 2.5 } as const;

function neededDiskSpace(spec: ModelSpec): number {
    return spec.sizeBytes ? Math.ceil(spec.sizeBytes * DISK_FACTOR[spec.kind]) : 0;
}

/** True if there is enough free storage for the model (also when its size is unknown). */
export function hasEnoughDiskSpace(spec: ModelSpec): boolean {
    return Paths.availableDiskSpace >= neededDiskSpace(spec);
}

function assertDiskSpace(spec: ModelSpec): void {
    if (!spec.sizeBytes) return;
    const needed = neededDiskSpace(spec);
    if (Paths.availableDiskSpace < needed) {
        const neededMb = Math.ceil(needed / 1_000_000);
        throw new Error(`Not enough free storage. About ${neededMb} MB are needed for ${spec.id}.`);
    }
}

async function writeMarker(spec: ModelSpec): Promise<void> {
    const marker = markerFile(spec);
    marker.create({ overwrite: true });
    await marker.write(spec.sha256);
}

export async function modelIsReady(spec: ModelSpec): Promise<boolean> {
    if (!modelLocation(spec).exists) return false;
    const marker = markerFile(spec);
    if (!marker.exists) return false;
    if (!spec.sha256) return true;
    return (await marker.text()).trim().toLowerCase() === spec.sha256.toLowerCase();
}

async function download(
    spec: ModelSpec,
    destination: File,
    onProgress: ((p: DownloadProgress) => void) | undefined,
    signal: AbortSignal,
): Promise<void> {
    if (!spec.url) throw new Error(`No download URL configured for ${spec.id}`);
    await File.downloadFileAsync(spec.url, destination, {
        idempotent: true,
        signal,
        onProgress: (data) => onProgress?.({ receivedBytes: data.bytesWritten, totalBytes: data.totalBytes }),
    });
    await verifyFile(destination, spec);
}

export async function extract(zipFile: File, targetDir: Directory): Promise<void> {
    const data = await zipFile.bytes();
    const entries = unzipSync(data);
    const files = Object.entries(entries).filter(([path]) => !path.endsWith('/'));

    // Directories first, so the parallel writes below never race on intermediates.
    const parents = new Set(files.map(([path]) => path.split('/').slice(0, -1).join('/')).filter(Boolean));
    for (const parent of parents) {
        new Directory(targetDir, parent).create({ intermediates: true, idempotent: true });
    }

    await Promise.all(
        files.map(async ([relativePath, content]) => {
            const file = new File(targetDir, relativePath);
            file.create({ intermediates: true, overwrite: true });
            await file.write(content);
        }),
    );
}

async function runDownload(
    spec: ModelSpec,
    onProgress: (p: DownloadProgress) => void,
    signal: AbortSignal,
): Promise<File | Directory> {
    const models = modelsDir();

    if (spec.kind === 'file') {
        const destination = new File(models, spec.fileName);
        const part = new File(models, `${spec.fileName}.part`);
        try {
            await download(spec, part, onProgress, signal);
            await part.move(destination,{ overwrite: true });
        } catch (e) {
            safeDelete(part);
            throw e;
        }
        await writeMarker(spec);
        return destination;
    }

    const zipPart = new File(Paths.cache, `${spec.id}.zip.part`);
    const targetDir = new Directory(models, spec.fileName);
    const dirPart = new Directory(models, `${spec.fileName}.part`);
    try {
        await download(spec, zipPart, onProgress, signal);
        safeDelete(dirPart);
        dirPart.create({ intermediates: true, idempotent: true });
        await extract(zipPart, dirPart);
        safeDelete(targetDir);
        await dirPart.move(targetDir,{ overwrite: true });
    } catch (e) {
        safeDelete(dirPart);
        throw e;
    } finally {
        safeDelete(zipPart);
    }
    await writeMarker(spec);
    return targetDir;
}

type InFlight = {
    promise: Promise<File | Directory>;
    listeners: Set<(p: DownloadProgress) => void>;
    controller: AbortController;
    callers: number;
};

const inFlight = new Map<string, InFlight>();

/**
 * Makes sure the model is on the device. Callers for the same model share one download.
 * The download is cancelled when every caller has aborted its signal.
 */
export async function ensureModel(
    spec: ModelSpec,
    onProgress?: (p: DownloadProgress) => void,
    signal?: AbortSignal,
): Promise<File | Directory> {
    if (await modelIsReady(spec)) return modelLocation(spec);

    let entry = inFlight.get(spec.id);
    if (!entry) {
        // Cheap checks first, so nothing is written when they fail.
        if (!spec.url) throw new Error(`No download URL configured for ${spec.id}`);
        if (!spec.sha256 && !__DEV__) throw new Error(`No checksum configured for ${spec.id}`);
        assertDiskSpace(spec);

        const controller = new AbortController();
        const listeners = new Set<(p: DownloadProgress) => void>();
        // Register before starting, so no early progress event is missed.
        if (onProgress) listeners.add(onProgress);
        const promise = runDownload(spec, (p) => listeners.forEach((l) => l(p)), controller.signal).finally(() => {
            inFlight.delete(spec.id);
        });
        entry = { promise, listeners, controller, callers: 0 };
        inFlight.set(spec.id, entry);
    }

    const current = entry;
    current.callers += 1;
    if (onProgress) current.listeners.add(onProgress);
    const onAbort = () => {
        current.callers -= 1;
        if (current.callers <= 0) current.controller.abort();
    };
    if (signal?.aborted) onAbort();
    else signal?.addEventListener('abort', onAbort, { once: true });

    try {
        return await current.promise;
    } finally {
        if (onProgress) current.listeners.delete(onProgress);
        signal?.removeEventListener('abort', onAbort);
    }
}
