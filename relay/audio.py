"""Decode local files into one bounded, metadata-free WAV format."""
import functools
import hashlib
import io
import re
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import imageio_ffmpeg

RATE = 44_100
SECONDS = 60
MAX_INPUT = 24 * 1024 * 1024
MAX_WAV = RATE * 2 * SECONDS + 44
FORMATS = {'.mp3': 'mp3', '.aif': 'aiff', '.aiff': 'aiff', '.wav': 'wav', '.m4a': 'mov'}
HASH = re.compile('[0-9a-f]{64}')
# Prevent a burst of imports from occupying all memory on a small Mac.
converters = threading.BoundedSemaphore(2)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def convert(data, name):
    fmt = FORMATS.get(Path(name).suffix.lower())
    if not fmt or not 0 < len(data) <= MAX_INPUT:
        raise ValueError('Choose an MP3, WAV, AIFF or M4A up to 24 MiB.')
    # A seekable descriptor also works for M4As whose index is at the end.
    # No file or network protocol is available to an input demuxer.
    with converters, tempfile.TemporaryFile() as source:
        source.write(data)
        source.seek(0)
        try:
            result = subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-nostdin', '-xerror',
                '-threads', '1', '-protocol_whitelist', 'fd', '-f', fmt, '-i', 'fd:',
                '-map', '0:a:0', '-vn', '-sn', '-dn', '-t', str(SECONDS + 1),
                '-ar', str(RATE), '-ac', '1', '-f', 's16le', 'pipe:1'
            ], stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
        except subprocess.TimeoutExpired:
            raise ValueError('Audio conversion timed out.') from None
    if result.returncode or not result.stdout:
        raise ValueError('Cannot read this audio file.')
    if len(result.stdout) > MAX_WAV - 44:
        raise ValueError('Choose a clip of 60 seconds or less.')
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', ''))
        wav.writeframes(result.stdout)
    return output.getvalue()


@functools.lru_cache(maxsize=1)
def voices():
    listing = subprocess.check_output(['/usr/bin/say', '-v', '?'], text=True, timeout=8)
    return [match[1] for line in listing.splitlines()
            if (match := re.match(r'^(.+?)\s+[a-z]{2,3}_[A-Z]{2}\s+#', line))]


def speech(text, voice, rate):
    if not isinstance(text, str) or not text.strip() or len(text) > 400 or '\0' in text:
        raise ValueError('Enter 1–400 characters.')
    if (voice != '' and voice not in voices()) or type(rate) is not int or not 90 <= rate <= 270:
        raise ValueError('Invalid voice or speed.')
    if '[[' in text:
        raise ValueError('Embedded speech commands are not supported.')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'speech.aiff'
        args = ['/usr/bin/say', '-o', str(path), '-r', str(rate), '-f', '-']
        if voice:
            args.extend(['-v', voice])
        try:
            with converters:
                subprocess.run(args, input=text.encode(), timeout=20, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not path.exists() or not 4096 < path.stat().st_size <= MAX_INPUT:
                raise ValueError('Try a shorter phrase or another voice.')
            return convert(path.read_bytes(), path.name)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            raise ValueError('Could not generate speech. Try another voice.') from None
