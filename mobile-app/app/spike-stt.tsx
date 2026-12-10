import { Button, StyleSheet, Text, View } from 'react-native';
import { useModelDownload } from '../hooks/useModelDownload';
import { useSpeechToText } from '../hooks/useSpeechToText';
import { MODEL_SPECS } from '../utils/modelConfig';

export default function SpikeSttScreen() {
    const download = useModelDownload(MODEL_SPECS.voskDe);
    const { status, partial, transcript, error, startListening, stopListening } = useSpeechToText(download.uri ?? '');

    const listening = status === 'listening';

    return (
        <View style={styles.container}>
            <Text style={styles.title}>Spike: Sprache zu Text (Vosk)</Text>
            <Text>Modell: {download.status} {Math.round(download.progress * 100)}%</Text>
            {download.error ? <Text style={styles.error}>{download.error}</Text> : null}
            {download.status === 'idle' ? (
                <Button title="Modell herunterladen" onPress={() => void download.start()} />
            ) : null}
            {download.status === 'downloading' ? (
                <Button title="Abbrechen" onPress={() => download.cancel()} />
            ) : null}
            {download.status === 'error' ? (
                <Button title="Erneut versuchen" onPress={() => void download.start()} />
            ) : null}
            <Text>Status: {status}</Text>
            {error ? <Text style={styles.error}>{error}</Text> : null}
            <Button
                title={listening ? 'Stoppen' : 'Zuhören'}
                onPress={() => {
                    if (listening) stopListening();
                    else void startListening();
                }}
                disabled={status !== 'ready' && !listening}
            />
            {partial ? <Text style={styles.partial}>{partial}</Text> : null}
            <Text style={styles.transcript}>{transcript}</Text>
        </View>
    );
}

const styles = StyleSheet.create({
    container: { flex: 1, padding: 16, gap: 12 },
    title: { fontSize: 18, fontWeight: '600' },
    error: { color: '#b00' },
    partial: { color: '#888', fontStyle: 'italic' },
    transcript: { fontSize: 16 },
});
