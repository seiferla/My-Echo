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
        url: '',
        sha256: '',
        fileName: 'qwen3-0.6b-q4_k_m.gguf',
    },
    voskDe: {
        id: 'vosk-de',
        kind: 'archive',
        url: '',
        sha256: '',
        fileName: 'vosk-model-small-de-0.15',
    },
};
