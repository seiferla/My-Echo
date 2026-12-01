import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { storage } from '../storage';

jest.mock('expo-secure-store', () => {
    const mockStore = new Map<string, string>();
    return {
        getItemAsync: jest.fn(async (key: string) => mockStore.get(key) ?? null),
        setItemAsync: jest.fn(async (key: string, value: string) => {
            mockStore.set(key, value);
        }),
        deleteItemAsync: jest.fn(async (key: string) => {
            mockStore.delete(key);
        }),
        __clear: () => mockStore.clear(),
    };
});

// Platform.OS is read on every call, so tests can switch it.
jest.mock('react-native', () => ({ Platform: { OS: 'ios' } }));

const secureStore = SecureStore as jest.Mocked<typeof SecureStore> & { __clear: () => void };

function installFakeLocalStorage() {
    const items = new Map<string, string>();
    const fake = {
        getItem: jest.fn((key: string) => items.get(key) ?? null),
        setItem: jest.fn((key: string, value: string) => {
            items.set(key, value);
        }),
        removeItem: jest.fn((key: string) => {
            items.delete(key);
        }),
    };
    Object.defineProperty(globalThis, 'localStorage', { value: fake, configurable: true });
    return fake;
}

let consoleError: ReturnType<typeof jest.spyOn>;

beforeEach(() => {
    secureStore.__clear();
    jest.clearAllMocks();
    Platform.OS = 'ios';
    consoleError = jest.spyOn(console, 'error').mockImplementation(() => {});
});

afterEach(() => {
    Reflect.deleteProperty(globalThis, 'localStorage');
    jest.restoreAllMocks();
});

describe('storage on native', () => {
    it('reads back a value that was stored', async () => {
        await storage.setItem('token', 'abc');

        expect(await storage.getItem('token')).toBe('abc');
        expect(secureStore.setItemAsync).toHaveBeenCalledWith('token', 'abc');
    });

    it('returns null for a key that does not exist', async () => {
        expect(await storage.getItem('missing')).toBeNull();
    });

    it('removes a stored value', async () => {
        await storage.setItem('token', 'abc');

        await storage.removeItem('token');

        expect(await storage.getItem('token')).toBeNull();
        expect(secureStore.deleteItemAsync).toHaveBeenCalledWith('token');
    });

    describe('when SecureStore fails', () => {
        it('getItem returns null and logs the error', async () => {
            const error = new Error('read failed');
            secureStore.getItemAsync.mockRejectedValueOnce(error);

            const result = await storage.getItem('token');

            expect(result).toBeNull();
            expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('getItem failed'), error);
        });

        it('setItem logs the error and rethrows it', async () => {
            const error = new Error('write failed');
            secureStore.setItemAsync.mockRejectedValueOnce(error);

            await expect(storage.setItem('token', 'abc')).rejects.toBe(error);

            expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('setItem failed'), error);
        });

        it('removeItem logs the error and does not throw', async () => {
            const error = new Error('delete failed');
            secureStore.deleteItemAsync.mockRejectedValueOnce(error);

            await expect(storage.removeItem('token')).resolves.toBeUndefined();

            expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('removeItem failed'), error);
        });
    });
});

describe('storage on web', () => {
    let localStorageFake: ReturnType<typeof installFakeLocalStorage>;

    beforeEach(() => {
        Platform.OS = 'web';
        localStorageFake = installFakeLocalStorage();
    });

    it('reads back a value that was stored', async () => {
        await storage.setItem('token', 'abc');

        expect(await storage.getItem('token')).toBe('abc');
        expect(localStorageFake.setItem).toHaveBeenCalledWith('token', 'abc');
    });

    it('returns null for a key that does not exist', async () => {
        expect(await storage.getItem('missing')).toBeNull();
    });

    it('removes a stored value', async () => {
        await storage.setItem('token', 'abc');

        await storage.removeItem('token');

        expect(await storage.getItem('token')).toBeNull();
    });

    it('does not touch SecureStore', async () => {
        await storage.setItem('token', 'abc');
        await storage.getItem('token');
        await storage.removeItem('token');

        expect(secureStore.setItemAsync).not.toHaveBeenCalled();
        expect(secureStore.getItemAsync).not.toHaveBeenCalled();
        expect(secureStore.deleteItemAsync).not.toHaveBeenCalled();
    });

    describe('when localStorage fails', () => {
        it('getItem returns null and logs the error', async () => {
            const error = new Error('blocked');
            localStorageFake.getItem.mockImplementationOnce(() => {
                throw error;
            });

            const result = await storage.getItem('token');

            expect(result).toBeNull();
            expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('getItem failed'), error);
        });

        it('setItem logs the error and rethrows it', async () => {
            const error = new Error('quota exceeded');
            localStorageFake.setItem.mockImplementationOnce(() => {
                throw error;
            });

            await expect(storage.setItem('token', 'abc')).rejects.toBe(error);

            expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('setItem failed'), error);
        });

        it('removeItem logs the error and does not throw', async () => {
            const error = new Error('blocked');
            localStorageFake.removeItem.mockImplementationOnce(() => {
                throw error;
            });

            await expect(storage.removeItem('token')).resolves.toBeUndefined();

            expect(consoleError).toHaveBeenCalledWith(expect.stringContaining('removeItem failed'), error);
        });
    });
});
