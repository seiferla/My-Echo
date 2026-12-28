import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { deleteVoice, fetchVoice, uploadVoice } from '../voice';
import { BACKEND_VOICE_URL } from '../config';

type UploadResult = { status: number; body: string };

const mockUpload = jest.fn<(url: string, options: unknown) => Promise<UploadResult>>();
const mockFileState = { exists: true };
const mockFileUris: string[] = [];

const mockExpoFetch = jest.fn<(url: string, init: object) => Promise<unknown>>();
jest.mock('expo/fetch', () => ({
    fetch: (url: string, init: object) => mockExpoFetch(url, init),
}));
jest.mock('expo-file-system', () => ({
    UploadType: { MULTIPART: 'MULTIPART' },
    File: class {
        uri: string;
        constructor(uri: string) {
            this.uri = uri;
            mockFileUris.push(uri);
        }
        get exists() {
            return mockFileState.exists;
        }
        upload(url: string, options: unknown) {
            return mockUpload(url, options);
        }
    },
}));
jest.mock('../supabase', () => ({
    authHeaders: async () => ({ Authorization: 'Bearer test' }),
}));

const AUTH = { Authorization: 'Bearer test' };

const VOICE = { voiceId: 'v1', name: 'Anna', createdAt: 1, consentedAt: 2 };

const FILE = { uri: 'file:///sample.m4a', mimeType: 'audio/mp4' };
const SECOND = { uri: 'file:///second.mp3', mimeType: 'audio/mpeg' };
const UPLOAD_OPTS = { files: [FILE], name: 'Anna', consent: true };
const SEVERAL = { ...UPLOAD_OPTS, files: [FILE, SECOND] };

let fetchSpy: jest.SpiedFunction<typeof fetch>;

function answerWith(status: number, body: unknown = null) {
    fetchSpy.mockResolvedValue({
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
    } as Response);
}

function uploadAnswers(status: number, body = '') {
    mockUpload.mockResolvedValue({ status, body });
}

beforeEach(() => {
    mockFileState.exists = true;
    mockFileUris.length = 0;
    mockUpload.mockReset();
    mockExpoFetch.mockReset();
    fetchSpy = jest.spyOn(globalThis, 'fetch');
});

afterEach(() => {
    jest.restoreAllMocks();
});

describe('fetchVoice', () => {
    it('calls the voice endpoint with the auth headers', async () => {
        answerWith(200, VOICE);

        await fetchVoice();

        expect(fetchSpy).toHaveBeenCalledWith(BACKEND_VOICE_URL, { headers: AUTH });
    });

    it('returns the stored voice', async () => {
        answerWith(200, VOICE);

        await expect(fetchVoice()).resolves.toEqual(VOICE);
    });

    it('returns null when no voice is stored', async () => {
        answerWith(200, null);

        await expect(fetchVoice()).resolves.toBeNull();
    });

    it('throws the HTTP status when the answer is not OK', async () => {
        answerWith(401);

        await expect(fetchVoice()).rejects.toThrow('HTTP 401');
    });
});

