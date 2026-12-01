import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import {
    deleteChatRemote,
    loadChatsForStart,
    loadLocalChats,
    mergeChats,
    persistLocal,
    pushChat,
    syncChats,
} from '../chatSync';
import { readChats, writeChats } from '../chatStorage';
import { BACKEND_CHATS_URL } from '../config';
import { backendFetch } from '../backend';
import { Chat } from '../types';

jest.mock('../chatStorage', () => ({
    readChats: jest.fn(),
    writeChats: jest.fn(),
}));
jest.mock('../backend', () => ({ backendFetch: jest.fn() }));

const mockReadChats = jest.mocked(readChats);
const mockWriteChats = jest.mocked(writeChats);
const mockBackendFetch = jest.mocked(backendFetch);

function chat(id: string, timestamp: number, messageCount: number): Chat {
    return {
        id,
        title: id,
        timestamp,
        messages: Array.from({ length: messageCount }, (_, i) => ({
            id: `${id}-m${i}`,
            role: 'user' as const,
            content: `Nachricht ${i}`,
        })),
    };
}

const ids = (chats: Chat[]) => chats.map((c) => c.id);

function deferred<T>() {
    let resolve!: (value: T) => void;
    const promise = new Promise<T>((res) => {
        resolve = res;
    });
    return { promise, resolve };
}

const jsonResponse = (body: unknown) => ({ json: async () => body }) as unknown as Response;

// GET returns `remote` (a value or a promise), PUT (pushChat) always works.
function mockBackend(remote: Chat[] | Promise<Chat[]>) {
    mockBackendFetch.mockImplementation(async (_url: string, opts?: { method?: string }) => {
        if (opts?.method === 'PUT') return jsonResponse(null);
        return jsonResponse(await remote);
    });
}

let warnSpy: jest.SpiedFunction<typeof console.warn>;

beforeEach(() => {
    jest.resetAllMocks();
    jest.spyOn(console, 'log').mockImplementation(() => {});
    warnSpy = jest.spyOn(console, 'warn').mockImplementation(() => {});
});

afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
});

describe('mergeChats', () => {
    it('never loses a local chat', () => {
        const merged = mergeChats([chat('local', 100, 1)], [chat('remote', 200, 1)]);
        expect(ids(merged)).toEqual(['remote', 'local']);
    });

    it('keeps local chats when the backend has none', () => {
        const local = [chat('a', 200, 2), chat('b', 100, 1)];
        expect(mergeChats(local, [])).toEqual(local);
    });

    it('takes the chat with more messages for the same id', () => {
        const richLocal = chat('a', 100, 3);
        const poorRemote = chat('a', 200, 1);
        expect(mergeChats([richLocal], [poorRemote])).toEqual([richLocal]);

        const poorLocal = chat('a', 200, 1);
        const richRemote = chat('a', 100, 3);
        expect(mergeChats([poorLocal], [richRemote])).toEqual([richRemote]);
    });

    it('takes the newer chat when the message count is the same', () => {
        const older = chat('a', 100, 2);
        const newer = chat('a', 200, 2);
        expect(mergeChats([older], [newer])).toEqual([newer]);
        expect(mergeChats([newer], [older])).toEqual([newer]);
    });

    it('sorts the result newest first', () => {
        const merged = mergeChats(
            [chat('mid', 200, 1), chat('old', 100, 1)],
            [chat('new', 300, 1)]
        );
        expect(ids(merged)).toEqual(['new', 'mid', 'old']);
    });
});

describe('loadChatsForStart', () => {
    it('returns merged chats when the backend is fast', async () => {
        mockReadChats.mockResolvedValue(JSON.stringify([chat('local', 100, 1)]));
        mockBackend([chat('remote', 200, 1)]);

        const result = await loadChatsForStart();

        expect(ids(result.chats)).toEqual(['remote', 'local']);
        expect(result.later).toBeNull();
    });

    it('returns local chats now and the sync later when the backend is slow', async () => {
        jest.useFakeTimers();
        mockReadChats.mockResolvedValue(JSON.stringify([chat('local', 100, 1)]));
        const remote = deferred<Chat[]>();
        mockBackend(remote.promise);

        const start = loadChatsForStart();
        await jest.advanceTimersByTimeAsync(600);
        const result = await start;

        expect(ids(result.chats)).toEqual(['local']);
        expect(result.later).not.toBeNull();

        remote.resolve([chat('remote', 200, 1)]);
        const later = await result.later;
        expect(ids(later!)).toEqual(['remote', 'local']);
    });

    it('waits for the backend when there are no local chats', async () => {
        jest.useFakeTimers();
        mockReadChats.mockResolvedValue(null);
        const remote = deferred<Chat[]>();
        mockBackend(remote.promise);

        let done = false;
        const start = loadChatsForStart().then((r) => {
            done = true;
            return r;
        });
        await jest.advanceTimersByTimeAsync(5_000);
        expect(done).toBe(false);

        remote.resolve([chat('remote', 200, 1)]);
        const result = await start;

        expect(ids(result.chats)).toEqual(['remote']);
        expect(result.later).toBeNull();
    });
});

