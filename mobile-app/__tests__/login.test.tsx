import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import LoginScreen from '../app/login';

// Note: this test lives outside app/, because expo-router turns every file in app/ into a route.

jest.mock('lucide-react-native', () => new Proxy({}, { get: () => () => null }));

const mockSignIn = jest.fn<(email: string, password: string) => Promise<string | null>>();
const mockRequestCode = jest.fn<(email: string) => Promise<string | null>>();
const mockVerifyCode = jest.fn<(email: string, code: string) => Promise<string | null>>();
jest.mock('../context/AuthContext', () => ({
    useAuth: () => ({ signIn: mockSignIn, requestCode: mockRequestCode, verifyCode: mockVerifyCode }),
}));

const button = (name: string) => screen.getByRole('button', { name });
const press = (name: string) => fireEvent.press(button(name));
const type = (label: string, text: string) => fireEvent.changeText(screen.getByLabelText(label), text);
const advance = (ms: number) => act(async () => { jest.advanceTimersByTime(ms); });

/** Enters an email and requests a code. */
async function requestCode() {
    await type('E-Mail', 'a@b.de');
    await press('Code anfordern');
}

beforeEach(async () => {
    jest.useFakeTimers();
    jest.clearAllMocks();
    mockSignIn.mockResolvedValue(null);
    mockRequestCode.mockResolvedValue(null);
    mockVerifyCode.mockResolvedValue(null);
    await render(<LoginScreen />);
});

afterEach(() => {
    jest.useRealTimers();
});

describe('LoginScreen code login', () => {
    it('opens the code step after requesting a code', async () => {
        await requestCode();

        expect(mockRequestCode).toHaveBeenCalledWith('a@b.de');
        expect(screen.getByLabelText('Code')).toBeTruthy();
    });

    it('stays on the email step and shows the error when the request fails', async () => {
        mockRequestCode.mockResolvedValue('Keine Verbindung.');

        await requestCode();

        expect(screen.getByText('Fehler: Keine Verbindung.')).toBeTruthy();
        expect(screen.queryByLabelText('Code')).toBeNull();
    });

    it('accepts a pasted code with a space', async () => {
        await requestCode();
        await type('Code', '123 456');
        await press('Anmelden');

        expect(mockVerifyCode).toHaveBeenCalledWith('a@b.de', '123456');
    });

    it('needs six digits and does not submit on its own', async () => {
        await requestCode();

        await type('Code', '12345');
        await press('Anmelden');
        await type('Code', '123456');

        expect(mockVerifyCode).not.toHaveBeenCalled();
    });

    it('keeps the code step and the error when the code is wrong', async () => {
        mockVerifyCode.mockResolvedValue('Code ist falsch.');
        await requestCode();
        await type('Code', '123456');
        await press('Anmelden');
        await advance(5000);

        expect(screen.getByText('Fehler: Code ist falsch.')).toBeTruthy();
        expect(screen.getByLabelText('Code')).toBeTruthy();
    });

    it('blocks a new code for 60 seconds, then sends one', async () => {
        await requestCode();

        await advance(59_000);
        await press('Neuen Code senden');
        expect(mockRequestCode).toHaveBeenCalledTimes(1);

        await advance(1000);
        await press('Neuen Code senden');

        expect(mockRequestCode).toHaveBeenCalledTimes(2);
        expect(screen.getByText('Nur der neueste Code gilt.')).toBeTruthy();
    });

    it('keeps the email when switching modes', async () => {
        await requestCode();
        await press('Andere E-Mail');

        expect(screen.getByLabelText('E-Mail').props.value).toBe('a@b.de');

        await press('Mit Passwort anmelden');

        expect(screen.getByLabelText('E-Mail').props.value).toBe('a@b.de');
    });
});

describe('LoginScreen password login', () => {
    it('still signs in with email and password', async () => {
        await press('Mit Passwort anmelden');
        await type('E-Mail', 'a@b.de');
        await type('Passwort', 'pw');
        await press('Anmelden');

        expect(mockSignIn).toHaveBeenCalledWith('a@b.de', 'pw');
        expect(mockRequestCode).not.toHaveBeenCalled();
    });

    it('can switch back to the code login', async () => {
        await press('Mit Passwort anmelden');
        await press('Mit Code anmelden');

        expect(button('Code anfordern')).toBeTruthy();
    });
});
