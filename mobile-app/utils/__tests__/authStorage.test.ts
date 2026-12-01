import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { authStorage } from '../authStorage';

// SecureStore as an in-memory map. `__keys` lists what is stored.
jest.mock('expo-secure-store', () => {
    const store = new Map<string, string>();
    return {
        getItemAsync: async (key: string) => store.get(key) ?? null,
        setItemAsync: async (key: string, value: string) => {
            store.set(key, value);
        },
        deleteItemAsync: async (key: string) => {
            store.delete(key);
        },
        __keys: () => [...store.keys()].sort(),
    };
});

const KEY = 'session';
const storedKeys = () => (SecureStore as unknown as { __keys: () => string[] }).__keys();

// Long text with a different char per position, so a wrong chunk order shows up.
const longValue = (length: number) =>
    Array.from({ length }, (_, i) => String.fromCharCode(65 + (i % 26))).join('');

beforeEach(async () => {
    jest.spyOn(console, 'error').mockImplementation(() => {});
    await authStorage.removeItem(KEY);
});

describe('authStorage', () => {
    it('splits a long value into chunks and reads it back unchanged', async () => {
        const value = longValue(4000);
        await authStorage.setItem(KEY, value);

        expect(storedKeys()).toEqual(['session.0', 'session.1', 'session.2', 'session.count']);
        expect(await SecureStore.getItemAsync('session.count')).toBe('3');
        expect((await SecureStore.getItemAsync('session.0'))?.length).toBe(1500);
        expect(await authStorage.getItem(KEY)).toBe(value);
    });

    it('deletes old chunks when the value gets shorter', async () => {
        await authStorage.setItem(KEY, longValue(4000));
        const shortValue = longValue(1000);
        await authStorage.setItem(KEY, shortValue);

        expect(storedKeys()).toEqual(['session.0', 'session.count']);
        expect(await authStorage.getItem(KEY)).toBe(shortValue);
    });

    it('returns null when a chunk is missing', async () => {
        await authStorage.setItem(KEY, longValue(4000));
        await SecureStore.deleteItemAsync('session.1');

        expect(await authStorage.getItem(KEY)).toBeNull();
    });

    it('returns null when nothing is stored', async () => {
        expect(await authStorage.getItem(KEY)).toBeNull();
    });
});

describe('authStorage when SecureStore fails', () => {
    afterEach(() => {
        jest.restoreAllMocks();
    });

    it('getItem returns null and logs the error without the stored value', async () => {
        await authStorage.setItem(KEY, 'secret-session');
        const error = new Error('keychain locked');
        jest.spyOn(SecureStore, 'getItemAsync').mockRejectedValue(error);
        const consoleError = jest.spyOn(console, 'error').mockImplementation(() => {});

        const result = await authStorage.getItem(KEY);

        expect(result).toBeNull();
        expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('getItem failed'), error);
        expect(JSON.stringify(consoleError.mock.calls)).not.toContain('secret-session');
    });

    it('setItem throws so a failed login save is not hidden', async () => {
        const error = new Error('keychain full');
        jest.spyOn(SecureStore, 'setItemAsync').mockRejectedValue(error);

        await expect(authStorage.setItem(KEY, 'secret-session')).rejects.toBe(error);
    });

    it('removeItem logs the error and does not throw', async () => {
        const error = new Error('keychain locked');
        jest.spyOn(SecureStore, 'deleteItemAsync').mockRejectedValue(error);
        const consoleError = jest.spyOn(console, 'error').mockImplementation(() => {});

        await expect(authStorage.removeItem(KEY)).resolves.toBeUndefined();

        expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('removeItem failed'), error);
    });
});

describe('authStorage on web', () => {
    const localStorageItems = new Map<string, string>();

    beforeEach(() => {
        localStorageItems.clear();
        jest.replaceProperty(Platform, 'OS', 'web');
        Object.defineProperty(globalThis, 'localStorage', {
            configurable: true,
            value: {
                getItem: (key: string) => localStorageItems.get(key) ?? null,
                setItem: (key: string, value: string) => {
                    localStorageItems.set(key, value);
                },
                removeItem: (key: string) => {
                    localStorageItems.delete(key);
                },
            },
        });
    });

    afterEach(() => {
        Reflect.deleteProperty(globalThis, 'localStorage');
        jest.restoreAllMocks();
    });

    it('stores the whole value in localStorage without chunking', async () => {
        const value = longValue(4000);

        await authStorage.setItem(KEY, value);

        expect(localStorageItems.get(KEY)).toBe(value);
        expect(storedKeys()).toEqual([]);
    });

    it('reads the value back', async () => {
        await authStorage.setItem(KEY, 'session-value');

        expect(await authStorage.getItem(KEY)).toBe('session-value');
    });

    it('removes the value from localStorage', async () => {
        await authStorage.setItem(KEY, 'session-value');

        await authStorage.removeItem(KEY);

        expect(await authStorage.getItem(KEY)).toBeNull();
    });
});
