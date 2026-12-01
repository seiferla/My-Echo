import { describe, expect, it, jest } from '@jest/globals';
import { createSynthQueue, SynthFn } from '../synthQueue';

type Deferred = {
    promise: Promise<void>;
    resolve: () => void;
    reject: (e: unknown) => void;
};

function deferred(): Deferred {
    let resolve!: () => void;
    let reject!: (e: unknown) => void;
    const promise = new Promise<void>((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
}

const flush = () => new Promise<void>((resolve) => setImmediate(resolve));

const VOICE = 'voice-a';
const MODEL = 'model-1';

// Every call to synth gets its own deferred, so a test decides when a job ends.
function setup(onError?: (e: unknown) => void) {
    const holds: Deferred[] = [];
    const synth = jest.fn<SynthFn>(() => {
        const hold = deferred();
        holds.push(hold);
        return hold.promise;
    });
    const queue = createSynthQueue(synth, onError);
    return { synth, holds, queue };
}

const startedTexts = (synth: jest.Mock<SynthFn>) => synth.mock.calls.map(([text]) => text);

describe('createSynthQueue: serial order', () => {
    it('runs only the first job while it is still open', async () => {
        const { synth, queue } = setup();

        queue.enqueue('one', VOICE, MODEL);
        queue.enqueue('two', VOICE, MODEL);
        await flush();

        expect(startedTexts(synth)).toEqual(['one']);
    });

    it('starts the next job after the previous one finished', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('one', VOICE, MODEL);
        queue.enqueue('two', VOICE, MODEL);
        await flush();

        holds[0].resolve();
        await flush();

        expect(startedTexts(synth)).toEqual(['one', 'two']);
    });

    it('starts jobs in the order of enqueueing', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('one', VOICE, MODEL);
        queue.enqueue('two', VOICE, MODEL);
        queue.enqueue('three', VOICE, MODEL);

        for (let i = 0; i < 3; i++) {
            await flush();
            holds[i].resolve();
        }
        await flush();

        expect(startedTexts(synth)).toEqual(['one', 'two', 'three']);
    });

    it('passes text, voice and model to synth', async () => {
        const { synth, queue } = setup();

        queue.enqueue('hello', 'voice-x', 'model-y');
        await flush();

        expect(synth).toHaveBeenCalledWith('hello', 'voice-x', 'model-y');
    });
});

describe('createSynthQueue: same sentence is one job', () => {
    it('returns the same promise for the same text, voice and model', () => {
        const { queue } = setup();

        const first = queue.enqueue('hello', VOICE, MODEL);
        const second = queue.enqueue('hello', VOICE, MODEL);

        expect(second).toBe(first);
    });

    it('calls synth only once for the same text, voice and model', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('hello', VOICE, MODEL);
        queue.enqueue('hello', VOICE, MODEL);

        await flush();
        holds[0].resolve();
        await flush();

        expect(synth).toHaveBeenCalledTimes(1);
    });

    it('treats another voice as a separate job', async () => {
        const { synth, holds, queue } = setup();
        const first = queue.enqueue('hello', 'voice-a', MODEL);
        const second = queue.enqueue('hello', 'voice-b', MODEL);

        await flush();
        holds[0].resolve();
        await flush();

        expect(second).not.toBe(first);
        expect(synth).toHaveBeenCalledTimes(2);
    });

    it('treats another model as a separate job', async () => {
        const { synth, holds, queue } = setup();
        const first = queue.enqueue('hello', VOICE, 'model-1');
        const second = queue.enqueue('hello', VOICE, 'model-2');

        await flush();
        holds[0].resolve();
        await flush();

        expect(second).not.toBe(first);
        expect(synth).toHaveBeenCalledTimes(2);
    });
});

describe('createSynthQueue: stillWanted', () => {
    it('skips a queued job when stillWanted returns false', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        const typing = queue.enqueue('typing', VOICE, MODEL, () => false);

        await flush();
        holds[0].resolve();
        await typing;

        expect(startedTexts(synth)).toEqual(['blocker']);
    });

    it('runs a queued job when stillWanted returns true', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        queue.enqueue('typing', VOICE, MODEL, () => true);

        await flush();
        holds[0].resolve();
        await flush();

        expect(startedTexts(synth)).toEqual(['blocker', 'typing']);
    });

    it('asks stillWanted when the job starts, not when it is enqueued', async () => {
        const { synth, holds, queue } = setup();
        let wanted = true;
        queue.enqueue('blocker', VOICE, MODEL);
        const typing = queue.enqueue('typing', VOICE, MODEL, () => wanted);

        wanted = false;
        await flush();
        holds[0].resolve();
        await typing;

        expect(startedTexts(synth)).toEqual(['blocker']);
    });

    it('still runs the next job after a skipped one', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        queue.enqueue('skipped', VOICE, MODEL, () => false);
        queue.enqueue('next', VOICE, MODEL);

        await flush();
        holds[0].resolve();
        await flush();

        expect(startedTexts(synth)).toEqual(['blocker', 'next']);
    });

    it('does not force the job when a second enqueue with stillWanted comes', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        const first = queue.enqueue('typing', VOICE, MODEL, () => false);
        const second = queue.enqueue('typing', VOICE, MODEL, () => false);

        await flush();
        holds[0].resolve();
        await first;

        expect(second).toBe(first);
        expect(startedTexts(synth)).toEqual(['blocker']);
    });
});

