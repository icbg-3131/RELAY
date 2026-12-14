import io
import json
import math
import struct
import urllib.error
import urllib.request
import wave


def tone(freq=440, duration=0.6):
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as wav:
        wav.setparams((1, 2, 44100, 0, 'NONE', ''))
        frames = int(duration * 44100)
        values = (int(260 * math.sin(i * freq * math.tau / 44100) * math.sin(math.pi*i/frames))
                  for i in range(frames))
        wav.writeframes(struct.pack(f'<{frames}h', *values))
    return stream.getvalue()


def local(app, route, data=None, **headers):
    headers = {'X-Relay': app.csrf, 'Origin': app.url, **headers}
    if isinstance(data, dict):
        data = json.dumps(data).encode()
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(app.url + route, data, headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read()
