import { initLlama, type LlamaContext } from 'llama.rn';
import { toNativePath } from './modelPath';
import { storage } from './storage';

const SYSTEM_PROMPT =
    'Du vervollständigst deutsche Sätze. Antworte ausschließlich mit der fehlenden Fortsetzung, ohne den vorgegebenen Text zu wiederholen.';

// Set before initLlama and removed after it returns (or throws).
// If it is still set at the next start, the native load crashed the app.
export const CRASH_FLAG_KEY = 'myEchoLlmLoading';
export const CRASH_GUARD_MESSAGE = 'Das Modell konnte beim letzten Start nicht geladen werden.';

export type CompletionConfig = {
    modelPath: string;
    nCtx?: number;
};

export type CompleteOptions = {
    nPredict?: number;
    temperature?: number;
};

let context: LlamaContext | null = null;
let loading: Promise<void> | null = null;
// Number of active users (hooks). The model is released only when the last one lets go.
let refCount = 0;

/**
 * Cleans the raw model output: removes Qwen3 thinking blocks (also an unclosed one),
 * trims, and drops the prefix if the model repeated it.
 */
/** Removes <think>...</think> blocks, an unclosed <think> tail and a dangling leading "...</think>". */
function stripThinking(text: string): string {
    let result = '';
    let rest = text;
    for (;;) {
        const start = rest.indexOf('<think>');
        if (start === -1) break;
        result += rest.slice(0, start);
        const end = rest.indexOf('</think>', start + 7);
        if (end === -1) {
            rest = '';
            break;
        }
        rest = rest.slice(end + 8);
    }
    result += rest;
    const lastClose = result.lastIndexOf('</think>');
    return lastClose === -1 ? result : result.slice(lastClose + 8);
}

function trimNonAlphanumeric(word: string): string {
    const isWordChar = (ch: string) => /[\p{L}\p{N}]/u.test(ch);
    const chars = Array.from(word);
    let start = 0;
    let end = chars.length;
    while (start < end && !isWordChar(chars[start])) start++;
    while (end > start && !isWordChar(chars[end - 1])) end--;
    return chars.slice(start, end).join('');
}

export function postProcess(text: string, prefix: string): string {
    let result = stripThinking(text).trim();

    const cleanPrefix = prefix.trim();
    if (cleanPrefix && result.toLowerCase().startsWith(cleanPrefix.toLowerCase())) {
        result = result.slice(cleanPrefix.length).trim();
    }
    return result;
}

const WORD_EXAMPLES: Array<[string, string]> = [
    ['Ich trinke gern einen', 'Kaffee, Tee, Saft'],
    ['Kannst du mir bitte', 'helfen, das, mal'],
    ['Heute ist das Wetter', 'schön, schlecht, kalt'],
];

const MAX_CONTEXT_CHARS = 200;

/** Shortens the heard text to its last words (max 200 chars) and removes extra whitespace. */
export function normalizeContext(context?: string): string {
    const clean = (context ?? '').replace(/\s+/g, ' ').trim();
    if (clean.length <= MAX_CONTEXT_CHARS) return clean;
    const tail = clean.slice(-MAX_CONTEXT_CHARS);
    // Do not start in the middle of a word.
    const firstSpace = tail.indexOf(' ');
    return firstSpace === -1 ? tail : tail.slice(firstSpace + 1);
}

/** The optional context is what the other person said just before. Without it the prompt is unchanged. */
export function buildWordPrompt(prefix: string, context?: string): string {
    const lines = ['Nächste mögliche Wörter für deutsche Sätze:', ''];
    for (const [sentence, words] of WORD_EXAMPLES) {
        lines.push(`Satz: ${sentence}`, `Wörter: ${words}`, '');
    }
    const heard = normalizeContext(context);
    if (heard) lines.push(`Gesprächspartner sagte: ${heard}`);
    lines.push(`Satz: ${prefix.trim()}`, 'Wörter:');
    return lines.join('\n');
}

/** Takes the first line of the model output, splits it at commas, returns distinct single words. */
export function parseWords(text: string, n = 3): string[] {
    const withoutThinking = postProcess(text, '');
    const firstLine = withoutThinking.split('\n')[0] ?? '';
    const seen = new Set<string>();
    const words: string[] = [];
    for (const part of firstLine.split(',')) {
        const first = part.trim().split(/\s+/)[0];
        const word = first === undefined ? undefined : trimNonAlphanumeric(first);
        if (!word || word.length > 30) continue;
        const key = word.toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        words.push(word);
        if (words.length >= n) break;
    }
    return words;
}

async function initContext(config: CompletionConfig): Promise<void> {
    if ((await storage.getItem(CRASH_FLAG_KEY)) !== null) {
        throw new Error(CRASH_GUARD_MESSAGE);
    }
    await storage.setItem(CRASH_FLAG_KEY, '1');
    let created: LlamaContext;
    try {
        created = await initLlama({
            model: toNativePath(config.modelPath),
            n_ctx: config.nCtx ?? 512,
            n_gpu_layers: 0,
            use_mlock: false,
        });
    } finally {
        // A JS error is no crash. Only a native crash leaves the flag behind.
        await storage.removeItem(CRASH_FLAG_KEY);
    }
    if (refCount === 0) {
        // Everyone released while we were loading: do not keep the model.
        await created.release();
        return;
    }
    context = created;
}

/** Acquires the model. Parallel calls share one load. Every call must be paired with a release. */
export function loadCompletionModel(config: CompletionConfig): Promise<void> {
    refCount += 1;
    if (context) return Promise.resolve();
    loading ??= initContext(config).finally(() => {
        loading = null;
    });
    return loading;
}

export async function resetCrashGuard(): Promise<void> {
    await storage.removeItem(CRASH_FLAG_KEY);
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
        enable_thinking: false,
    });
    return postProcess(result.content || result.text || '', prefix);
}

export async function predictWords(prefix: string, n = 3, heardContext?: string): Promise<string[]> {
    if (!context) throw new Error('Model not loaded');
    const result = await context.completion({
        prompt: buildWordPrompt(prefix, heardContext),
        n_predict: 16,
        temperature: 0.2,
        top_k: 20,
        top_p: 0.9,
        stop: ['\n'],
    });
    return parseWords(result.content || result.text || '', n);
}

/** Stops a running completion (best effort), so a newer request can start sooner. */
export async function stopCompletion(): Promise<void> {
    try {
        await context?.stopCompletion();
    } catch {
        // Nothing running or already finished.
    }
}

export async function releaseCompletionModel(): Promise<void> {
    if (refCount > 0) refCount -= 1;
    if (refCount > 0) return;
    // If a load is still running, initContext releases the new context itself (refCount is 0).
    if (loading) await loading.catch(() => {});
    if (context && refCount === 0) {
        const ctx = context;
        context = null;
        await ctx.release();
    }
}
