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

const mockDownloadState = {
    status: 'ready',
    progress: 1,
    error: null as string | null,
    uri: 'file:///models/model' as string | null,
};

jest.mock('../../hooks/useModelDownload', () => ({
    useModelDownload: () => ({
        status: mockDownloadState.status,
        progress: mockDownloadState.progress,
        error: mockDownloadState.error,
        uri: mockDownloadState.uri,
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
        mockDownloadState.uri = 'file:///models/model';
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

    it('stops listening when already listening', async () => {
        mockSttState.status = 'listening';
        const { getByText } = await render(<SpikeRepliesScreen />);

        await fireEvent.press(getByText('Stoppen'));

        expect(mockStopListening).toHaveBeenCalled();
    });

    it('generates suggestions from the transcript', async () => {
        mockSttState.transcript = 'Wie geht es dir?';
        const { getByText } = await render(<SpikeRepliesScreen />);

        await fireEvent.press(getByText('Vorschläge erzeugen'));

        await waitFor(() => expect(getByText('Ja.')).toBeTruthy());
        expect(mockSuggest).toHaveBeenCalledWith('Wie geht es dir?');
        expect(getByText('Nein.')).toBeTruthy();
    });

    it('renders no tiles when suggest returns null', async () => {
        mockSttState.transcript = 'Wie geht es dir?';
        mockSuggest.mockResolvedValue(null);
        const { getByText, queryByText } = await render(<SpikeRepliesScreen />);

        await fireEvent.press(getByText('Vorschläge erzeugen'));

        await waitFor(() => expect(mockSuggest).toHaveBeenCalled());
        expect(queryByText('Ja.')).toBeNull();
    });

    it('renders with a null model uri', async () => {
        mockDownloadState.uri = null;
        const { getByText } = await render(<SpikeRepliesScreen />);

        expect(getByText('Spike: Antwort-Vorschläge (STT → Qwen3)')).toBeTruthy();
    });

    it('shows download errors', async () => {
        mockDownloadState.status = 'error';
        mockDownloadState.error = 'boom';
        const { getAllByText } = await render(<SpikeRepliesScreen />);

        expect(getAllByText('boom')).toHaveLength(2);
    });
});
