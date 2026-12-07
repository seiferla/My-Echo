import { describe, expect, it } from '@jest/globals';
import { splitCompletedSentences } from '../split';

describe('splitCompletedSentences', () => {
    it('returns nothing for an empty text', () => {
        expect(splitCompletedSentences('')).toEqual({ completed: [], remainder: '' });
    });

    it('keeps an unfinished text as the remainder', () => {
        expect(splitCompletedSentences('Wie geht es')).toEqual({ completed: [], remainder: 'Wie geht es' });
    });

    it('splits finished sentences from the unfinished rest', () => {
        expect(splitCompletedSentences('Hallo Welt. Wie geht es')).toEqual({
            completed: ['Hallo Welt.'],
            remainder: 'Wie geht es',
        });
    });

    it('handles . ! and ? and an empty remainder at the end', () => {
        expect(splitCompletedSentences('Ja. Nein! Vielleicht?')).toEqual({
            completed: ['Ja.', 'Nein!', 'Vielleicht?'],
            remainder: '',
        });
    });

    it('continues right after a sentence end (several short sentences)', () => {
        expect(splitCompletedSentences('A. B. C')).toEqual({ completed: ['A.', 'B.'], remainder: 'C' });
    });

    it('does not split inside decimals and thousands', () => {
        expect(splitCompletedSentences('Es kostet 3.5 Euro')).toEqual({
            completed: [],
            remainder: 'Es kostet 3.5 Euro',
        });
        expect(splitCompletedSentences('1.200 Euro. Danke')).toEqual({
            completed: ['1.200 Euro.'],
            remainder: 'Danke',
        });
    });

    it('ends the sentence only at the last of several dots', () => {
        expect(splitCompletedSentences('Hm... ok')).toEqual({ completed: ['Hm...'], remainder: 'ok' });
    });

    it('keeps closing quotes with the sentence', () => {
        expect(splitCompletedSentences('Er sagte "Ja." Dann')).toEqual({
            completed: ['Er sagte "Ja."'],
            remainder: 'Dann',
        });
    });

    it('skips several spaces after a sentence end', () => {
        expect(splitCompletedSentences('Ja.   Nein')).toEqual({ completed: ['Ja.'], remainder: 'Nein' });
    });
});
