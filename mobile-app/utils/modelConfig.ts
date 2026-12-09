export type ModelKind = 'file' | 'archive';

export type ModelSpec = {
    id: string;
    kind: ModelKind;
    url: string;
    sha256: string;
    fileName: string;
    sizeBytes?: number;
};

// URLs und SHA-256 nach dem Hosting (z. B. Cloudflare R2) eintragen.
// Leere url/sha256 erlauben den Download ohne Integritätsprüfung (nur für Tests).
export const MODEL_SPECS: Record<'qwen3' | 'voskDe', ModelSpec> = {
    qwen3: {
        id: 'qwen3',
        kind: 'file',
        url: 'https://pub-7dbf42ab6c4d4245a6040799bd4f8bd1.r2.dev/qwen3-0.6b-q4_k_m.gguf',
        sha256: '2dc0ee44eb39790624623cf5e2a8cc21973c4839a67fed406dd3f9b2e6b7f800',
        fileName: 'qwen3-0.6b-q4_k_m.gguf',
        sizeBytes: 484220160,
    },
    voskDe: {
        id: 'vosk-de',
        kind: 'archive',
        url: 'https://pub-7dbf42ab6c4d4245a6040799bd4f8bd1.r2.dev/vosk-model-small-de-0.15.zip',
        sha256: 'b7e53c90b1f0a38456f4cd62b366ecd58803cd97cd42b06438e2c131713d5e43',
        fileName: 'vosk-model-small-de-0.15',
        sizeBytes: 46499967,
    },
};
