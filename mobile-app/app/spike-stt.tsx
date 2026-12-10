import { useState } from 'react';
import { Button, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSpeechToText } from '../hooks/useSpeechToText';

export default function SpikeSttScreen() {
    const [pathInput, setPathInput] = useState('');
    const [modelPath, setModelPath] = useState('');
    const { status, partial, transcript, error, startListening, stopListening } = useSpeechToText(modelPath);

    const listening = status === 'listening';

    return (
        <View style={styles.container}>
            <Text style={styles.title}>Spike: Sprache zu Text (Vosk)</Text>
            <TextInput
                style={styles.input}
                placeholder="Pfad zum Modell-Ordner"
                value={pathInput}
                onChangeText={setPathInput}
                autoCapitalize="none"
            />
            <Button title="Modell laden" onPress={() => setModelPath(pathInput.trim())} />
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
    input: { borderWidth: 1, borderColor: '#ccc', borderRadius: 6, padding: 10 },
    error: { color: '#b00' },
    partial: { color: '#888', fontStyle: 'italic' },
    transcript: { fontSize: 16 },
});
