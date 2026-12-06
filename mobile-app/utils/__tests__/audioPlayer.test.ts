import { Platform } from 'react-native';
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';

type Module = typeof import('../audioPlayer');

// ---- Fakes ------------------------------------------------------------------------

/** Status fields that audioPlayer.ts reads. */
type Status = { isLoaded?: boolean; playing?: boolean; didJustFinish?: boolean; error?: string };

/** A player that does nothing on its own: the test sends the status updates. */
class MockPlayer {
    listener: ((status: Status) => void) | null = null;
    play = jest.fn();
    pause = jest.fn();
    remove = jest.fn();
    setActiveForLockScreen = jest.fn();
    constructor(public source: unknown) {}
    addListener(_event: string, listener: (status: Status) => void) {
        this.listener = listener;
    }
    emit(status: Status) {
        this.listener?.(status);
    }
}

const mockPlayers: MockPlayer[] = [];
const mockSetAudioMode = jest.fn<(mode: unknown) => Promise<void>>();

jest.mock('expo-audio', () => ({
    createAudioPlayer: (source: unknown) => {
        const player = new MockPlayer(source);
        mockPlayers.push(player);
        return player;
    },
    setAudioModeAsync: (mode: unknown) => mockSetAudioMode(mode),
}));
jest.mock('../supabase', () => ({
    authHeaders: async () => ({ Authorization: 'Bearer test' }),
}));

// ---- Helpers ----------------------------------------------------------------------

/** Fresh module state for every test (session counter, current player). */
function load(): Module {
    jest.resetModules();
    return require('../audioPlayer') as Module;
}

const lastPlayer = () => mockPlayers[mockPlayers.length - 1];

/** Lets playAudio() get past its `await authHeaders()` and create the player. */
const flush = () => jest.advanceTimersByTimeAsync(0);

/** Plays a clip from start to end: loaded → playing → finished. */
function playThrough(player: MockPlayer) {
    player.emit({ isLoaded: true });
    player.emit({ playing: true });
    player.emit({ didJustFinish: true });
}

let audio: Module;

beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(10_000);
    jest.spyOn(console, 'log').mockImplementation(() => {});
    jest.spyOn(console, 'warn').mockImplementation(() => {});
    mockPlayers.length = 0;
    mockSetAudioMode.mockReset().mockResolvedValue(undefined);
    audio = load();
});

afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
});

// ---- Tests ------------------------------------------------------------------------

describe('configureAudioSession', () => {
    it('enables background and silent-mode playback once', async () => {
        await audio.configureAudioSession();
        await audio.configureAudioSession();

        expect(mockSetAudioMode).toHaveBeenCalledTimes(1);
        expect(mockSetAudioMode).toHaveBeenCalledWith({
            playsInSilentMode: true,
            shouldPlayInBackground: true,
            interruptionMode: 'doNotMix',
        });
    });

    it('tries again on the next call when it failed', async () => {
        mockSetAudioMode.mockRejectedValueOnce(new Error('denied'));

        await audio.configureAudioSession();
        await audio.configureAudioSession();

        expect(mockSetAudioMode).toHaveBeenCalledTimes(2);
    });
});

describe('sessions', () => {
    it('accepts the current session', () => {
        expect(() => audio.ensureSession(audio.currentSession())).not.toThrow();
    });

    it('rejects a session after stopPlayback()', () => {
        const session = audio.currentSession();

        audio.stopPlayback();

        expect(audio.currentSession()).toBe(session + 1);
        expect(() => audio.ensureSession(session)).toThrow(audio.AbortedError);
    });
});

