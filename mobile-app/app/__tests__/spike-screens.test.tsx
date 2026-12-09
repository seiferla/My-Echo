import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, waitFor } from '@testing-library/react-native';
import SpikePredictScreen from '../spike-predict';
import SpikeSttScreen from '../spike-stt';

const mockPredict = jest.fn<(prefix: string) => Promise<string | null>>();
const mockStartListening = jest.fn<() => Promise<void>>();
const mockStopListening = jest.fn();

jest.mock('../../hooks/usePrediction', () => ({
    usePrediction: () => ({
        status: 'ready',
        error: null,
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
});
