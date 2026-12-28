import React, { useCallback, useEffect, useState } from 'react';
import {
    View,
    Text,
    StyleSheet,
    TouchableOpacity,
    ScrollView,
    ActivityIndicator,
    Alert,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ChevronLeft, Mic, Upload, Trash2, Check, FileAudio, X } from 'lucide-react-native';
import { useRouter, useFocusEffect } from 'expo-router';
import * as DocumentPicker from 'expo-document-picker';
import { fetchVoice, uploadVoice, deleteVoice, Voice } from '../utils/voice';
import { addFiles, PickedFile } from '../utils/voiceFiles';

export default function VoiceScreen() {
    const router = useRouter();
    const [voice, setVoice] = useState<Voice | null>(null);
    const [loading, setLoading] = useState(true);
    const [files, setFiles] = useState<PickedFile[]>([]);
    const [consent, setConsent] = useState(false);
    const [uploading, setUploading] = useState(false);

    const load = useCallback(async () => {
        try {
            setVoice(await fetchVoice());
        } catch {
            // Keep the previous value; the cloud status indicator already shows reachability.
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        void load();
    }, [load]);

    useFocusEffect(
        useCallback(() => {
            void load();
        }, [load])
    );

    // The consent is for exactly these recordings: every change asks for it again.
    const changeFiles = (next: PickedFile[]) => {
        setFiles(next);
        setConsent(false);
    };

    const pickFiles = async () => {
        const result = await DocumentPicker.getDocumentAsync({
            type: 'audio/*',
            copyToCacheDirectory: true,
            multiple: true,
        });
        if (result.canceled) return;
        const picked = result.assets.map(({ uri, name, mimeType, size }) => (
            { uri, name, mimeType: mimeType ?? 'audio/mpeg', size }
        ));
        const next = addFiles(files, picked);
        if (next.hint) Alert.alert('Nicht alle Dateien hinzugefügt', next.hint);
        if (next.files.length > files.length) changeFiles(next.files);
    };

    const handleUpload = async () => {
        if (!files.length) return;
        setUploading(true);
        try {
            setVoice(await uploadVoice({
                files,
                name: voice?.name || 'Meine Stimme',
                consent,
            }));
            changeFiles([]);
        } catch (e) {
            const reason = e instanceof Error ? e.message : String(e);
            console.warn('Voice upload failed:', reason);
            Alert.alert('Hochladen fehlgeschlagen', `Die Stimme konnte nicht erstellt werden.\n\n${reason}`);
        } finally {
            setUploading(false);
        }
    };

    const handleDelete = () => {
        Alert.alert(
            'Stimme löschen',
            'Deine geklonte Stimme wird entfernt. Danach wird wieder die Standardstimme verwendet.',
            [
                { text: 'Abbrechen', style: 'cancel' },
                {
                    text: 'Löschen',
                    style: 'destructive',
                    onPress: async () => {
                        try {
                            await deleteVoice();
                            setVoice(null);
                        } catch {
                            Alert.alert('Löschen fehlgeschlagen', 'Die Stimme konnte nicht gelöscht werden.');
                        }
                    },
                },
            ]
        );
    };

    const pickLabel = files.length ? 'Weitere Datei hinzufügen' : 'Audiodateien auswählen';

    return (
        <SafeAreaView style={styles.container}>
            <View style={styles.header}>
                <TouchableOpacity onPress={() => router.back()} style={styles.headerIcon}>
                    <ChevronLeft size={26} color="#374151" />
                </TouchableOpacity>
                <View style={styles.headerTitleContainer}>
                    <Text style={styles.headerTitle}>Meine Stimme</Text>
                </View>
                <View style={styles.headerIcon} />
            </View>

            <ScrollView contentContainerStyle={styles.scroll}>
                {loading ? (
                    <ActivityIndicator size="large" color="#0ea5e9" style={styles.spinner} />
                ) : (
                    <>
                        {voice ? (
                            <View style={styles.card}>
                                <View style={styles.cardHeader}>
                                    <Mic size={24} color="#0ea5e9" />
                                    <View style={styles.cardHeaderText}>
                                        <Text style={styles.cardTitle}>{voice.name}</Text>
                                        <Text style={styles.cardSubtitle}>Aktive Stimme</Text>
                                    </View>
                                </View>
                            </View>
                        ) : (
                            <View style={styles.card}>
                                <Text style={styles.cardTitle}>Noch keine eigene Stimme</Text>
                                <Text style={styles.cardSubtitle}>
                                    Lade Audiodateien mit deiner Stimme hoch, um sie für die
                                    Sprachausgabe zu verwenden. Andernfalls wird die Standardstimme genutzt.
                                    Ideal sind 10 bis 25 Sekunden Sprache. Du kannst auch mehrere Dateien hochladen.
                                </Text>
                            </View>
                        )}

                        <Text style={styles.hint}>
                            Mehrere kurze Aufnahmen sind okay. Zusammen verwenden wir höchstens 25 Sekunden.
                        </Text>

                        {files.map((file, index) => {
                            // Numbered like in the server's error message ("Datei 2 ...").
                            const label = files.length > 1 ? `${index + 1}. ${file.name}` : file.name;
                            return (
                                <View key={file.uri} style={styles.fileRow}>
                                    <Text style={styles.fileName} numberOfLines={2}>{label}</Text>
                                    <TouchableOpacity
                                        style={styles.removeButton}
                                        onPress={() => changeFiles(files.filter((other) => other !== file))}
                                        disabled={uploading}
                                        accessibilityRole="button"
                                        accessibilityLabel={`${label} entfernen`}
                                    >
                                        <X size={22} color="#64748b" />
                                    </TouchableOpacity>
                                </View>
                            );
                        })}

                        <TouchableOpacity
                            style={styles.pickButton}
                            onPress={pickFiles}
                            disabled={uploading}
                            accessibilityRole="button"
                            accessibilityLabel={pickLabel}
                        >
                            <FileAudio size={22} color="#0ea5e9" />
                            <Text style={styles.pickButtonText}>{pickLabel}</Text>
                        </TouchableOpacity>

                        {files.length > 0 && (
                            <>
                                <TouchableOpacity
                                    style={styles.consentRow}
                                    onPress={() => setConsent((c) => !c)}
                                    accessibilityRole="checkbox"
                                    accessibilityState={{ checked: consent }}
                                    accessibilityLabel="Einwilligung zur Stimmklonierung"
                                >
                                    <View style={[styles.checkbox, consent && styles.checkboxChecked]}>
                                        {consent && <Check size={16} color="#ffffff" />}
                                    </View>
                                    <Text style={styles.consentText}>
                                        Ich willige ein, dass{' '}
                                        {files.length === 1 ? 'diese Aufnahme' : 'diese Aufnahmen'} zur
                                        Erstellung einer geklonten Stimme an Mistral übertragen{' '}
                                        {files.length === 1 ? 'wird' : 'werden'}.
                                    </Text>
                                </TouchableOpacity>

                                <TouchableOpacity
                                    style={[styles.uploadButton, (!consent || uploading) && styles.disabled]}
                                    onPress={handleUpload}
                                    disabled={!consent || uploading}
                                    accessibilityRole="button"
                                    accessibilityLabel="Stimme hochladen"
                                >
                                    {uploading ? (
                                        <ActivityIndicator color="#ffffff" />
                                    ) : (
                                        <>
                                            <Upload size={20} color="#ffffff" />
                                            <Text style={styles.uploadButtonText}>Stimme hochladen</Text>
                                        </>
                                    )}
                                </TouchableOpacity>
                            </>
                        )}

                        {voice && (
                            <TouchableOpacity
                                style={styles.deleteButton}
                                onPress={handleDelete}
                                accessibilityRole="button"
                                accessibilityLabel="Stimme löschen"
                            >
                                <Trash2 size={20} color="#e11d48" />
                                <Text style={styles.deleteButtonText}>Stimme löschen</Text>
                            </TouchableOpacity>
                        )}
                    </>
                )}
            </ScrollView>
        </SafeAreaView>
    );
}

const styles = StyleSheet.create({
    container: { flex: 1, backgroundColor: '#f8fafc' },
    header: {
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 8,
        paddingVertical: 12,
        borderBottomWidth: 1,
        borderBottomColor: '#e5e7eb',
        backgroundColor: '#ffffff',
    },
    headerIcon: { padding: 8, width: 42 },
    headerTitleContainer: { flex: 1, alignItems: 'center' },
    headerTitle: { fontSize: 18, fontWeight: 'bold', color: '#111827' },

    scroll: { padding: 16 },
    spinner: { marginTop: 60 },

    card: {
        backgroundColor: '#ffffff',
        borderRadius: 14,
        padding: 16,
        borderWidth: 1,
        borderColor: '#eef2f7',
        marginBottom: 16,
        gap: 6,
    },
    cardHeader: { flexDirection: 'row', alignItems: 'center', gap: 12 },
    cardHeaderText: { flex: 1 },
    cardTitle: { fontSize: 16, fontWeight: '600', color: '#1e293b' },
    cardSubtitle: { fontSize: 14, color: '#64748b', lineHeight: 20 },

    hint: { fontSize: 14, color: '#64748b', lineHeight: 20, marginBottom: 12 },
    fileRow: {
        flexDirection: 'row',
        alignItems: 'center',
        gap: 8,
        paddingLeft: 16,
        paddingVertical: 4,
        paddingRight: 4,
        borderRadius: 14,
        borderWidth: 1,
        borderColor: '#eef2f7',
        backgroundColor: '#ffffff',
        marginBottom: 8,
    },
    fileName: { flex: 1, fontSize: 15, color: '#1e293b' },
    removeButton: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center' },

    pickButton: {
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 10,
        paddingVertical: 16,
        borderRadius: 14,
        borderWidth: 1,
        borderColor: '#bae6fd',
        backgroundColor: '#f0f9ff',
        marginBottom: 16,
    },
    pickButtonText: { fontSize: 16, fontWeight: '600', color: '#0284c7', flexShrink: 1 },

    consentRow: {
        flexDirection: 'row',
        alignItems: 'flex-start',
        gap: 12,
        marginBottom: 16,
    },
    checkbox: {
        width: 24,
        height: 24,
        borderRadius: 6,
        borderWidth: 2,
        borderColor: '#94a3b8',
        alignItems: 'center',
        justifyContent: 'center',
        marginTop: 2,
    },
    checkboxChecked: { backgroundColor: '#0ea5e9', borderColor: '#0ea5e9' },
    consentText: { flex: 1, fontSize: 14, color: '#475569', lineHeight: 20 },

    uploadButton: {
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 10,
        paddingVertical: 16,
        borderRadius: 14,
        backgroundColor: '#0ea5e9',
        marginBottom: 16,
    },
    uploadButtonText: { fontSize: 16, fontWeight: '700', color: '#ffffff' },
    disabled: { opacity: 0.5 },

    deleteButton: {
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 10,
        paddingVertical: 16,
        borderRadius: 14,
        borderWidth: 1,
        borderColor: '#fecdd3',
        backgroundColor: '#fff1f2',
    },
    deleteButtonText: { fontSize: 15, fontWeight: '600', color: '#e11d48' },
});