describe('playAudio', () => {
    describe('source', () => {
        it('plays a local file without auth headers', async () => {
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now());
            await flush();

            expect(lastPlayer().source).toEqual({ uri: 'file:///a.mp3' });
            expect(lastPlayer().play).toHaveBeenCalled();
            playThrough(lastPlayer());
            await done;
        });

        it('adds the auth headers to a backend stream', async () => {
            const done = audio.playAudio('https://backend/stream?text=x', audio.currentSession(), Date.now());
            await flush();

            expect(lastPlayer().source).toEqual({
                uri: 'https://backend/stream?text=x',
                headers: { Authorization: 'Bearer test' },
            });
            playThrough(lastPlayer());
            await done;
        });
    });

    describe('normal playback', () => {
        it('resolves with the time to first audio, measured from startMs', async () => {
            const startMs = Date.now() - 100; // e.g. the cache lookup took 100 ms
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), startMs);
            await flush();
            const player = lastPlayer();

            player.emit({ isLoaded: true });
            jest.advanceTimersByTime(50);
            player.emit({ playing: true });
            jest.advanceTimersByTime(2_000);
            player.emit({ didJustFinish: true });

            await expect(done).resolves.toBe(150);
            // The finished player stays a short time (lock screen hand-over), then it is released.
            jest.advanceTimersByTime(3_000);
            expect(player.remove).toHaveBeenCalled();
        });

        it('calls onFirstAudio once, when the sound starts', async () => {
            const onFirstAudio = jest.fn();
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now(), onFirstAudio);
            await flush();
            const player = lastPlayer();

            player.emit({ isLoaded: true });
            expect(onFirstAudio).not.toHaveBeenCalled();
            player.emit({ playing: true });
            player.emit({ playing: true });
            player.emit({ didJustFinish: true });
            await done;

            expect(onFirstAudio).toHaveBeenCalledTimes(1);
        });

        it('keeps playing when onFirstAudio throws', async () => {
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now(), () => {
                throw new Error('bug in the caller');
            });
            await flush();

            playThrough(lastPlayer());

            await expect(done).resolves.toEqual(expect.any(Number));
        });
    });

    describe('abort', () => {
        it('creates no player when the session is already outdated', async () => {
            const session = audio.currentSession();
            audio.stopPlayback();

            await expect(audio.playAudio('file:///a.mp3', session, Date.now())).rejects.toBeInstanceOf(
                audio.AbortedError,
            );
            expect(mockPlayers).toHaveLength(0);
        });

        it('stops and releases the player on stopPlayback()', async () => {
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now());
            await flush();
            const player = lastPlayer();
            player.emit({ isLoaded: true });
            player.emit({ playing: true });

            audio.stopPlayback();

            await expect(done).rejects.toBeInstanceOf(audio.AbortedError);
            expect(player.pause).toHaveBeenCalled();
            expect(player.remove).toHaveBeenCalled();
        });
    });

    describe('errors', () => {
        it('rejects on a player error and releases the player', async () => {
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now());
            await flush();
            const player = lastPlayer();

            player.emit({ error: 'decoder failed' });

            await expect(done).rejects.toThrow('expo-audio: decoder failed');
            expect(player.remove).toHaveBeenCalled();
        });

        it('rejects when the clip does not load within 10 s', async () => {
            const done = audio.playAudio('https://backend/stream', audio.currentSession(), Date.now());
            const failed = expect(done).rejects.toThrow('Playback timeout');
            await flush();

            await jest.advanceTimersByTimeAsync(10_000);

            await failed;
            expect(lastPlayer().remove).toHaveBeenCalled();
        });

        it('has no timeout once the clip is loaded', async () => {
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now());
            await flush();
            const player = lastPlayer();
            player.emit({ isLoaded: true });

            await jest.advanceTimersByTimeAsync(30_000); // a long message
            player.emit({ playing: true });
            player.emit({ didJustFinish: true });

            await expect(done).resolves.toEqual(expect.any(Number));
        });

        it('settles only once, even when more events follow', async () => {
            const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now());
            await flush();
            const player = lastPlayer();

            playThrough(player);
            player.emit({ error: 'late error' });

            await expect(done).resolves.toEqual(expect.any(Number));
        });
    });
});

