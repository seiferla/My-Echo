import { useState } from 'react';
import { Button, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useModelDownload } from '../hooks/useModelDownload';
import { usePrediction } from '../hooks/usePrediction';
import { useReportModelsReady } from '../hooks/useReportModelsReady';
import { useSpeechToText } from '../hooks/useSpeechToText';
import { MODEL_SPECS } from '../utils/modelConfig';

export default function SpikeRepliesScreen() {
    const vosk = useModelDownload(MODEL_SPECS.voskDe);
    const qwen = useModelDownload(MODEL_SPECS.qwen3);

    const stt = useSpeechToText(vosk.uri ?? '');
    const llm = usePrediction(qwen.uri ?? '');

    const [replies, setReplies] = useState<string[]>([]);
    const [busy, setBusy] = useState(false);

    useReportModelsReady(vosk.status, qwen.status);

    const listening = stt.status === 'listening';
    const ready = vosk.status === 'ready' && qwen.status === 'ready';

    const generate = async () => {
        setBusy(true);
        setReplies((await llm.suggest(stt.transcript)) ?? []);
        setBusy(false);
    };

    return (
        <ScrollView style={styles.container} contentContainerStyle={styles.content}>
            <Text style={styles.title}>Spike: Antwort-Vorschläge (STT → Qwen3)</Text>

            <Text>Vosk: {vosk.status} {Math.round(vosk.progress * 100)}%</Text>
            <Text>Qwen3: {qwen.status} {Math.round(qwen.progress * 100)}%</Text>
            {vosk.error ? <Text style={styles.error}>{vosk.error}</Text> : null}
            {qwen.error ? <Text style={styles.error}>{qwen.error}</Text> : null}

            <Button
                title={listening ? 'Stoppen' : 'Zuhören'}
                onPress={() => {
                    if (listening) stt.stopListening();
                    else void stt.startListening();
                }}
                disabled={vosk.status !== 'ready' && !listening}
            />

            <Text style={styles.label}>Transkript (30s):</Text>
            <Text style={styles.transcript}>{stt.transcript || '—'}</Text>

            <Button
                title={busy ? 'Erzeuge…' : 'Vorschläge erzeugen'}
                onPress={() => void generate()}
                disabled={!ready || busy || !stt.transcript.trim()}
            />

            {replies.map((reply) => (
                <View key={reply} style={styles.tile}>
                    <Text style={styles.tileText}>{reply}</Text>
                </View>
            ))}
        </ScrollView>
    );
}

const styles = StyleSheet.create({
    container: { flex: 1, backgroundColor: '#fff' },
    content: { padding: 16, gap: 12 },
    title: { fontSize: 18, fontWeight: '600' },
    label: { fontWeight: '600', marginTop: 4 },
    transcript: { fontSize: 16, minHeight: 20, color: '#333' },
    error: { color: '#b00' },
    tile: {
        borderWidth: 1,
        borderColor: '#ccc',
        borderRadius: 8,
        padding: 12,
        backgroundColor: '#f7f7f7',
    },
    tileText: { fontSize: 16 },
});
