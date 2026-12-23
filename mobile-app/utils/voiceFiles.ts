/** The choice of audio files for one voice, with the same limits as the backend. */
export interface PickedFile {
    uri: string;
    name: string;
    mimeType: string;
    size?: number;
}

export const MAX_FILES = 5;
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_TOTAL_BYTES = 25 * 1024 * 1024;

// Every pick copies the file to a new uri in the cache, so name and size are compared too.
const isSameFile = (a: PickedFile, b: PickedFile) =>
    a.uri === b.uri || (a.size !== undefined && a.size === b.size && a.name === b.name);

/**
 * Adds the picked files to the chosen ones. Files over a limit are left out, and `hint`
 * says why (null if nothing was left out). A file of unknown size is added: the server checks it.
 */
export function addFiles(current: PickedFile[], picked: PickedFile[]): { files: PickedFile[]; hint: string | null } {
    const files = [...current];
    let total = files.reduce((sum, file) => sum + (file.size ?? 0), 0);
    const tooLarge: string[] = [];
    const overTotal: string[] = [];
    let overCount = false;

    for (const file of picked) {
        const size = file.size ?? 0;
        if (files.some((other) => isSameFile(other, file))) continue;
        if (size > MAX_FILE_BYTES) {
            tooLarge.push(file.name);
        } else if (files.length >= MAX_FILES) {
            overCount = true;
        } else if (total + size > MAX_TOTAL_BYTES) {
            overTotal.push(file.name);
        } else {
            files.push(file);
            total += size;
        }
    }

    const hints: string[] = [];
    if (tooLarge.length) hints.push(`Zu groß (höchstens 10 MB pro Datei): ${tooLarge.join(', ')}`);
    if (overTotal.length) hints.push(`Zusammen sind höchstens 25 MB möglich. Nicht hinzugefügt: ${overTotal.join(', ')}`);
    if (overCount) hints.push(`Du kannst bis zu ${MAX_FILES} Dateien auswählen. Die übrigen haben wir weggelassen.`);
    return { files, hint: hints.length ? hints.join('\n\n') : null };
}
