import { afterEach, describe, expect, it, jest } from '@jest/globals';

type Module = typeof import('../supabase');
type AppStateListener = (state: string) => void;
type Session = { access_token?: string } | null;

const URL = 'https://project.supabase.co';
const KEY = 'anon-key';

const mockAuthStorage = { name: 'secure-auth-storage' };

function mockSupabaseClient(session: Session) {
    return {
        auth: {
            getSession: jest.fn(async () => ({ data: { session } })),
            startAutoRefresh: jest.fn(),
            stopAutoRefresh: jest.fn(),
        },
    };
}

// The module reads its config and registers listeners when it loads, so every test loads it fresh.
function load({ configured, session = null }: { configured: boolean; session?: Session }) {
    jest.resetModules();
    const client = mockSupabaseClient(session);
    const createClient = jest.fn((..._args: unknown[]) => client);
    const addEventListener = jest.fn();

    jest.doMock('../config', () => ({
        SUPABASE_URL: configured ? URL : '',
        SUPABASE_KEY: configured ? KEY : '',
    }));
    jest.doMock('@supabase/supabase-js', () => ({ createClient }));
    jest.doMock('react-native', () => ({ AppState: { addEventListener } }));
    jest.doMock('react-native-url-polyfill/auto', () => ({}));
    jest.doMock('../authStorage', () => ({ authStorage: mockAuthStorage }));

    const module = require('../supabase') as Module;
    return { module, client, createClient, addEventListener };
}

function appStateListener(addEventListener: jest.Mock): AppStateListener {
    return addEventListener.mock.calls[0][1] as AppStateListener;
}

function authOptions(createClient: jest.Mock): unknown {
    const options = createClient.mock.calls[0][2] as { auth: unknown };
    return options.auth;
}

afterEach(() => {
    jest.dontMock('../config');
    jest.dontMock('@supabase/supabase-js');
    jest.dontMock('react-native');
    jest.dontMock('react-native-url-polyfill/auto');
    jest.dontMock('../authStorage');
    jest.resetModules();
});

describe('without Supabase config', () => {
    it('has no client', () => {
        const { module, createClient } = load({ configured: false });

        expect(module.isSupabaseConfigured).toBe(false);
        expect(module.supabase).toBeNull();
        expect(createClient).not.toHaveBeenCalled();
    });

    it('returns empty auth headers without throwing', async () => {
        const { module } = load({ configured: false });

        await expect(module.authHeaders()).resolves.toEqual({});
    });

    it('does not listen to app state changes', () => {
        const { addEventListener } = load({ configured: false });

        expect(addEventListener).not.toHaveBeenCalled();
    });
});

describe('client creation', () => {
    it('uses the project URL and key', () => {
        const { module, client, createClient } = load({ configured: true });

        expect(module.isSupabaseConfigured).toBe(true);
        expect(module.supabase).toBe(client);
        expect(createClient).toHaveBeenCalledWith(URL, KEY, expect.anything());
    });

    it('stores the session in the secure auth storage and persists it', () => {
        const { createClient } = load({ configured: true });

        expect(authOptions(createClient)).toMatchObject({
            storage: mockAuthStorage,
            persistSession: true,
            autoRefreshToken: true,
        });
    });

    it('does not detect the session in the URL', () => {
        const { createClient } = load({ configured: true });

        expect(authOptions(createClient)).toMatchObject({ detectSessionInUrl: false });
    });
});

describe('authHeaders', () => {
    it('returns a bearer header when there is a session', async () => {
        const { module } = load({ configured: true, session: { access_token: 'abc123' } });

        await expect(module.authHeaders()).resolves.toEqual({ Authorization: 'Bearer abc123' });
    });

    it('returns empty headers when there is no session', async () => {
        const { module } = load({ configured: true, session: null });

        await expect(module.authHeaders()).resolves.toEqual({});
    });

    it('returns empty headers when the session has no access token', async () => {
        const { module } = load({ configured: true, session: {} });

        await expect(module.authHeaders()).resolves.toEqual({});
    });

    it('asks Supabase for the session on every call so expired tokens get refreshed', async () => {
        const { module, client } = load({ configured: true, session: { access_token: 't' } });

        await module.authHeaders();
        await module.authHeaders();

        expect(client.auth.getSession).toHaveBeenCalledTimes(2);
    });
});

describe('auto refresh', () => {
    it('listens to app state changes once', () => {
        const { addEventListener } = load({ configured: true });

        expect(addEventListener).toHaveBeenCalledTimes(1);
        expect(addEventListener).toHaveBeenCalledWith('change', expect.any(Function));
    });

    it('starts refreshing when the app becomes active', () => {
        const { client, addEventListener } = load({ configured: true });

        appStateListener(addEventListener)('active');

        expect(client.auth.startAutoRefresh).toHaveBeenCalledTimes(1);
        expect(client.auth.stopAutoRefresh).not.toHaveBeenCalled();
    });

    it.each(['background', 'inactive'])('stops refreshing when the app is %s', (state) => {
        const { client, addEventListener } = load({ configured: true });

        appStateListener(addEventListener)(state);

        expect(client.auth.stopAutoRefresh).toHaveBeenCalledTimes(1);
        expect(client.auth.startAutoRefresh).not.toHaveBeenCalled();
    });
});