describe('prepared players (sentence streaming)', () => {
    it('plays the prepared player instead of creating a new one', async () => {
        const prepared = audio.createPreparedPlayer('file:///next.mp3');
        expect(mockPlayers).toHaveLength(1);

        const done = audio.playAudio('', audio.currentSession(), Date.now(), undefined, prepared);
        await flush();
        playThrough(mockPlayers[0]);
        await done;

        expect(mockPlayers).toHaveLength(1);
        expect(mockPlayers[0].play).toHaveBeenCalled();
    });

    it('releases prepared players that were never played on stopPlayback()', () => {
        audio.createPreparedPlayer('file:///1.mp3');
        audio.createPreparedPlayer('file:///2.mp3');

        audio.stopPlayback();

        expect(mockPlayers.map((p) => p.remove.mock.calls.length)).toEqual([1, 1]);
        expect(mockPlayers.every((p) => p.play.mock.calls.length === 0)).toBe(true);
    });

    it('does not release a prepared player twice after it was played', async () => {
        const prepared = audio.createPreparedPlayer('file:///next.mp3');
        const done = audio.playAudio('', audio.currentSession(), Date.now(), undefined, prepared);
        await flush();
        playThrough(mockPlayers[0]);
        await done;

        audio.stopPlayback();

        expect(mockPlayers[0].remove).toHaveBeenCalledTimes(1);
    });
});

describe('gap measure', () => {
    const gapLogs = () =>
        (console.log as jest.Mock).mock.calls.filter((c) => String(c[0]).includes('[METRIC] gap='));

    /** Plays one clip to the end. */
    const playClip = async () => {
        const done = audio.playAudio('file:///a.mp3', audio.currentSession(), Date.now());
        await flush();
        playThrough(lastPlayer());
        await done;
    };

    it('logs the gap between two clips', async () => {
        await playClip();
        jest.advanceTimersByTime(500);

        await playClip();

        expect(gapLogs()).toHaveLength(1);
        expect(gapLogs()[0][0]).toContain('gap=500ms');
    });

    it('logs no gap after resetGapMeasure()', async () => {
        await playClip();
        audio.resetGapMeasure();

        await playClip();

        expect(gapLogs()).toHaveLength(0);
    });
});