describe('uploadVoice', () => {
    it('throws "Datei nicht lesbar" when the file is missing', async () => {
        mockFileState.exists = false;

        await expect(uploadVoice(UPLOAD_OPTS)).rejects.toThrow('Datei nicht lesbar');
    });

    it('uploads nothing when the file is missing', async () => {
        mockFileState.exists = false;

        await uploadVoice(UPLOAD_OPTS).catch(() => undefined);

        expect(mockUpload).not.toHaveBeenCalled();
    });

    it('reads the file from the given uri', async () => {
        uploadAnswers(200, JSON.stringify(VOICE));

        await uploadVoice(UPLOAD_OPTS);

        expect(mockFileUris).toEqual([FILE.uri]);
    });

    it('sends a native multipart upload with file field, mime type and auth headers', async () => {
        uploadAnswers(200, JSON.stringify(VOICE));

        await uploadVoice(UPLOAD_OPTS);

        expect(mockUpload).toHaveBeenCalledWith(
            BACKEND_VOICE_URL,
            expect.objectContaining({
                uploadType: 'MULTIPART',
                fieldName: 'file',
                mimeType: 'audio/mp4',
                headers: AUTH,
            }),
        );
    });

    it('sends name and consent=true as string parameters', async () => {
        uploadAnswers(200, JSON.stringify(VOICE));

        await uploadVoice({ ...UPLOAD_OPTS, consent: true });

        expect(mockUpload).toHaveBeenCalledWith(
            BACKEND_VOICE_URL,
            expect.objectContaining({ parameters: { name: 'Anna', consent: 'true' } }),
        );
    });

    it('sends consent=false as the string "false"', async () => {
        uploadAnswers(200, JSON.stringify(VOICE));

        await uploadVoice({ ...UPLOAD_OPTS, consent: false });

        expect(mockUpload).toHaveBeenCalledWith(
            BACKEND_VOICE_URL,
            expect.objectContaining({ parameters: { name: 'Anna', consent: 'false' } }),
        );
    });

    it.each([200, 201, 299])('returns the parsed voice for status %i', async (status) => {
        uploadAnswers(status, JSON.stringify(VOICE));

        await expect(uploadVoice(UPLOAD_OPTS)).resolves.toEqual(VOICE);
    });

    it.each([199, 300, 400, 413, 500])('throws the status and body for status %i', async (status) => {
        uploadAnswers(status, 'voice sample too large');

        await expect(uploadVoice(UPLOAD_OPTS)).rejects.toThrow(`HTTP ${status} voice sample too large`);
    });

    it('trims the error message when the body is empty', async () => {
        uploadAnswers(500, '');

        await expect(uploadVoice(UPLOAD_OPTS)).rejects.toThrow(/^HTTP 500$/);
    });

    it('throws exactly the detail message of the server', async () => {
        const message = 'In der Aufnahme ist zu wenig Sprache.';
        uploadAnswers(422, JSON.stringify({ detail: { code: 'too_little_speech', message } }));

        const error = await uploadVoice(UPLOAD_OPTS).catch((e: Error) => e);

        expect((error as Error).message).toBe(message);
    });

    it.each([
        '{"detail":"voice sample too large"}',
        '{"detail":{"message":42}}',
        '{}',
        'null',
    ])('keeps the status and body when %s has no message text', async (body) => {
        uploadAnswers(413, body);

        const error = await uploadVoice(UPLOAD_OPTS).catch((e: Error) => e);

        expect((error as Error).message).toBe(`HTTP 413 ${body}`);
    });

    it('cuts the error message to 300 characters', async () => {
        uploadAnswers(500, 'x'.repeat(1000));

        const error = await uploadVoice(UPLOAD_OPTS).catch((e: Error) => e);

        expect((error as Error).message).toHaveLength(300);
    });
});

describe('uploadVoice with several files', () => {
    let appended: [string, unknown][];

    beforeEach(() => {
        appended = [];
        // Jest's FormData turns objects into strings; the app's FormData keeps them.
        jest.spyOn(FormData.prototype, 'append').mockImplementation(
            (key: string, value: unknown) => void appended.push([key, value]),
        );
    });

    function answers(status: number, body: string) {
        mockExpoFetch.mockResolvedValue({ status, text: async () => body });
    }

    it('posts all files under "file" in their order, with name and consent', async () => {
        answers(200, JSON.stringify(VOICE));

        await expect(uploadVoice(SEVERAL)).resolves.toEqual(VOICE);

        expect(appended.map(([key, value]) => [key, typeof value === 'string' ? value : (value as { uri: string }).uri])).toEqual([
            ['name', 'Anna'],
            ['consent', 'true'],
            ['file', FILE.uri],
            ['file', SECOND.uri],
        ]);
        expect(mockUpload).not.toHaveBeenCalled();
    });

    it('sends only the auth headers: expo/fetch sets the multipart Content-Type', async () => {
        answers(200, JSON.stringify(VOICE));

        await uploadVoice(SEVERAL);

        expect(mockExpoFetch).toHaveBeenCalledWith(BACKEND_VOICE_URL, {
            method: 'POST',
            headers: AUTH,
            body: expect.any(FormData),
        });
    });

    it('sends nothing when one file is missing', async () => {
        mockFileState.exists = false;

        await expect(uploadVoice(SEVERAL)).rejects.toThrow('Datei nicht lesbar');
        expect(mockExpoFetch).not.toHaveBeenCalled();
    });

    it('throws exactly the detail message of the server', async () => {
        const message = 'Datei 2 konnte nicht gelesen werden.';
        answers(422, JSON.stringify({ detail: { code: 'unreadable_audio', message } }));

        const error = await uploadVoice(SEVERAL).catch((e: Error) => e);

        expect((error as Error).message).toBe(message);
    });

    it('throws the status and body without a message text', async () => {
        answers(413, 'too large');

        await expect(uploadVoice(SEVERAL)).rejects.toThrow('HTTP 413 too large');
    });

    it('passes on a network error', async () => {
        mockExpoFetch.mockRejectedValue(new Error('offline'));

        await expect(uploadVoice(SEVERAL)).rejects.toThrow('offline');
    });
});

describe('deleteVoice', () => {
    it('sends DELETE to the voice endpoint with the auth headers', async () => {
        answerWith(204);

        await deleteVoice();

        expect(fetchSpy).toHaveBeenCalledWith(BACKEND_VOICE_URL, { method: 'DELETE', headers: AUTH });
    });

    it('resolves when the voice was deleted', async () => {
        answerWith(204);

        await expect(deleteVoice()).resolves.toBeUndefined();
    });

    it('throws the HTTP status when the answer is not OK', async () => {
        answerWith(500);

        await expect(deleteVoice()).rejects.toThrow('HTTP 500');
    });
});
