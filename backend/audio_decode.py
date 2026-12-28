"""Decodes one audio file with PyAV and writes raw float32 mono 24 kHz to stdout.

audio_prep.py runs this as its own process: PyAV parses untrusted files in C code, so a crash
or a hang must not take the backend down.

Usage: python -I audio_decode.py <file>
"""
import sys
from typing import BinaryIO

import av

SAMPLE_RATE = 24_000
MAX_DECODE_SECONDS = 180
EXIT_UNREADABLE = 3

# SECURITY: only these demuxers and only local files. Playlist formats (hls, concat, dash)
# could make FFmpeg read other files on the server.
OPTIONS = {
    "format_whitelist": "wav,mp3,mov,ogg,flac,aac,matroska,amr,aiff,caf,w64",
    "protocol_whitelist": "file",
}


def _build_graph(frame: av.AudioFrame) -> av.filter.Graph:
    """70 Hz high-pass, then mono float at 24 kHz."""
    graph = av.filter.Graph()
    source = graph.add_abuffer(
        sample_rate=frame.sample_rate, format=frame.format.name, layout=frame.layout.name,
        time_base=frame.time_base,
    )
    highpass = graph.add("highpass", "f=70")
    convert = graph.add("aformat", f"sample_fmts=flt:sample_rates={SAMPLE_RATE}:channel_layouts=mono")
    sink = graph.add("abuffersink")
    source.link_to(highpass)
    highpass.link_to(convert)
    convert.link_to(sink)
    graph.configure()
    return graph


def _frames(container: av.container.InputContainer):
    """Decoded frames of the first audio stream. Broken packets are skipped."""
    try:
        for packet in container.demux(container.streams.audio[0]):
            try:
                yield from packet.decode()
            except av.error.InvalidDataError:
                continue
    except av.error.InvalidDataError:
        return  # the file is broken from here on: keep what was decoded


def _pull(graph: av.filter.Graph, out: BinaryIO) -> int:
    """Writes everything the graph has ready. Returns the number of samples."""
    written = 0
    while True:
        try:
            frame = graph.pull()
        except (av.error.BlockingIOError, av.error.EOFError):
            return written
        samples = frame.to_ndarray()
        out.write(samples.astype("<f4").tobytes())
        written += samples.size


def decode(path: str, out: BinaryIO) -> int:
    """Writes at most MAX_DECODE_SECONDS. Returns the number of samples."""
    limit = MAX_DECODE_SECONDS * SAMPLE_RATE
    written, graph, source = 0, None, None
    with av.open(path, options=OPTIONS) as container:
        if not container.streams.audio:
            return 0
        for frame in _frames(container):
            shape = (frame.format.name, frame.layout.name, frame.sample_rate)
            if shape != source:  # first frame, or the format changes inside the file
                if graph:
                    graph.push(None)
                    written += _pull(graph, out)
                graph, source = _build_graph(frame), shape
            graph.push(frame)
            written += _pull(graph, out)
            if written >= limit:
                break
        if graph:
            graph.push(None)  # flushes the high-pass and the resampler
            written += _pull(graph, out)
    return written


def main(path: str, out: BinaryIO) -> int:
    """Returns the exit code. Any other error ends the process with code 1: a server fault."""
    try:
        written = decode(path, out)
    except av.error.FFmpegError:
        return EXIT_UNREADABLE
    return 0 if written else EXIT_UNREADABLE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.stdout.buffer))
