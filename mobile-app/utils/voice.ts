import { File, UploadType } from 'expo-file-system';
import { fetch as expoFetch } from 'expo/fetch';
import { authHeaders } from './supabase';
import { BACKEND_VOICE_URL } from './config';

/** The user's cloned voice as stored in the backend. */
export interface Voice {
    voiceId: string;
    name: string;
    createdAt: number;
    consentedAt: number;
}

/** The user's cloned voice, or null when they have not uploaded one yet. */
export async function fetchVoice(): Promise<Voice | null> {
    const response = await fetch(BACKEND_VOICE_URL, { headers: await authHeaders() });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
}

/** The user-facing text of an error answer (`detail.message`), or null if there is none. */
function serverMessage(body: string): string | null {
    try {
        const message = JSON.parse(body)?.detail?.message;
        return typeof message === 'string' ? message : null;
    } catch {
        return null;
    }
}

/** The stored voice from the answer of an upload, or an error with a text for the user. */
function parseUpload(status: number, body: string): Voice {
    if (status < 200 || status >= 300) {
        const message = serverMessage(body);
        if (message) throw new Error(message);
        // Include the server's reason (e.g. "voice name is required") for the error dialog.
        throw new Error(`HTTP ${status} ${body}`.trim().slice(0, 300));
    }
    return JSON.parse(body);
}

/**
 * Uploads one or more audio files and clones one voice from them. Returns the stored voice.
 *
 * One file uses the native multipart upload of expo-file-system: the file is streamed from disk
 * and this path is proven on devices. It can send only one file per request, so several files
 * go through expo/fetch with FormData. expo/fetch reads each `File` with `bytes()` into memory,
 * takes the part's filename and type from `name` and `type`, and sets the Content-Type header
 * with the boundary itself. Do not use a { uri } FormData entry: expo/fetch does not support it.
 */
export async function uploadVoice(opts: {
    files: { uri: string; mimeType: string }[];
    name: string;
    consent: boolean;
}): Promise<Voice> {
    const files = opts.files.map(({ uri }) => new File(uri));
    if (files.some((file) => !file.exists)) throw new Error('Datei nicht lesbar');
    const fields = { name: opts.name, consent: opts.consent ? 'true' : 'false' };
    const headers = await authHeaders();

    if (files.length === 1) {
        const result = await files[0].upload(BACKEND_VOICE_URL, {
            uploadType: UploadType.MULTIPART,
            fieldName: 'file',
            mimeType: opts.files[0].mimeType,
            parameters: fields,
            headers,
        });
        return parseUpload(result.status, result.body);
    }

    const form = new FormData();
    form.append('name', fields.name);
    form.append('consent', fields.consent);
    for (const file of files) form.append('file', file);
    const response = await expoFetch(BACKEND_VOICE_URL, { method: 'POST', headers, body: form });
    return parseUpload(response.status, await response.text());
}

/** Deletes the user's cloned voice. */
export async function deleteVoice(): Promise<void> {
    const response = await fetch(BACKEND_VOICE_URL, {
        method: 'DELETE',
        headers: await authHeaders(),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
}
