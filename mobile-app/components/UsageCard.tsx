import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { Usage, formatNumber, monthLabel } from '../utils/usage';

interface Props {
    usage: Usage | null;
    loading: boolean;
}

/** Neutral monthly numbers from the server. On purpose no limit, no bar, no warning. */
export function UsageCard({ usage, loading }: Readonly<Props>) {
    if (!usage) {
        return (
            <View style={styles.card} testID="usage-card">
                <Text style={styles.title}>Diesen Monat</Text>
                <Text style={styles.muted}>
                    {loading ? 'Wird geladen…' : 'Gerade nicht verfügbar.'}
                </Text>
            </View>
        );
    }

    return (
        <View style={styles.card} testID="usage-card">
            <Text style={styles.title}>{`Diesen Monat (${monthLabel(usage.month)})`}</Text>
            <View style={styles.row}>
                <View style={styles.cell}>
                    <Text style={styles.value}>{formatNumber(usage.chars)}</Text>
                    <Text style={styles.label}>Zeichen gesprochen</Text>
                </View>
                <View style={styles.cell}>
                    <Text style={styles.value}>{formatNumber(usage.requests)}</Text>
                    <Text style={styles.label}>{usage.requests === 1 ? 'Wiedergabe' : 'Wiedergaben'}</Text>
                </View>
            </View>
        </View>
    );
}

const styles = StyleSheet.create({
    card: {
        width: '100%',
        maxWidth: 560,
        backgroundColor: '#ffffff',
        borderRadius: 14,
        padding: 16,
        borderWidth: 1,
        borderColor: '#eef2f7',
        marginBottom: 12,
    },
    title: { fontSize: 15, fontWeight: '600', color: '#334155', marginBottom: 8 },
    row: { flexDirection: 'row', gap: 12 },
    cell: { flex: 1 },
    value: { fontSize: 26, fontWeight: '800', color: '#0ea5e9' },
    label: { fontSize: 13, color: '#64748b', marginTop: 4 },
    muted: { color: '#94a3b8', fontSize: 15, paddingVertical: 4 },
});
