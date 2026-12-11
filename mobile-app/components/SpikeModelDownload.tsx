import { Button, StyleSheet, Text } from 'react-native';
import type { useModelDownload } from '../hooks/useModelDownload';

type Props = { download: ReturnType<typeof useModelDownload> };

/** Shared download status, error and start/cancel/retry buttons for the spike screens. */
export function SpikeModelDownload({ download }: Readonly<Props>) {
    return (
        <>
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
        </>
    );
}

const styles = StyleSheet.create({
    error: { color: '#b00' },
});
