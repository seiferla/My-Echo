import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import SpikePredictScreen from '../spike-predict';
import SpikeSttScreen from '../spike-stt';

const mockStart = jest.fn();
const mockPredict = jest.fn<(prefix: string) => Promise<string | null>>();
const mockStartListening = jest.fn<() => Promise<void>>();
const mockStopListening = jest.fn();

const mockDownloadState = {
    status: 'ready',
    progress: 1,
    error: null as string | null,
    uri: 'file:///models/model.gguf',
};

jest.mock('../../hooks/useModelDownload', () => ({
    useModelDownload: () => ({
        status: mockDownloadState.status,
        progress: mockDownloadState.progress,
        error: mockDownloadState.error,
        uri: mockDownloadState.uri,
        start: () => mockStart(),
        cancel: jest.fn(),
        retry: () => mockStart(),
    }),
}));

jest.mock('../../hooks/usePrediction', () => ({
    usePrediction: () => ({
        status: 'ready',
        error: null,
        reset: jest.fn(),
        predictWords: jest.fn(),
        predict: (prefix: string) => mockPredict(prefix),
    }),
}));

jest.mock('../../hooks/useSpeechToText', () => ({
    useSpeechToText: () => ({
        status: 'ready',
        partial: '',
        transcript: '',
        error: null,
        startListening: () => mockStartListening(),
        stopListening: () => mockStopListening(),
    }),
}));

describe('spike screens', () => {
    beforeEach(() => {
        mockDownloadState.status = 'ready';
        mockDownloadState.error = null;
        mockPredict.mockResolvedValue('blau.');
        mockStartListening.mockResolvedValue(undefined);
        jest.clearAllMocks();
    });

    it('renders the prediction screen', async () => {
        const { getByText } = await render(<SpikePredictScreen />);
        expect(getByText('Spike: Wortvorhersage (Qwen3)')).toBeTruthy();
        expect(getByText('Vervollständigen')).toBeTruthy();
    });

    it('predicts on button press', async () => {
        const { getByPlaceholderText, getByText } = await render(<SpikePredictScreen />);

        await fireEvent.changeText(getByPlaceholderText('Satzanfang'), 'Der Himmel ist');
        await fireEvent.press(getByText('Vervollständigen'));

        await waitFor(() => expect(mockPredict).toHaveBeenCalledWith('Der Himmel ist'));
    });

    it('renders the STT screen', async () => {
        const { getByText } = await render(<SpikeSttScreen />);
        expect(getByText('Spike: Sprache zu Text (Vosk)')).toBeTruthy();
        expect(getByText('Zuhören')).toBeTruthy();
    });

    it('starts listening on button press', async () => {
        const { getByText } = await render(<SpikeSttScreen />);

        await fireEvent.press(getByText('Zuhören'));

        await waitFor(() => expect(mockStartListening).toHaveBeenCalled());
    });

    it('starts the download only when the user asks for it', async () => {
        mockDownloadState.status = 'idle';

        const { getByText } = await render(<SpikePredictScreen />);
        expect(mockStart).not.toHaveBeenCalled();
        await fireEvent.press(getByText('Modell herunterladen'));

        expect(mockStart).toHaveBeenCalledTimes(1);
    });

    it('shows and triggers retry on download error', async () => {
        mockDownloadState.status = 'error';
        mockDownloadState.error = 'boom';

        const predictScreen = await render(<SpikePredictScreen />);
        expect(predictScreen.getByText('Erneut versuchen')).toBeTruthy();
        await fireEvent.press(predictScreen.getByText('Erneut versuchen'));
        expect(mockStart).toHaveBeenCalled();

        const sttScreen = await render(<SpikeSttScreen />);
        await fireEvent.press(sttScreen.getByText('Erneut versuchen'));
        expect(mockStart).toHaveBeenCalledTimes(2);
    });
});