describe('lock screen controls (Android background playback)', () => {
    const active = (p: MockPlayer) => p.setActiveForLockScreen.mock.calls.filter((c) => c[0] === true);
    const inactive = (p: MockPlayer) => p.setActiveForLockScreen.mock.calls.filter((c) => c[0] === false);
    const start = async (uri = 'file:///a.mp3') => {
        const done = audio.playAudio(uri, audio.currentSession(), Date.now());
        await flush();
        return done;
    };

    it('activates the player before play() with fixed metadata (no message text)', async () => {
        const done = audio.playAudio('https://backend/stream?text=Geheimer%20Satz', audio.currentSession(), Date.now());
        await flush();
        const player = lastPlayer();

        expect(active(player)).toHaveLength(1);
        const [, metadata, options] = active(player)[0] as [boolean, Record<string, string>, Record<string, unknown>];
        expect(metadata).toEqual({ title: 'myEcho spricht…', artist: 'myEcho' });
        expect(JSON.stringify(metadata)).not.toContain('Geheim');
        expect(options).toMatchObject({ showSeekForward: false, showSeekBackward: false });
        const activateOrder = player.setActiveForLockScreen.mock.invocationCallOrder[0];
        expect(activateOrder).toBeLessThan(player.play.mock.invocationCallOrder[0]);

        playThrough(player);
        await done;
    });

    it('deactivates and releases on stopPlayback()', async () => {
        const done = start();
        const failed = expect(done).rejects.toBeInstanceOf(audio.AbortedError);
        await flush();
        const player = lastPlayer();

        audio.stopPlayback();

        await failed;
        expect(inactive(player)).toHaveLength(1);
        expect(player.remove).toHaveBeenCalled();
    });

    it('deactivates after the last clip when no next clip comes', async () => {
        const done = start();
        await flush();
        const player = lastPlayer();
        playThrough(player);
        await done;

        // Not yet: the service must stay alive for a possible next sentence.
        expect(inactive(player)).toHaveLength(0);
        expect(player.remove).not.toHaveBeenCalled();

        jest.advanceTimersByTime(3_000);

        expect(inactive(player)).toHaveLength(1);
        expect(player.remove).toHaveBeenCalledTimes(1);
    });

    it('keeps the service alive between two sentences: next player is active before the old one is released', async () => {
        const first = start('file:///1.mp3');
        await flush();
        const p1 = lastPlayer();
        playThrough(p1);
        await first;
        expect(p1.remove).not.toHaveBeenCalled(); // not released in the gap

        jest.advanceTimersByTime(70); // tts.ts starts the next sentence after ~70 ms
        const second = start('file:///2.mp3');
        await flush();
        const p2 = lastPlayer();
        expect(active(p2)).toHaveLength(1);
        expect(p1.remove).not.toHaveBeenCalled(); // still waiting until p2 really plays

        p2.emit({ isLoaded: true });
        p2.emit({ playing: true });
        expect(p1.remove).toHaveBeenCalledTimes(1);
        // p1 is released after p2 was activated
        expect(p1.remove.mock.invocationCallOrder[0]).toBeGreaterThan(p2.setActiveForLockScreen.mock.invocationCallOrder[0]);
        expect(p2.remove).not.toHaveBeenCalled();

        p2.emit({ didJustFinish: true });
        await second;
        jest.advanceTimersByTime(3_000);
        expect(inactive(p2)).toHaveLength(1);
        expect(p2.remove).toHaveBeenCalledTimes(1);
    });

    it('releases everything at once on a timeout', async () => {
        const done = audio.playAudio('https://backend/stream', audio.currentSession(), Date.now());
        const failed = expect(done).rejects.toThrow('Playback timeout');
        await flush();
        const player = lastPlayer();

        await jest.advanceTimersByTimeAsync(10_000);

        await failed;
        expect(inactive(player)).toHaveLength(1);
        expect(player.remove).toHaveBeenCalled();
    });

    it('releases everything at once on a player error', async () => {
        const done = start();
        const failed = expect(done).rejects.toThrow('expo-audio: boom');
        await flush();
        const player = lastPlayer();

        player.emit({ error: 'boom' });

        await failed;
        expect(inactive(player)).toHaveLength(1);
        expect(player.remove).toHaveBeenCalled();
    });

    it('plays on when setActiveForLockScreen throws', async () => {
        const prepared = mockPlayers[mockPlayers.push(new MockPlayer({ uri: 'file:///next.mp3' })) - 1];
        prepared.setActiveForLockScreen.mockImplementation(() => { throw new Error('native failed'); });
        const done = audio.playAudio('', audio.currentSession(), Date.now(), undefined, prepared as never);
        await flush();

        expect(prepared.play).toHaveBeenCalled();
        playThrough(prepared);
        await expect(done).resolves.toEqual(expect.any(Number));
        jest.advanceTimersByTime(3_000);
        expect(prepared.remove).toHaveBeenCalled();
    });

    it('does not touch the lock screen on web', async () => {
        const original = Platform.OS;
        jest.replaceProperty(Platform, 'OS', 'web');
        try {
            const done = start();
            await flush();
            const player = lastPlayer();
            playThrough(player);
            await expect(done).resolves.toEqual(expect.any(Number));
            jest.advanceTimersByTime(3_000);

            expect(player.play).toHaveBeenCalled();
            expect(player.remove).toHaveBeenCalledTimes(1);
            expect(player.setActiveForLockScreen).not.toHaveBeenCalled();
        } finally {
            jest.replaceProperty(Platform, 'OS', original);
        }
    });
});
