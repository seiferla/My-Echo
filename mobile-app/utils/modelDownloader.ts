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
        file.delete();
        throw new Error(`Integrity check failed for ${spec.id}`);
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

async function download(spec: ModelSpec, destination: File, onProgress?: (p: DownloadProgress) => void): Promise<void> {
    if (!spec.url) throw new Error(`No download URL configured for ${spec.id}`);
    await File.downloadFileAsync(spec.url, destination, {
        idempotent: true,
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

export async function ensureModel(spec: ModelSpec, onProgress?: (p: DownloadProgress) => void): Promise<File | Directory> {
    if (await modelIsReady(spec)) return modelLocation(spec);

    const models = modelsDir();

    if (spec.kind === 'file') {
        const destination = new File(models, spec.fileName);
        await download(spec, destination, onProgress);
        await writeMarker(spec);
        return destination;
    }

    const zip = new File(Paths.cache, `${spec.id}.zip`);
    await download(spec, zip, onProgress);
    const targetDir = new Directory(models, spec.fileName);
    targetDir.create({ intermediates: true, idempotent: true });
    await extract(zip, targetDir);
    zip.delete();
    await writeMarker(spec);
    return targetDir;
}
