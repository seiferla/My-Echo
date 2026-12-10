import { useState } from 'react';
import { Button, StyleSheet, Text, TextInput, View } from 'react-native';
import { useModelDownload } from '../hooks/useModelDownload';
import { usePrediction } from '../hooks/usePrediction';
import { MODEL_SPECS } from '../utils/modelConfig';

export default function SpikePredictScreen() {
    const [prefix, setPrefix] = useState('');
    const [result, setResult] = useState<string | null>(null);
    const download = useModelDownload(MODEL_SPECS.qwen3);
    const { status, error: predictionError, predict } = usePrediction(download.uri ?? '');

    const run = async () => {
        setResult(null);
        setResult(await predict(prefix));
    };

    return (
        <View style={styles.container}>
            <Text style={styles.title}>Spike: Wortvorhersage (Qwen3)</Text>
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
            <TextInput
                style={styles.input}
                placeholder="Satzanfang"
                value={prefix}
                onChangeText={setPrefix}
            />
            <Text>Status: {status}</Text>
            {predictionError ? <Text style={styles.error}>{predictionError}</Text> : null}
            <Button
                title="Vervollständigen"
                onPress={() => void run()}
                disabled={status !== 'ready' || !prefix.trim()}
            />
            {result !== null ? <Text style={styles.result}>{prefix} {result}</Text> : null}
        </View>
    );
}

const styles = StyleSheet.create({
    container: { flex: 1, padding: 16, gap: 12 },
    title: { fontSize: 18, fontWeight: '600' },
    input: { borderWidth: 1, borderColor: '#ccc', borderRadius: 6, padding: 10 },
    error: { color: '#b00' },
    result: { fontSize: 16, marginTop: 8 },
});
