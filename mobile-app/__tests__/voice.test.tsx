import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import React from 'react';
import { Alert } from 'react-native';
import { fireEvent, render, screen } from '@testing-library/react-native';
import VoiceScreen from '../app/voice';

// Note: this test lives outside app/, because expo-router turns every file in app/ into a route.

jest.mock('lucide-react-native', () => new Proxy({}, { get: () => () => null }));
jest.mock('expo-router', () => {
    const { useEffect } = require('react');
    return {
        useRouter: () => ({ back: jest.fn() }),
        useFocusEffect: (cb: () => void) => useEffect(cb, [cb]),
    };
});

const mockPick = jest.fn<(options: unknown) => Promise<unknown>>();
jest.mock('expo-document-picker', () => ({ getDocumentAsync: (o: unknown) => mockPick(o) }));

const mockUpload = jest.fn<(opts: { files: { name: string }[] }) => Promise<unknown>>();
jest.mock('../utils/voice', () => ({
    fetchVoice: async () => null,
    uploadVoice: (opts: { files: { name: string }[] }) => mockUpload(opts),
    deleteVoice: jest.fn(),
}));

/** Picks files. Like the real picker, every pick gives new cache uris. */
let picks = 0;
async function pick(...names: string[]) {
    picks += 1;
    mockPick.mockResolvedValueOnce({
        canceled: false,
        assets: names.map((name) => ({ uri: `file:///cache/${picks}/${name}`, name, size: 100 })),
    });
    await fireEvent.press(
        screen.getByRole('button', { name: /Audiodateien auswählen|Weitere Datei hinzufügen/ }),
    );
}

const removeButtons = () => screen.queryAllByRole('button', { name: / entfernen$/ });
const consent = () => screen.getByRole('checkbox');
const upload = () => fireEvent.press(screen.getByRole('button', { name: 'Stimme hochladen' }));

beforeEach(async () => {
    jest.clearAllMocks();
    mockUpload.mockResolvedValue({ voiceId: 'v1', name: 'Meine Stimme' });
    await render(<VoiceScreen />);
});

describe('VoiceScreen file selection', () => {
    it('asks the picker for several audio files', async () => {
        await pick('a.m4a');

        expect(mockPick).toHaveBeenCalledWith(expect.objectContaining({ type: 'audio/*', multiple: true }));
    });

    it('adds files when picking again, without duplicates', async () => {
        await pick('a.m4a');
        await pick('a.m4a', 'b.m4a');

        expect(removeButtons()).toHaveLength(2);
    });

    it('numbers the files when there are several', async () => {
        await pick('a.m4a');
        expect(screen.getByText('a.m4a')).toBeTruthy();

        await pick('b.m4a');

        expect(screen.getByText('1. a.m4a')).toBeTruthy();
        expect(screen.getByRole('button', { name: '2. b.m4a entfernen' })).toBeTruthy();
    });

    it('removes a file', async () => {
        await pick('a.m4a', 'b.m4a');

        await fireEvent.press(screen.getByRole('button', { name: '1. a.m4a entfernen' }));

        expect(screen.queryByText(/a\.m4a/)).toBeNull();
        expect(screen.getByText('b.m4a')).toBeTruthy();
    });

    it('keeps at most 5 files and says so', async () => {
        const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});

        await pick('1', '2', '3', '4', '5', '6');

        expect(removeButtons()).toHaveLength(5);
        expect(alert).toHaveBeenCalledTimes(1);
        expect(alert).toHaveBeenCalledWith('Nicht alle Dateien hinzugefügt', expect.any(String));
        alert.mockRestore();
    });

    it('uploads all files after consent and clears the list', async () => {
        await pick('a.m4a', 'b.m4a');
        await fireEvent.press(consent());

        await upload();

        expect(mockUpload.mock.calls[0][0].files.map((f) => f.name)).toEqual(['a.m4a', 'b.m4a']);
        expect(removeButtons()).toHaveLength(0);
    });

    it.each([
        ['adding', () => pick('c.m4a')],
        ['removing', () => fireEvent.press(screen.getByRole('button', { name: '1. a.m4a entfernen' }))],
    ])('resets the consent after %s a file', async (_, change) => {
        await pick('a.m4a', 'b.m4a');
        await fireEvent.press(consent());

        await change();

        expect(consent().props.accessibilityState.checked).toBe(false);
    });

    it('keeps the consent when nothing changes', async () => {
        await pick('a.m4a');
        await fireEvent.press(consent());

        await pick('a.m4a');

        expect(consent().props.accessibilityState.checked).toBe(true);
    });
});
