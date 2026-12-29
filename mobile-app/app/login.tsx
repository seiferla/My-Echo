import React, { useEffect, useRef, useState } from 'react';
import {
    View,
    Text,
    Image,
    TextInput,
    TouchableOpacity,
    ScrollView,
    StyleSheet,
    KeyboardAvoidingView,
    Platform,
    ActivityIndicator,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { Eye, EyeOff } from 'lucide-react-native';
import { useAuth } from '../context/AuthContext';

// E-mail code (default) or password; the admin creates accounts. Paste and password-manager
// autofill must keep working. Big fields and fixed labels for TalkBack.
type Mode = 'email' | 'code' | 'password';

const RESEND_COOLDOWN_MS = 60_000;

export default function LoginScreen() {
    const { signIn, requestCode, verifyCode } = useAuth();
    const passwordRef = useRef<React.ComponentRef<typeof TextInput>>(null);
    const [mode, setMode] = useState<Mode>('email');
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [code, setCode] = useState('');
    const [showPassword, setShowPassword] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [resent, setResent] = useState(false);
    const [resendAt, setResendAt] = useState(0);
    const [secondsLeft, setSecondsLeft] = useState(0);

    // Counts down against the clock: timers pause while the user reads the mail in another app.
    useEffect(() => {
        const remaining = () => Math.max(0, Math.ceil((resendAt - Date.now()) / 1000));
        setSecondsLeft(remaining());
        if (remaining() === 0) return;
        const timer = setInterval(() => {
            setSecondsLeft(remaining());
            if (remaining() === 0) clearInterval(timer);
        }, 1000);
        return () => clearInterval(timer);
    }, [resendAt]);

    const hasEmail = email.trim().length > 0;
    const canSubmit = !busy && {
        email: hasEmail,
        code: code.length === 6,
        password: hasEmail && password.length > 0,
    }[mode];
    const canResend = !busy && secondsLeft === 0;
    const submitLabel = mode === 'email' ? 'Code anfordern' : 'Anmelden';

    const switchMode = (next: Mode) => {
        setMode(next);
        setCode('');
        setError(null);
        setResent(false);
    };

    /** Runs one auth call with busy state and error box. Returns true on success. */
    const run = async (action: () => Promise<string | null>): Promise<boolean> => {
        setBusy(true);
        setError(null);
        const message = await action();
        if (message) setError(message);
        setBusy(false);
        return !message;
    };

    const sendCode = async (): Promise<boolean> => {
        const sent = await run(() => requestCode(email));
        if (sent) setResendAt(Date.now() + RESEND_COOLDOWN_MS);
        return sent;
    };

    const submit = async () => {
        if (!canSubmit) return;
        // On a successful login the route guard in _layout.tsx opens the chats.
        if (mode === 'password') await run(() => signIn(email, password));
        else if (mode === 'code') await run(() => verifyCode(email, code));
        else if (await sendCode()) switchMode('code');
    };

    const resend = async () => {
        if (!canResend) return;
        setResent(false);
        if (await sendCode()) {
            setCode('');
            setResent(true);
        }
    };

    const secondaryButton = (label: string, onPress: () => void, disabled = busy, text = label) => (
        <TouchableOpacity
            style={[styles.secondaryButton, disabled && styles.secondaryButtonDisabled]}
            onPress={onPress}
            disabled={disabled}
            accessibilityRole="button"
            accessibilityLabel={label}
            accessibilityState={{ disabled }}
        >
            <Text style={styles.secondaryButtonText}>{text}</Text>
        </TouchableOpacity>
    );

    return (
        <SafeAreaView style={styles.container}>
            <StatusBar style="light" />
            <KeyboardAvoidingView
                style={styles.flex}
                behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            >
                <ScrollView
                    contentContainerStyle={styles.content}
                    keyboardShouldPersistTaps="handled"
                >
                    {/* Decorative: the title below already says "myEcho". */}
                    <Image
                        source={require('../assets/login-logo.png')}
                        style={styles.logo}
                        accessible={false}
                        importantForAccessibility="no"
                    />
                    <Text style={styles.title} accessibilityRole="header">myEcho</Text>
                    <Text style={styles.subtitle}>Mit deinem Konto anmelden</Text>

                    <View style={styles.card}>
                        {mode === 'code' ? (
                            <>
                                <Text style={styles.info}>
                                    Wenn es ein Konto zu dieser E-Mail gibt, kommt gleich ein Code. Bitte auch im Spam-Ordner nachsehen.
                                </Text>
                                <Text style={[styles.label, styles.labelSpaced]}>Code (6 Ziffern)</Text>
                                {/* No maxLength: it would cut a pasted "123 456". */}
                                <TextInput
                                    key="code"
                                    style={[styles.input, styles.codeInput]}
                                    value={code}
                                    onChangeText={(value) => setCode(value.replace(/\D/g, ''))}
                                    accessibilityLabel="Code"
                                    keyboardType="number-pad"
                                    autoComplete="one-time-code"
                                    textContentType="oneTimeCode"
                                    returnKeyType="done"
                                    editable={!busy}
                                />
                            </>
                        ) : (
                            <>
                                <Text style={styles.label}>E-Mail</Text>
                                <TextInput
                                    key="email"
                                    style={styles.input}
                                    value={email}
                                    onChangeText={setEmail}
                                    accessibilityLabel="E-Mail"
                                    placeholder="name@beispiel.de"
                                    placeholderTextColor="#6b7280"
                                    keyboardType="email-address"
                                    autoCapitalize="none"
                                    autoCorrect={false}
                                    autoComplete="email"
                                    textContentType="username"
                                    returnKeyType={mode === 'password' ? 'next' : 'send'}
                                    onSubmitEditing={mode === 'password'
                                        ? () => passwordRef.current?.focus()
                                        : submit}
                                    editable={!busy}
                                />
                            </>
                        )}

                        {mode === 'password' && (
                            <>
                                <Text style={[styles.label, styles.labelSpaced]}>Passwort</Text>
                                <View style={styles.passwordRow}>
                                    <TextInput
                                        ref={passwordRef}
                                        style={[styles.input, styles.passwordInput]}
                                        value={password}
                                        onChangeText={setPassword}
                                        accessibilityLabel="Passwort"
                                        placeholder="Passwort"
                                        placeholderTextColor="#6b7280"
                                        secureTextEntry={!showPassword}
                                        autoCapitalize="none"
                                        autoCorrect={false}
                                        autoComplete="current-password"
                                        textContentType="password"
                                        returnKeyType="go"
                                        onSubmitEditing={submit}
                                        editable={!busy}
                                    />
                                    <TouchableOpacity
                                        style={styles.eyeButton}
                                        onPress={() => setShowPassword((v) => !v)}
                                        accessibilityRole="button"
                                        accessibilityLabel={showPassword ? 'Passwort verbergen' : 'Passwort anzeigen'}
                                    >
                                        {showPassword
                                            ? <EyeOff size={26} color="#374151" />
                                            : <Eye size={26} color="#374151" />}
                                    </TouchableOpacity>
                                </View>
                            </>
                        )}

                        {resent && (
                            <Text style={[styles.info, styles.labelSpaced]} accessibilityLiveRegion="polite">
                                Nur der neueste Code gilt.
                            </Text>
                        )}

                        {error && (
                            <View
                                style={styles.errorBox}
                                accessibilityRole="alert"
                                accessibilityLiveRegion="polite"
                            >
                                <Text style={styles.errorText}>Fehler: {error}</Text>
                            </View>
                        )}

                        <TouchableOpacity
                            style={[styles.button, !canSubmit && styles.buttonDisabled]}
                            onPress={submit}
                            disabled={!canSubmit}
                            accessibilityRole="button"
                            accessibilityLabel={submitLabel}
                            accessibilityState={{ disabled: !canSubmit, busy }}
                        >
                            {busy
                                ? <ActivityIndicator color="#ffffff" />
                                : <Text style={styles.buttonText}>{submitLabel}</Text>}
                        </TouchableOpacity>

                        {mode === 'email' && secondaryButton('Mit Passwort anmelden', () => switchMode('password'))}
                        {mode === 'password' && secondaryButton('Mit Code anmelden', () => switchMode('email'))}
                        {mode === 'code' && (
                            <>
                                {secondaryButton(
                                    'Neuen Code senden',
                                    resend,
                                    !canResend,
                                    secondsLeft > 0 ? `Neuen Code senden (in ${secondsLeft} s)` : 'Neuen Code senden',
                                )}
                                {secondaryButton('Andere E-Mail', () => switchMode('email'))}
                            </>
                        )}
                    </View>

                    <Text style={styles.hint}>
                        Noch kein Konto? Dein Konto wird für dich angelegt. Bitte melde dich beim Administrator.
                    </Text>
                </ScrollView>
            </KeyboardAvoidingView>
        </SafeAreaView>
    );
}

const styles = StyleSheet.create({
    flex: { flex: 1 },
    // Logo colors: navy + gold. Gold only on navy, it is too pale on white.
    container: { flex: 1, backgroundColor: '#14284a' },
    content: { flexGrow: 1, justifyContent: 'center', padding: 24 },

    logo: { width: 120, height: 120, alignSelf: 'center', marginBottom: 16 },
    title: { fontSize: 36, fontWeight: 'bold', color: '#f2c94c', textAlign: 'center' },
    subtitle: { fontSize: 18, color: '#e2e8f0', textAlign: 'center', marginTop: 8, marginBottom: 28 },

    card: {
        backgroundColor: '#ffffff',
        borderRadius: 16,
        borderWidth: 1,
        borderColor: '#e5e7eb',
        padding: 20,
    },
    label: { fontSize: 18, fontWeight: '600', color: '#111827', marginBottom: 8 },
    labelSpaced: { marginTop: 20 },
    input: {
        minHeight: 56,
        borderWidth: 2,
        borderColor: '#9ca3af',
        borderRadius: 12,
        paddingHorizontal: 14,
        fontSize: 18,
        color: '#111827',
        backgroundColor: '#ffffff',
    },
    codeInput: { fontSize: 28, letterSpacing: 6, textAlign: 'center' },
    info: { fontSize: 18, color: '#111827', lineHeight: 26 },
    passwordRow: { flexDirection: 'row', alignItems: 'center' },
    passwordInput: { flex: 1 },
    eyeButton: {
        minWidth: 56,
        minHeight: 56,
        alignItems: 'center',
        justifyContent: 'center',
        marginLeft: 8,
    },

    errorBox: {
        marginTop: 20,
        padding: 14,
        borderRadius: 12,
        borderWidth: 2,
        borderColor: '#b91c1c',
        backgroundColor: '#fef2f2',
    },
    errorText: { fontSize: 18, color: '#7f1d1d', fontWeight: '600' },

    // White on this navy is about 11:1 contrast (WCAG AAA).
    button: {
        minHeight: 60,
        marginTop: 24,
        borderRadius: 14,
        backgroundColor: '#1e3a5f',
        alignItems: 'center',
        justifyContent: 'center',
    },
    buttonDisabled: { backgroundColor: '#6b7280' },
    buttonText: { fontSize: 20, fontWeight: 'bold', color: '#ffffff' },

    secondaryButton: {
        minHeight: 56,
        marginTop: 12,
        paddingHorizontal: 12,
        borderRadius: 14,
        borderWidth: 2,
        borderColor: '#1e3a5f',
        alignItems: 'center',
        justifyContent: 'center',
    },
    secondaryButtonDisabled: { borderColor: '#9ca3af' },
    secondaryButtonText: { fontSize: 18, fontWeight: '600', color: '#1e3a5f', textAlign: 'center' },

    hint: { fontSize: 16, color: '#e2e8f0', textAlign: 'center', marginTop: 24, lineHeight: 23 },
});
