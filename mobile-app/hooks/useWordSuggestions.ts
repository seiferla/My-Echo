import { useEffect, useRef, useState } from 'react';

export const SUGGESTION_DEBOUNCE_MS = 300;

type PredictWords = (prefix: string, n?: number, context?: string) => Promise<string[] | null>;

/** Adds the chosen word to the text and leaves a space for the next word. */
export function appendWord(text: string, word: string): string {
    if (!text.trim()) return `${word} `;
    const separator = /\s$/.test(text) ? '' : ' ';
    return `${text}${separator}${word} `;
}

/**
 * Up to 3 word suggestions for the current text, debounced. Returns an empty list when disabled,
 * when the text is empty or on any error. The context is read at request time and does not
 * trigger a new request.
 */
export function useWordSuggestions(
    text: string,
    enabled: boolean,
    predictWords: PredictWords,
    context = '',
    debounceMs = SUGGESTION_DEBOUNCE_MS,
): string[] {
    const [words, setWords] = useState<string[]>([]);
    const contextRef = useRef(context);
    contextRef.current = context;
    const predictRef = useRef(predictWords);
    predictRef.current = predictWords;

    useEffect(() => {
        if (!enabled || !text.trim()) {
            setWords([]);
            return;
        }
        let alive = true;
        const timer = setTimeout(() => {
            predictRef
                .current(text, 3, contextRef.current.trim() || undefined)
                .then((result) => {
                    if (alive) setWords(result ?? []);
                })
                .catch(() => {
                    if (alive) setWords([]);
                });
        }, debounceMs);
        return () => {
            alive = false;
            clearTimeout(timer);
        };
    }, [text, enabled, debounceMs]);

    return enabled ? words : [];
}
