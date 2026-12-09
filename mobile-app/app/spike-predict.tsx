import { useState } from 'react';
import { Button, StyleSheet, Text, TextInput, View } from 'react-native';
import { usePrediction } from '../hooks/usePrediction';

export default function SpikePredictScreen() {
    const [pathInput, setPathInput] = useState('');
    const [modelPath, setModelPath] = useState('');
    const [prefix, setPrefix] = useState('');
    const [result, setResult] = useState<string | null>(null);
    const { status, error, predict } = usePrediction(modelPath);

    const run = async () => {
        setResult(null);
        setResult(await predict(prefix));
    };

    return (
        <View style={styles.container}>
            <Text style={styles.title}>Spike: Wortvorhersage (Qwen3)</Text>
            <TextInput
                style={styles.input}
                placeholder="Pfad zur GGUF-Datei (file://...)"
                value={pathInput}
                onChangeText={setPathInput}
                autoCapitalize="none"
            />
            <Button title="Modell laden" onPress={() => setModelPath(pathInput.trim())} />
            <TextInput
                style={styles.input}
                placeholder="Satzanfang"
                value={prefix}
                onChangeText={setPrefix}
            />
            <Text>Status: {status}</Text>
            {error ? <Text style={styles.error}>{error}</Text> : null}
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
