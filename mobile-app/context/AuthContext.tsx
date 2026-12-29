import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { isAuthRetryableFetchError } from '@supabase/supabase-js';
import type { AuthError, Session } from '@supabase/supabase-js';
import { supabase } from '../utils/supabase';
import { deleteAccount as deleteAccountRequest } from '../utils/account';
import { setLocalUser } from '../utils/localUser';
import { stopSpeaking } from '../utils/tts';

const TAG = '[myEcho][Auth]';

interface AuthContextType {
    session: Session | null;
    isLoading: boolean;
    /** Returns an error message for the user, or null on success. */
    signIn: (email: string, password: string) => Promise<string | null>;
    /** Sends a 6-digit login code by e-mail. Returns an error message or null. */
    requestCode: (email: string) => Promise<string | null>;
    /** Signs in with the code from the e-mail. Returns an error message or null. */
    verifyCode: (email: string, code: string) => Promise<string | null>;
    signOut: () => Promise<void>;
    /** Deletes the account (voice at Mistral + Supabase user). Returns an error message or null. */
    deleteAccount: () => Promise<string | null>;
}

const AuthContext = createContext<AuthContextType>({
    session: null,
    isLoading: true,
    signIn: () => Promise.resolve('Anmeldung nicht verfügbar.'),
    requestCode: () => Promise.resolve('Anmeldung nicht verfügbar.'),
    verifyCode: () => Promise.resolve('Anmeldung nicht verfügbar.'),
    signOut: async () => {},
    deleteAccount: () => Promise.resolve('Konto-Löschung nicht verfügbar.'),
});

// These errors depend on whether the account exists. Showing them would tell a stranger
// which e-mail addresses have an account, so the app acts as if the code was sent.
const SILENT_CODE_ERRORS = new Set(['otp_disabled', 'signup_disabled', 'over_email_send_rate_limit']);

const NOT_CONFIGURED = 'Login ist nicht eingerichtet (Supabase-Konfiguration fehlt).';

function toMessage(error: AuthError): string {
    if (isAuthRetryableFetchError(error)) {
        return 'Keine Verbindung. Bitte Internet prüfen und erneut versuchen.';
    }
    switch (error.code) {
        case 'invalid_credentials':
            return 'E-Mail oder Passwort ist falsch.';
        case 'over_request_rate_limit':
            return 'Zu viele Versuche. Bitte kurz warten.';
        default:
            return 'Anmeldung fehlgeschlagen. Bitte erneut versuchen.';
    }
}

/** Holds the Supabase session. Login goes straight to Supabase; the backend only sees the access token. */
export function AuthProvider({ children }: Readonly<{ children: React.ReactNode }>) {
    const [session, setSession] = useState<Session | null>(null);
    const [isLoading, setIsLoading] = useState(true);

    // Set the local data owner BEFORE the session: the app screens mount only after
    // that, so they read the data of this account only.
    const applySession = (next: Session | null): void => {
        setLocalUser(next?.user.id ?? null);
        setSession(next);
    };

    useEffect(() => {
        if (!supabase) {
            console.warn(`${TAG} Supabase not configured (EXPO_PUBLIC_SUPABASE_URL/KEY missing)`);
            setIsLoading(false);
            return;
        }

        supabase.auth
            .getSession()
            .then(({ data }) => applySession(data.session))
            .catch((e) => console.warn(`${TAG} getSession failed: ${e?.message ?? e}`))
            .finally(() => setIsLoading(false));

        const { data } = supabase.auth.onAuthStateChange((_event, next) => {
            applySession(next);
        });
        return () => data.subscription.unsubscribe();
    }, []);

    const signIn = async (email: string, password: string): Promise<string | null> => {
        if (!supabase) {
            return NOT_CONFIGURED;
        }
        const { error } = await supabase.auth.signInWithPassword({
            email: email.trim(),
            password,
        });
        if (error) {
            // Never log the email or password.
            console.warn(`${TAG} Sign-in failed: code=${error.code ?? '?'} status=${error.status ?? '?'}`);
            return toMessage(error);
        }
        return null;
    };

    const requestCode = async (email: string): Promise<string | null> => {
        if (!supabase) return NOT_CONFIGURED;
        const { error } = await supabase.auth.signInWithOtp({
            email: email.trim(),
            options: { shouldCreateUser: false },
        });
        if (!error) return null;
        console.warn(`${TAG} Code request failed: code=${error.code ?? '?'} status=${error.status ?? '?'}`);
        if (isAuthRetryableFetchError(error) || error.code === 'over_request_rate_limit') {
            return toMessage(error);
        }
        if (error.code && SILENT_CODE_ERRORS.has(error.code)) return null;
        return 'Code konnte nicht gesendet werden. Bitte später erneut versuchen.';
    };

    const verifyCode = async (email: string, code: string): Promise<string | null> => {
        if (!supabase) return NOT_CONFIGURED;
        // On success onAuthStateChange applies the session.
        const { error } = await supabase.auth.verifyOtp({
            email: email.trim(),
            token: code.replace(/\D/g, ''),
            type: 'email',
        });
        if (!error) return null;
        console.warn(`${TAG} Code check failed: code=${error.code ?? '?'} status=${error.status ?? '?'}`);
        if (error.code === 'otp_expired') {
            return 'Code ist falsch oder abgelaufen. Bitte prüfen oder neuen Code anfordern.';
        }
        return toMessage(error);
    };

    const signOut = async () => {
        if (!supabase) return;
        // Local data stays on purpose: every account has its own files (see localUser.ts).
        stopSpeaking();
        const { error } = await supabase.auth.signOut();
        if (error) console.warn(`${TAG} Sign-out failed: ${error.message}`);
    };

    const deleteAccount = async (): Promise<string | null> => {
        if (!supabase) return 'Konto-Löschung ist nicht eingerichtet (Supabase-Konfiguration fehlt).';
        try {
            await deleteAccountRequest();
        } catch (e) {
            console.warn(`${TAG} Account deletion failed: ${(e as Error)?.message ?? e}`);
            return 'Konto konnte nicht gelöscht werden. Bitte erneut versuchen.';
        }
        stopSpeaking();
        // The user is gone on the server: sign out locally only (no logout call).
        const { error } = await supabase.auth.signOut({ scope: 'local' });
        if (error) console.warn(`${TAG} Local sign-out failed: ${error.message}`);
        setLocalUser(null);
        setSession(null);
        return null;
    };

    // The actions only use module-level supabase and stable state setters.
    const value = useMemo(
        () => ({ session, isLoading, signIn, requestCode, verifyCode, signOut, deleteAccount }),
        [session, isLoading],
    );

    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
    return useContext(AuthContext);
}