describe('loadLocalChats', () => {
    it('returns the stored chats', async () => {
        const stored = [chat('a', 100, 2)];
        mockReadChats.mockResolvedValue(JSON.stringify(stored));

        const result = await loadLocalChats();

        expect(result).toEqual(stored);
    });

    it('returns no chats when nothing is stored', async () => {
        mockReadChats.mockResolvedValue(null);

        await expect(loadLocalChats()).resolves.toEqual([]);
    });

    it('returns no chats when the stored text is empty', async () => {
        mockReadChats.mockResolvedValue('');

        await expect(loadLocalChats()).resolves.toEqual([]);
    });

    it('returns no chats when the stored text is not valid JSON', async () => {
        mockReadChats.mockResolvedValue('{not json');

        await expect(loadLocalChats()).resolves.toEqual([]);
    });

    it.each(['null', '{}', '"text"'])(
        'returns no chats when the stored JSON is not a list (%s)',
        async (raw) => {
            mockReadChats.mockResolvedValue(raw);

            await expect(loadLocalChats()).resolves.toEqual([]);
        }
    );

    it('adds an id to stored messages that have none', async () => {
        const withoutId = { ...chat('a', 100, 1), messages: [{ role: 'user', content: 'Hallo' }] };
        mockReadChats.mockResolvedValue(JSON.stringify([withoutId]));

        const [result] = await loadLocalChats();

        expect(result.messages[0].id).toBeTruthy();
    });
});

describe('syncChats when the backend is unreachable', () => {
    it('returns null when the request fails', async () => {
        mockBackendFetch.mockRejectedValue(new Error('Network request failed'));

        const result = await syncChats([chat('local', 100, 1)]);

        expect(result).toBeNull();
    });

    it('returns null when the backend answers with an error status', async () => {
        mockBackendFetch.mockRejectedValue(new Error('HTTP 500'));

        const result = await syncChats([chat('local', 100, 1)]);

        expect(result).toBeNull();
    });

    it('returns null when the response body is not valid JSON', async () => {
        mockBackendFetch.mockResolvedValue({
            json: async () => {
                throw new SyntaxError('Unexpected token');
            },
        } as unknown as Response);

        const result = await syncChats([chat('local', 100, 1)]);

        expect(result).toBeNull();
    });

    it('logs a warning with the error', async () => {
        const error = new Error('Network request failed');
        mockBackendFetch.mockRejectedValue(error);

        await syncChats([]);

        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('Backend unreachable'), error);
    });

    it('does not push anything', async () => {
        mockBackendFetch.mockRejectedValue(new Error('offline'));

        await syncChats([chat('local', 100, 1)]);

        expect(mockBackendFetch).toHaveBeenCalledTimes(1);
    });
});

describe('loadChatsForStart when the backend is unreachable', () => {
    it('returns the local chats and no later sync', async () => {
        const local = [chat('local', 100, 1)];
        mockReadChats.mockResolvedValue(JSON.stringify(local));
        mockBackendFetch.mockRejectedValue(new Error('offline'));

        const result = await loadChatsForStart();

        expect(result.chats).toEqual(local);
        expect(result.later).toBeNull();
    });

    it('returns no chats on a new device without crashing', async () => {
        mockReadChats.mockResolvedValue(null);
        mockBackendFetch.mockRejectedValue(new Error('offline'));

        const result = await loadChatsForStart();

        expect(result.chats).toEqual([]);
        expect(result.later).toBeNull();
    });
});

describe('pushChat', () => {
    it('sends the chat with PUT to the chat URL', async () => {
        const toPush = chat('abc', 100, 2);
        mockBackendFetch.mockResolvedValue(jsonResponse(null));

        await pushChat(toPush);

        expect(mockBackendFetch).toHaveBeenCalledTimes(1);
        expect(mockBackendFetch).toHaveBeenCalledWith(`${BACKEND_CHATS_URL}/abc`, {
            method: 'PUT',
            json: toPush,
        });
    });

    it('does not throw when the request fails', async () => {
        mockBackendFetch.mockRejectedValue(new Error('HTTP 503'));

        await expect(pushChat(chat('abc', 100, 1))).resolves.toBeUndefined();
    });

    it('logs the failure with the chat id', async () => {
        const error = new Error('HTTP 503');
        mockBackendFetch.mockRejectedValue(error);

        await pushChat(chat('abc', 100, 1));

        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('abc'), error);
    });
});

describe('deleteChatRemote', () => {
    it('sends DELETE to the chat URL', async () => {
        mockBackendFetch.mockResolvedValue(jsonResponse(null));

        await deleteChatRemote('abc');

        expect(mockBackendFetch).toHaveBeenCalledTimes(1);
        expect(mockBackendFetch).toHaveBeenCalledWith(`${BACKEND_CHATS_URL}/abc`, {
            method: 'DELETE',
        });
        expect(warnSpy).not.toHaveBeenCalled();
    });

    it('does not throw when the request fails', async () => {
        mockBackendFetch.mockRejectedValue(new Error('Network request failed'));

        await expect(deleteChatRemote('abc')).resolves.toBeUndefined();
    });

    it('logs the failure with the chat id', async () => {
        const error = new Error('Network request failed');
        mockBackendFetch.mockRejectedValue(error);

        await deleteChatRemote('abc');

        expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('abc'), error);
    });
});

describe('persistLocal', () => {
    it('writes the full chat list as JSON', async () => {
        const chats = [chat('a', 200, 2), chat('b', 100, 1)];

        await persistLocal(chats);

        expect(mockWriteChats).toHaveBeenCalledTimes(1);
        expect(mockWriteChats).toHaveBeenCalledWith(JSON.stringify(chats));
    });

    it('writes an empty list as an empty JSON array', async () => {
        await persistLocal([]);

        expect(mockWriteChats).toHaveBeenCalledWith('[]');
    });

    it('passes on a write error to the caller', async () => {
        mockWriteChats.mockRejectedValue(new Error('disk full'));

        await expect(persistLocal([chat('a', 100, 1)])).rejects.toThrow('disk full');
    });
});