describe('createSynthQueue: forced jobs', () => {
    it('runs a queued typing job after awaitPending, although stillWanted is false', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        queue.enqueue('typing', VOICE, MODEL, () => false);

        queue.awaitPending('typing', VOICE, MODEL);
        await flush();
        holds[0].resolve();
        await flush();

        expect(startedTexts(synth)).toEqual(['blocker', 'typing']);
    });

    it('runs a queued typing job when the same key is enqueued without stillWanted', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        const typing = queue.enqueue('typing', VOICE, MODEL, () => false);

        const forcedCall = queue.enqueue('typing', VOICE, MODEL);
        await flush();
        holds[0].resolve();
        await flush();

        expect(forcedCall).toBe(typing);
        expect(startedTexts(synth)).toEqual(['blocker', 'typing']);
    });

    it('runs a new job enqueued without stillWanted', async () => {
        const { synth, queue } = setup();

        queue.enqueue('speak', VOICE, MODEL);
        await flush();

        expect(startedTexts(synth)).toEqual(['speak']);
    });

    it('does not keep the forced flag after the job is done', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('typing', VOICE, MODEL);
        await flush();
        holds[0].resolve();
        await flush();
        queue.enqueue('blocker', VOICE, MODEL);

        const typing = queue.enqueue('typing', VOICE, MODEL, () => false);
        await flush();
        holds[1].resolve();
        await typing;

        expect(startedTexts(synth)).toEqual(['typing', 'blocker']);
    });
});

describe('createSynthQueue: awaitPending', () => {
    it('returns null for an unknown sentence', () => {
        const { queue } = setup();

        expect(queue.awaitPending('unknown', VOICE, MODEL)).toBeNull();
    });

    it('returns null when only the voice differs', () => {
        const { queue } = setup();
        queue.enqueue('hello', 'voice-a', MODEL);

        expect(queue.awaitPending('hello', 'voice-b', MODEL)).toBeNull();
    });

    it('returns the job promise for a queued sentence', () => {
        const { queue } = setup();
        queue.enqueue('blocker', VOICE, MODEL);
        const queued = queue.enqueue('queued', VOICE, MODEL, () => true);

        expect(queue.awaitPending('queued', VOICE, MODEL)).toBe(queued);
    });

    it('returns the job promise for a running sentence', async () => {
        const { queue } = setup();
        const running = queue.enqueue('running', VOICE, MODEL);
        await flush();

        expect(queue.awaitPending('running', VOICE, MODEL)).toBe(running);
    });

    it('returns a promise that resolves when the job is done', async () => {
        const { holds, queue } = setup();
        queue.enqueue('hello', VOICE, MODEL);
        await flush();

        const pending = queue.awaitPending('hello', VOICE, MODEL);
        holds[0].resolve();

        await expect(pending).resolves.toBeUndefined();
    });
});

describe('createSynthQueue: errors', () => {
    it('calls onError with the error from synth', async () => {
        const onError = jest.fn();
        const { holds, queue } = setup(onError);
        const error = new Error('boom');

        const job = queue.enqueue('hello', VOICE, MODEL);
        await flush();
        holds[0].reject(error);
        await job;

        expect(onError).toHaveBeenCalledTimes(1);
        expect(onError).toHaveBeenCalledWith(error);
    });

    it('runs the next job after a failed one', async () => {
        const { synth, holds, queue } = setup(jest.fn());
        queue.enqueue('failing', VOICE, MODEL);
        queue.enqueue('next', VOICE, MODEL);
        await flush();

        holds[0].reject(new Error('boom'));
        await flush();

        expect(startedTexts(synth)).toEqual(['failing', 'next']);
    });

    it('resolves the job promise after a failure', async () => {
        const { holds, queue } = setup(jest.fn());

        const job = queue.enqueue('failing', VOICE, MODEL);
        await flush();
        holds[0].reject(new Error('boom'));

        await expect(job).resolves.toBeUndefined();
    });

    it('does not throw with the default onError', async () => {
        const { holds, queue } = setup();

        const job = queue.enqueue('failing', VOICE, MODEL);
        await flush();
        holds[0].reject(new Error('boom'));

        await expect(job).resolves.toBeUndefined();
    });
});

describe('createSynthQueue: key is free after the job', () => {
    it('runs the same sentence again after it is done', async () => {
        const { synth, holds, queue } = setup();
        queue.enqueue('hello', VOICE, MODEL);
        await flush();
        holds[0].resolve();
        await flush();

        queue.enqueue('hello', VOICE, MODEL);
        await flush();

        expect(startedTexts(synth)).toEqual(['hello', 'hello']);
    });

    it('returns a new promise for the same sentence after it is done', async () => {
        const { holds, queue } = setup();
        const first = queue.enqueue('hello', VOICE, MODEL);
        await flush();
        holds[0].resolve();
        await first;

        const second = queue.enqueue('hello', VOICE, MODEL);

        expect(second).not.toBe(first);
    });

    it('runs the same sentence again after a failure', async () => {
        const { synth, holds, queue } = setup(jest.fn());
        const first = queue.enqueue('hello', VOICE, MODEL);
        await flush();
        holds[0].reject(new Error('boom'));
        await first;

        queue.enqueue('hello', VOICE, MODEL);
        await flush();

        expect(startedTexts(synth)).toEqual(['hello', 'hello']);
    });

    it('returns null from awaitPending after the job is done', async () => {
        const { holds, queue } = setup();
        const job = queue.enqueue('hello', VOICE, MODEL);
        await flush();
        holds[0].resolve();
        await job;

        expect(queue.awaitPending('hello', VOICE, MODEL)).toBeNull();
    });
});
