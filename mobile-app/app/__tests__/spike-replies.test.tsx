import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import SpikeRepliesScreen from '../spike-replies';

const mockStartListening = jest.fn<() => Promise<void>>();
const mockStopListening = jest.fn();
const mockSuggest = jest.fn<(context: string) => Promise<string[] | null>>();

const mockSttState = {
    status: 'ready',
    transcript: '',
};

jest.mock('../../hooks/useModelDownload', () => ({
    useModelDownload: () => ({
        status: 'ready',
        progress: 1,
        error: null,
        uri: 'file:///models/model',
        retry: jest.fn(),
    }),
}));

jest.mock('../../hooks/usePrediction', () => ({
    usePrediction: () => ({
        status: 'ready',
        error: null,
        predict: jest.fn(),
        suggest: (context: string) => mockSuggest(context),
    }),
}));

jest.mock('../../hooks/useSpeechToText', () => ({
    useSpeechToText: () => ({
        status: mockSttState.status,
        partial: '',
        transcript: mockSttState.transcript,
        error: null,
        startListening: () => mockStartListening(),
        stopListening: () => mockStopListening(),
    }),
}));

jest.mock('../../hooks/useReportModelsReady', () => ({
    useReportModelsReady: jest.fn(),
}));

describe('spike replies', () => {
    beforeEach(() => {
        mockSttState.status = 'ready';
        mockSttState.transcript = '';
        mockStartListening.mockResolvedValue(undefined);
        mockSuggest.mockResolvedValue(['Ja.', 'Nein.']);
        jest.clearAllMocks();
    });

    it('renders the replies screen', async () => {
        const { getByText } = await render(<SpikeRepliesScreen />);
        expect(getByText('Spike: Antwort-Vorschläge (STT → Qwen3)')).toBeTruthy();
        expect(getByText('Vorschläge erzeugen')).toBeTruthy();
    });

    it('starts listening on button press', async () => {
        const { getByText } = await render(<SpikeRepliesScreen />);

        await fireEvent.press(getByText('Zuhören'));

        await waitFor(() => expect(mockStartListening).toHaveBeenCalled());
    });

    it('generates suggestions from the transcript', async () => {
        mockSttState.transcript = 'Wie geht es dir?';
        const { getByText } = await render(<SpikeRepliesScreen />);

        await fireEvent.press(getByText('Vorschläge erzeugen'));

        await waitFor(() => expect(getByText('Ja.')).toBeTruthy());
        expect(mockSuggest).toHaveBeenCalledWith('Wie geht es dir?');
        expect(getByText('Nein.')).toBeTruthy();
    });
});
