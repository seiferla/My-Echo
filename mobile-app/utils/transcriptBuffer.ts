export type TranscriptSegment = {
    text: string;
    at: number;
};

const DEFAULT_WINDOW_MS = 30_000;

/**
 * Holds transcribed text in RAM for a sliding time window, older segments are
 * dropped on access. Used to keep only "the last question" in memory.
 */
export class TranscriptBuffer {
    private segments: TranscriptSegment[] = [];

    constructor(private readonly windowMs: number = DEFAULT_WINDOW_MS) {}

    push(text: string, at: number = Date.now()): void {
        const trimmed = text.trim();
        if (trimmed) this.segments.push({ text: trimmed, at });
    }

    prune(now: number = Date.now()): void {
        const cutoff = now - this.windowMs;
        this.segments = this.segments.filter((s) => s.at >= cutoff);
    }

    clear(): void {
        this.segments = [];
    }

    text(now: number = Date.now()): string {
        this.prune(now);
        return this.segments.map((s) => s.text).join(' ');
    }

    get size(): number {
        return this.segments.length;
    }
}
