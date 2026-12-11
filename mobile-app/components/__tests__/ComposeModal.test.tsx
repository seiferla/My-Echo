import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { ComposeModal } from '../ComposeModal';

// ---- Fakes ----

// Icons are only decoration; the ESM build of lucide cannot be loaded by jest.
jest.mock('lucide-react-native', () => new Proxy({}, { get: () => () => null }));
jest.mock('react-native-safe-area-context', () => ({
    SafeAreaView: ({ children }: { children: React.ReactNode }) => children,
}));

const mockContext = { qwen3Path: null as string | null, transcript: '' };
jest.mock('../../context/OnDeviceModelsContext', () => ({
    useOnDeviceModelsContext: () => mockContext,
}));

const mockPredictWords = jest.fn<(prefix: string, n?: number, context?: string) => Promise<string[] | null>>();
let mockStatus = 'idle';
const mockUsePrediction = jest.fn((_path: string) => ({ status: mockStatus, predictWords: mockPredictWords }));
jest.mock('../../hooks/usePrediction', () => ({
    usePrediction: (path: string) => mockUsePrediction(path),
}));

// ---- Helpers ----

async function renderModal(value = 'Ich', onChangeText = jest.fn(), visible = true) {
    await render(
        <ComposeModal
            visible={visible}
            isEditMode={false}
            value={value}
            onChangeText={onChangeText}
            fastMode={false}
            onToggleFastMode={jest.fn()}
            onClose={jest.fn()}
            onSave={jest.fn()}
            onSend={jest.fn()}
            onSaveEdit={jest.fn()}
        />,
    );
    return onChangeText;
}

describe('ComposeModal word chips', () => {
    beforeEach(() => {
        mockContext.qwen3Path = null;
        mockContext.transcript = '';
        mockStatus = 'idle';
        mockPredictWords.mockResolvedValue(['bin', 'habe', 'will']);
    });

    afterEach(() => {
        jest.clearAllMocks();
    });

    it('shows no chips and loads no model when the model is missing', async () => {
        await renderModal();

        expect(mockUsePrediction).toHaveBeenCalledWith('');
        expect(screen.queryByLabelText(/Wort .* einfügen/)).toBeNull();
        expect(mockPredictWords).not.toHaveBeenCalled();
    });

    it('does not load the model while the modal is closed', async () => {
        mockContext.qwen3Path = 'file:///q.gguf';
        await renderModal('Ich', jest.fn(), false);

        expect(mockUsePrediction).toHaveBeenCalledWith('');
    });

    it('shows chips when the model is ready and passes the transcript as context', async () => {
        mockContext.qwen3Path = 'file:///q.gguf';
        mockContext.transcript = 'wie geht es dir';
        mockStatus = 'ready';
        await renderModal('Ich');

        expect(mockUsePrediction).toHaveBeenCalledWith('file:///q.gguf');
        await waitFor(() => expect(screen.getByLabelText('Wort bin einfügen')).toBeTruthy());
        expect(screen.getByLabelText('Wort habe einfügen')).toBeTruthy();
        expect(mockPredictWords).toHaveBeenCalledWith('Ich', 3, 'wie geht es dir');
    });

    it('appends the tapped word to the text', async () => {
        mockContext.qwen3Path = 'file:///q.gguf';
        mockStatus = 'ready';
        const onChangeText = await renderModal('Ich');

        await fireEvent.press(await screen.findByLabelText('Wort habe einfügen'));

        expect(onChangeText).toHaveBeenCalledWith('Ich habe ');
    });

    it('shows no chips while the model is still loading', async () => {
        mockContext.qwen3Path = 'file:///q.gguf';
        mockStatus = 'loading';
        await renderModal('Ich');

        expect(screen.queryByLabelText(/Wort .* einfügen/)).toBeNull();
    });
});
