import { initLlama, type LlamaContext } from 'llama.rn';

const SYSTEM_PROMPT =
    'Du vervollständigst deutsche Sätze. Antworte ausschließlich mit der fehlenden Fortsetzung, ohne den vorgegebenen Text zu wiederholen.';

export type CompletionConfig = {
    modelPath: string;
    nCtx?: number;
};

export type CompleteOptions = {
    nPredict?: number;
    temperature?: number;
};

let context: LlamaContext | null = null;

export async function loadCompletionModel(config: CompletionConfig): Promise<void> {
    if (context) return;
    context = await initLlama({
        model: config.modelPath,
        n_ctx: config.nCtx ?? 1024,
        n_gpu_layers: 0,
        use_mlock: true,
    });
}

export async function completeSentence(prefix: string, options?: CompleteOptions): Promise<string> {
    if (!context) throw new Error('Model not loaded');
    const result = await context.completion({
        messages: [
            { role: 'system', content: SYSTEM_PROMPT },
            { role: 'user', content: prefix },
        ],
        n_predict: options?.nPredict ?? 24,
        temperature: options?.temperature ?? 0.3,
        top_k: 20,
        top_p: 0.9,
        stop: ['\n'],
    });
    return (result.content || result.text).trim();
}

export async function releaseCompletionModel(): Promise<void> {
    if (context) {
        await context.release();
        context = null;
    }
}
