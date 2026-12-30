"""Minimal client for OpenAI-compatible speech-to-text servers (Groq by default).

0.56 replaces the `openai` package with this small module: the app only ever needs two calls
(audio/transcriptions and audio/translations), and the shape below mirrors what the code used
before - `client.audio.transcriptions.create(model=..., file=(name, fileobj, mime), ...)` returning
an object with `.text` - so the rest of the program did not have to change. Errors are raised as
APIStatusError / APIConnectionError / APITimeoutError, the same names the code already handles.

Works with any server that speaks the OpenAI audio API: Groq (https://api.groq.com/openai/v1),
OpenAI itself, or a self-hosted compatible server.
"""
import httpx


class APIError(Exception):
    pass


class APIStatusError(APIError):
    def __init__(self, status_code, message):
        super().__init__(f'HTTP {status_code}: {message}')
        self.status_code = status_code
        self.message = message


class APIConnectionError(APIError):
    pass


class APITimeoutError(APIConnectionError):
    pass


class _Result:
    def __init__(self, text):
        self.text = text


class _Endpoint:
    def __init__(self, client, path):
        self._client = client
        self._path = path

    def create(self, model, file, prompt=None, temperature=None, language=None,
               response_format='json', audio_seconds=None, **extra):
        """POST one audio file. `audio_seconds` (not sent to the server) is the clip length for
        the local quota counter (src/usage.py); when the caller does not know it, it is read from
        the file header."""
        data = {'model': model, 'response_format': response_format}
        if prompt:
            data['prompt'] = prompt
        if temperature is not None:
            data['temperature'] = str(temperature)
        if language:
            data['language'] = language
        for k, v in extra.items():
            if v is not None:
                data[k] = str(v)
        name, fileobj = file[0], file[1]
        mime = file[2] if len(file) > 2 else 'application/octet-stream'
        url = self._client.base_url.rstrip('/') + self._path
        try:
            r = self._client.http.post(url, data=data, files={'file': (name, fileobj, mime)},
                                       headers={'Authorization': 'Bearer ' + self._client.api_key})
        except httpx.TimeoutException as e:
            raise APITimeoutError(str(e)) from e
        except httpx.HTTPError as e:
            raise APIConnectionError(str(e)) from e
        if r.status_code >= 400:
            try:
                msg = r.json().get('error', {}).get('message') or r.text
            except Exception:
                msg = r.text
            if r.status_code == 429:
                try:
                    import usage
                    usage.record_rate_limited(msg)
                except Exception:
                    pass
            raise APIStatusError(r.status_code, (msg or '')[:300])
        try:
            import usage
            usage.record_upload(audio_seconds if audio_seconds is not None else _clip_seconds(fileobj), r.headers)
        except Exception:
            pass
        if response_format == 'text':
            return _Result(r.text)
        return _Result((r.json() or {}).get('text', ''))


def _clip_seconds(fileobj):
    """Length of an uploaded clip in seconds from its header (wav/flac/ogg/…); 0 if unknown."""
    try:
        import io
        import soundfile as sf
        if isinstance(fileobj, (bytes, bytearray)):
            data = bytes(fileobj)
        else:
            fileobj.seek(0)
            data = fileobj.read()
        return float(sf.info(io.BytesIO(data)).duration)
    except Exception:
        return 0.0


class _Audio:
    def __init__(self, client):
        self.transcriptions = _Endpoint(client, '/audio/transcriptions')
        self.translations = _Endpoint(client, '/audio/translations')


class SpeechClient:
    """Drop-in for the subset of openai.OpenAI the app used."""

    def __init__(self, api_key, base_url, http_client):
        self.api_key = api_key
        self.base_url = base_url
        self.http = http_client
        self.audio = _Audio(self)
