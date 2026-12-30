import os
import time
import threading
import traceback
from PySide6.QtCore import QThread, QMutex, Signal
from collections import deque
from threading import Event

from utils import ConfigManager, save_journal_recording, log_error, prune_journal, play_sound

# Heavy modules are imported LAZILY, off the app's startup path. numpy / sounddevice /
# webrtcvad and the transcription stack (transcription.py pulls in openai → pydantic,
# httpx, numpy, soundfile — several seconds to import) are NOT needed to put the tray +
# key-listener up, only to actually record/transcribe. Importing them eagerly here was
# the bulk of the 3-5s cold start. main.py warms them in a background thread right after
# the tray appears, so the FIRST recording doesn't pay the cost either. Until loaded,
# these names are None; the ensure_* helpers populate them (idempotent, lock-guarded).
np = None
sd = None
webrtcvad = None
transcribe = None
prewarm_connection = None
transcribe_file = None
abort_inflight = None
_deps_lock = threading.Lock()


def ensure_recording_deps():
    """Load numpy / sounddevice / webrtcvad on demand (needed by _record_audio)."""
    global np, sd, webrtcvad
    if np is not None:
        return
    with _deps_lock:
        if np is None:
            import numpy as _np
            import sounddevice as _sd
            import webrtcvad as _wv
            np, sd, webrtcvad = _np, _sd, _wv


def ensure_transcription():
    """Load the transcription stack on demand (openai / httpx / numpy / soundfile via
    transcription.py) — the single biggest import, deferred off startup."""
    global transcribe, prewarm_connection, transcribe_file, abort_inflight
    if transcribe is not None:
        return
    with _deps_lock:
        if transcribe is None:
            from transcription import (transcribe as _t, prewarm_connection as _p,
                                       transcribe_file as _tf, abort_inflight as _ai)
            transcribe, prewarm_connection, transcribe_file = _t, _p, _tf
            abort_inflight = _ai


def _warn_status(e):
    """Build the status-bar warning string ('warn:<msg>') for a failed take, classifying
    proxy vs API vs other; falls back to a generic message."""
    try:
        from transcription import classify_failure
        _, msg = classify_failure(e)
    except Exception:
        msg = 'Ошибка распознавания'
    return 'warn:' + msg

# After the user resumes from pause they need a moment to start speaking again, so
# the silence auto-stop waits this many times longer than the configured
# silence_duration for the rest of that take (otherwise the resumed phrase gets clipped).
RESUME_SILENCE_FACTOR = 2


class ResultThread(QThread):
    """
    A thread class for handling audio recording, transcription, and result processing.

    This class manages the entire process of:
    1. Recording audio from the microphone
    2. Detecting speech and silence
    3. Saving the recorded audio as numpy array
    4. Transcribing the audio
    5. Emitting the transcription result

    Signals:
        statusSignal: Emits the current status of the thread (e.g., 'recording', 'transcribing', 'idle')
        resultSignal: Emits the transcription result
    """

    statusSignal = Signal(str)
    resultSignal = Signal(str)
    unsentSignal = Signal(str)   # journal path kept after a send failure / error
    emptySignal = Signal(str)    # journal path kept when recognition came back empty
    levelSignal = Signal(float)  # live input peak (0..1) for the status-bar meter

    def __init__(self):
        """
        Initialize the ResultThread.
        """
        super().__init__()
        self.is_recording = False
        self.is_running = True
        self.is_paused = False
        self.mode = 'ru'   # 'ru' = transcribe spoken language; 'en' = translate to English
        self._abandon_save = False  # on abandon: journal the take (accidental) vs drop it (Cancel)
        self.sample_rate = None
        # Multiplier on the silence auto-stop window; bumped after a resume so the
        # user gets longer to start speaking again before the take ends.
        self.silence_multiplier = 1
        self._t_stop = None   # perf_counter when a manual stop was requested (for latency logging)
        self._mic_failed = False      # the input device could not be opened (no/blocked mic)
        self._speech_detected = True  # did the take actually contain speech (gates journaling)
        self._speech_seconds = 999.0  # seconds of frames a strict VAD (level 3) called speech (0.6 silence filter)
        self._p95_db = 0.0            # 95th-percentile frame loudness, dBFS (0.6 silence filter)
        self._journal_path = None     # on-disk safety copy of the captured audio
        self._pending_audio = None    # ref to the captured audio (for a fallback save)
        self._unsent_notified = False
        self._journal_done = Event()
        self._transcribing = False    # True only while the blocking transcribe() runs
        self._user_aborted = False    # the user bailed mid-transcribe (folder/cancel click)
        self.mutex = QMutex()

    def _quiet_take(self):
        """True when the take had next to no speech. Measured thresholds: real dictation
        has >= 2.8 s of strict-VAD speech and p95 loudness around -41…-44 dBFS; silence
        has 0.0 s and -50…-58 dBFS. Under 0.3 s of strict-VAD speech, or a p95 below
        -49 dBFS, is treated as silence."""
        return self._speech_seconds < 0.3 or self._p95_db < -49.0

    def stop_recording(self):
        """Stop the current recording session."""
        self.mutex.lock()
        self.is_recording = False
        self._t_stop = time.perf_counter()
        self.mutex.unlock()

    def pause_recording(self):
        """Suspend capturing audio (and the silence auto-stop) without ending the take."""
        self.mutex.lock()
        self.is_paused = True
        self.mutex.unlock()

    def resume_recording(self):
        """Resume capturing into the same take. Also widens the silence auto-stop window
        for the rest of the take (see RESUME_SILENCE_FACTOR) so the resumed phrase isn't
        clipped."""
        self.mutex.lock()
        self.is_paused = False
        self.silence_multiplier = RESUME_SILENCE_FACTOR
        self.mutex.unlock()

    def stop(self):
        """Stop the entire thread execution."""
        self.mutex.lock()
        self.is_running = False
        self.mutex.unlock()
        self.statusSignal.emit('idle')
        self.wait()

    def abandon(self, save=False):
        """Ask the thread to discard the current take WITHOUT blocking (no wait()): run()
        re-checks is_running after recording and bails cleanly, inserting nothing.
        save=True → if the take has real speech, JOURNAL it first so an ACCIDENTAL discard
        (a stray click on resend/folder while dragging the bar) doesn't lose the dictation.
        save=False (Cancel) just drops it."""
        self.mutex.lock()
        self.is_running = False
        self._abandon_save = save
        transcribing = self._transcribing
        if transcribing:
            self._user_aborted = True   # set ATOMICALLY with the _transcribing read
        self.mutex.unlock()
        if transcribing and abort_inflight is not None:
            try:
                abort_inflight()
            except Exception:
                pass

    def run(self):
        """Main execution method for the thread."""
        self._journal_path = None
        self._pending_audio = None
        self._unsent_notified = False
        self._transcribing = False
        self._user_aborted = False
        self._journal_done = Event()
        self._journal_done.set()   # nothing journaled yet
        try:
            if not self.is_running:
                return

            self.mutex.lock()
            self.is_recording = True
            self.mutex.unlock()

            # Load the lazily-deferred heavy deps before we record/transcribe. Normally
            # main.py's background warm-up has already imported them (so this returns
            # instantly); if the user records before that finished, this blocks here once.
            ensure_recording_deps()
            ensure_transcription()

            # Warm the TLS+proxy tunnel to the API while the user is still speaking, so
            # the transcription POST at stop reuses a hot connection instead of paying a
            # fresh DNS+TCP+TLS+proxy-CONNECT handshake. Daemon thread, errors swallowed:
            # a slow/down proxy can never block recording. Off => byte-identical old path.
            if ConfigManager.get_config_value('model_options', 'api', 'prewarm_connection'):
                threading.Thread(target=prewarm_connection, daemon=True).start()

            self.statusSignal.emit('recording')
            ConfigManager.console_print('Recording...')
            play_sound('start')          # optional cue: recording has begun
            audio_data = self._record_audio()

            if not self.is_running:
                # Abandoned mid-take. If this was an accidental discard (save=True, e.g. a
                # stray click on resend/folder while dragging the bar) and there's real
                # speech, JOURNAL it so the dictation isn't lost; a deliberate Cancel
                # (save=False) just drops it.
                if self._abandon_save and audio_data is not None and self._speech_detected:
                    try:
                        save_journal_recording(audio_data, self.sample_rate)
                        ConfigManager.console_print('Abandoned take had speech → saved to journal (not lost).')
                    except Exception:
                        pass
                return

            if audio_data is None:
                if not self._mic_failed:
                    self.statusSignal.emit('idle')
                # On mic failure the status bar already shows 'no_mic' and auto-hides
                # itself — don't override it with 'idle' (which would close instantly).
                return

            if self._t_stop is not None:
                ConfigManager.console_print(
                    f'Key->stop latency: {1000 * (time.perf_counter() - self._t_stop):.0f} ms')

            # Safety journal: write the captured audio to disk in the BACKGROUND (off the
            # stop->text path, so it adds no latency) BEFORE transcribing. We journal EVERY
            # take that reached here (already >= min_duration) — even if VAD did not flag
            # speech. Gating on speech_detected meant a flaky/quiet mic (VAD misses the speech)
            # + a later send hang could LOSE the whole dictation and never even create the
            # backup folder. A rare near-silent .wav in the rolling backup (bounded by
            # misc.unsent_keep) is a cheap price; a silently lost take is not. If anything below
            # goes wrong (empty result, API error, hang, even a hard crash) this .wav survives.
            self._start_journal(audio_data)

            self.statusSignal.emit('transcribing')
            ConfigManager.console_print('Transcribing...')
            play_sound('stop')           # optional cue: recording finished
            play_sound('transcribe')     # optional cue: recognition started

            # Time the transcription process
            start_time = time.perf_counter()
            self.mutex.lock()
            self._transcribing = True
            aborted = self._user_aborted
            still_running = self.is_running
            self.mutex.unlock()
            if aborted or not still_running:
                # A cancel/folder click landed just before we started the request (or in the
                # gap right after recording). The audio is already journaled - bail quietly.
                self.statusSignal.emit('idle')
                return
            try:
                result = transcribe(audio_data, self.mode)
            except Exception:
                self.mutex.lock()
                self._transcribing = False
                aborted = self._user_aborted
                self.mutex.unlock()
                # The user aborted a stuck transcription (folder/cancel): the audio was
                # already journaled before transcribe, so bail quietly - no 'send failed'
                # balloon (they intentionally moved on, often to resend a file).
                if aborted:
                    self.statusSignal.emit('idle')
                    return
                # Send/transcription failed (proxy/network down, retries/timeout exhausted).
                # Keep the journal as the backup + notify, then fall through to error handling.
                self._notify_unsent()
                raise
            self.mutex.lock()
            self._transcribing = False
            self.mutex.unlock()
            end_time = time.perf_counter()

            # A quiet take (next to no VAD speech, or nothing louder than a whisper) that still
            # "heard" something short or stock («Thank you for watching!», «You», «Um,») is noise,
            # not dictation; a whole answer that is nothing but a stock outro is junk even on a
            # loud take. The audio is journaled either way, so nothing is lost; nothing is pasted.
            if result and result.strip():
                from transcription import looks_like_silence_hallucination
                quiet = self._quiet_take()
                if looks_like_silence_hallucination(result, quiet=quiet):
                    ConfigManager.console_print(
                        f'[filter] dropped stock output {result!r} '
                        f'(quiet take: speech {self._speech_seconds:.2f} s, p95 {self._p95_db:.1f} dBFS)'
                        if quiet else f'[filter] dropped stock outro {result!r}')
                    result = ''

            transcription_time = end_time - start_time
            ConfigManager.console_print(f'Transcription completed in {transcription_time:.2f} seconds. Post-processed line: {result}')

            if not self.is_running:
                return

            if result and result.strip():
                # Success — but KEEP the recording (EVERY take is backed up, a rolling buffer
                # pruned to misc.unsent_keep), so even a truncated/wrong result can be resent
                # from the saved .wav. (Previously the journal was deleted here.)
                self.statusSignal.emit('idle')
                self.resultSignal.emit(result)
            else:
                # Recognised nothing (genuine silence OR an over-eager hallucination
                # filter). The request SUCCEEDED, it just came back empty — so this is
                # NOT a send failure. Keep the journal so the audio isn't lost and notify
                # via the separate 'empty' path.
                self.statusSignal.emit('idle')
                self.emptySignal.emit(self._journal_path or '')
                self.resultSignal.emit('')

        except Exception as e:
            log_error('ResultThread.run', e)
            traceback.print_exc()
            self._notify_unsent()
            self.statusSignal.emit(_warn_status(e))
            self.resultSignal.emit('')
        finally:
            self.stop_recording()
            # Every take is kept as a backup now; bound the folder to misc.unsent_keep after
            # each take (wait briefly for the async journal write so the newest is counted).
            try:
                self._journal_done.wait(timeout=2.0)
                prune_journal()
            except Exception:
                pass

    def _start_journal(self, audio_data):
        """Write the captured audio to the on-disk journal in a daemon thread (off the
        critical path). Keeps a reference so a fallback save is possible if it fails."""
        self._pending_audio = audio_data
        self._journal_done = Event()

        def work():
            try:
                t0 = time.perf_counter()
                self._journal_path = save_journal_recording(audio_data, self.sample_rate)
                ConfigManager.console_print(
                    f'[timing] journal={1000 * (time.perf_counter() - t0):.0f}ms')
            except Exception:
                self._journal_path = None
            finally:
                self._journal_done.set()

        threading.Thread(target=work, daemon=True).start()

    def _notify_unsent(self):
        """A take did NOT become inserted text (send failure / error) → make sure its
        audio is on disk and tell the user exactly once."""
        if self._unsent_notified:
            return
        try:
            self._journal_done.wait(timeout=5.0)
        except Exception:
            pass
        path = self._journal_path
        if not path and self._pending_audio is not None:
            # The background journal write failed — last-ditch synchronous save so the
            # audio isn't lost (this must not reproduce the silent-loss symptom).
            path = save_journal_recording(self._pending_audio, self.sample_rate)
            self._journal_path = path
        if path:
            self._unsent_notified = True
            self.unsentSignal.emit(path)

    def _record_audio(self):
        """
        Record audio from the microphone and save it to a temporary file.

        :return: numpy array of audio data, or None if the recording is too short
        """
        ensure_recording_deps()   # numpy / sounddevice / webrtcvad (lazy; usually pre-warmed)
        recording_options = ConfigManager.get_config_section('recording_options')
        self.sample_rate = recording_options.get('sample_rate') or 16000
        frame_duration_ms = 30  # 30ms frame duration for WebRTC VAD
        frame_size = int(self.sample_rate * (frame_duration_ms / 1000.0))
        silence_duration_ms = recording_options.get('silence_duration') or 900
        silence_frames = int(silence_duration_ms / frame_duration_ms)

        # 150ms delay before starting VAD to avoid mistaking the sound of key pressing for voice
        initial_frames_to_skip = int(0.15 * self.sample_rate / frame_size)
        # 0.6 silence filter — measured for EVERY mode, independently of the auto-stop VAD below:
        # a strict VAD (3) counts speech frames (level 2 calls room noise "speech" for seconds),
        # and per-frame RMS gives the loudness of the take (see _quiet_take for the thresholds,
        # chosen on real dictations vs silent takes from a quiet microphone).
        vad_strict = webrtcvad.Vad(3)
        speech3_frames = 0
        frame_rms = []

        # Create VAD only for recording modes that use it
        recording_mode = recording_options.get('recording_mode') or 'continuous'
        vad = None
        if recording_mode in ('voice_activity_detection', 'continuous'):
            vad = webrtcvad.Vad(2)  # VAD aggressiveness: 0 to 3, 3 being the most aggressive
            speech_detected = False
            silent_frame_count = 0
            no_speech_frames = int(500 / frame_duration_ms)  # warn after ~0.5s without speech
            vad_frames_seen = 0
            no_speech_warned = False

        audio_buffer = deque(maxlen=frame_size)
        recording = []

        data_ready = Event()

        def audio_callback(indata, frames, time, status):
            if status:
                ConfigManager.console_print(f"Audio callback status: {status}")
            audio_buffer.extend(indata[:, 0])
            data_ready.set()

        # Open the microphone. If this fails (no device / access blocked / unplugged),
        # tell the user via the status bar and abort the take instead of dying silently.
        self._mic_failed = False
        try:
            from utils import open_input_stream
            # 0.6.1: the saved mic is checked first (the raw sound card on a PipeWire/PulseAudio
            # system, or a mic that is not connected → system default), and if it still cannot be
            # opened (busy / unplugged) the take records from the system default instead of failing.
            stream, _used = open_input_stream(
                recording_options.get('sound_device'), ConfigManager.console_print,
                samplerate=self.sample_rate, channels=1, dtype='int16',
                blocksize=frame_size, callback=audio_callback)
        except Exception as e:
            ConfigManager.console_print(f'Microphone could not be opened: {e}')
            self._mic_failed = True
            self.statusSignal.emit('no_mic')
            return None

        try:
            was_paused = False
            while self.is_running and self.is_recording:
                if not data_ready.wait(timeout=0.05):
                    continue   # re-check the stop flag promptly even on a slow (MME) device
                data_ready.clear()

                if len(audio_buffer) < frame_size:
                    continue

                # Save frame
                frame = np.array(list(audio_buffer), dtype=np.int16)
                audio_buffer.clear()

                # Live input level for the status-bar mini meter (frame peak, 0..1). Cheap,
                # ~30/s; 0 while paused so the meter falls back. Queued to the GUI thread.
                try:
                    self.levelSignal.emit(0.0 if self.is_paused else float(np.abs(frame).max()) / 32768.0)
                except Exception:
                    pass
                if len(frame) == frame_size and not self.is_paused:
                    try:
                        frame_rms.append(float(np.sqrt(np.mean(frame.astype(np.float64) ** 2))) / 32768.0)
                        if vad_strict.is_speech(frame.tobytes(), self.sample_rate):
                            speech3_frames += 1
                    except Exception:
                        pass

                # While paused: discard captured audio and freeze the silence timer
                # (recording continues into the same take when resumed).
                if self.is_paused:
                    was_paused = True
                    continue

                # Just resumed: reset the silence counter so the start of the resumed
                # phrase isn't clipped by silence accumulated around the pause.
                if was_paused:
                    was_paused = False
                    if vad:
                        silent_frame_count = 0

                recording.extend(frame)

                # Avoid trying to detect voice in initial frames
                if initial_frames_to_skip > 0:
                    initial_frames_to_skip -= 1
                    continue

                if vad:
                    vad_frames_seen += 1
                    # After a resume, silence_multiplier widens the auto-stop window.
                    effective_silence = silence_frames * max(1, self.silence_multiplier)
                    if vad.is_speech(frame.tobytes(), self.sample_rate):
                        silent_frame_count = 0
                        if not speech_detected:
                            ConfigManager.console_print("Speech detected.")
                            speech_detected = True
                            if no_speech_warned:
                                self.statusSignal.emit('recording')   # clear the no-mic warning
                    else:
                        silent_frame_count += 1

                    # No speech ~0.5s after the start → warn that the mic seems silent.
                    if (not speech_detected) and (not no_speech_warned) and vad_frames_seen >= no_speech_frames:
                        no_speech_warned = True
                        ConfigManager.console_print('No speech detected within ~0.5s — possible mic problem.')
                        self.statusSignal.emit('no_speech')

                    if speech_detected and silent_frame_count > effective_silence:
                        break
        finally:
            # Release the device immediately: abort() skips the buffer drain that a
            # plain close does, trimming the lag between the stop key and transcription.
            try:
                stream.abort()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

        # Whether the take actually contained speech (gates the safety journal so pure
        # silence/noise doesn't pollute the unsent folder). Non-VAD modes have no detector
        # → treat as speech so press/hold modes always journal.
        self._speech_detected = bool(speech_detected) if vad else True
        # How much real speech the take had (0.6 silence filter): strict-VAD seconds and the
        # 95th-percentile frame loudness. See _quiet_take for how they are read.
        self._speech_seconds = speech3_frames * frame_duration_ms / 1000.0
        if frame_rms:
            p95 = float(np.percentile(frame_rms, 95))
            self._p95_db = 20.0 * float(np.log10(p95)) if p95 > 1e-9 else -120.0
        else:
            self._p95_db = -120.0

        audio_data = np.array(recording, dtype=np.int16)
        duration = len(audio_data) / self.sample_rate

        ConfigManager.console_print(
            f'Recording finished. Size: {audio_data.size} samples, Duration: {duration:.2f} seconds, '
            f'speech(strict VAD) {self._speech_seconds:.2f} s, loudness p95 {self._p95_db:.1f} dBFS')

        min_duration_ms = recording_options.get('min_duration') or 100

        if (duration * 1000) < min_duration_ms:
            ConfigManager.console_print(f'Discarded due to being too short.')
            return None

        # Append a short trailing silence so the model reliably adds end-of-sentence
        # punctuation even on a forced stop. A voice-activity stop already leaves a
        # silent tail (the model uses it as an "end of utterance" cue); this gives the
        # same cue to manual stops, which otherwise cut off abruptly with no punctuation.
        tail = np.zeros(int(self.sample_rate * 0.7), dtype=np.int16)
        audio_data = np.concatenate([audio_data, tail])

        return audio_data


class ResendThread(QThread):
    """Re-transcribe a previously SAVED recording (the status-bar 'resend last' button):
    read the .wav from disk, run it through the same transcription path, and hand the text
    back for insertion — just like a normal take but sourced from a file, not the mic."""

    resultSignal = Signal(str, str)   # (text, source wav path)
    statusSignal = Signal(str)

    def __init__(self, path, mode='ru'):
        super().__init__()
        self.path = path
        self.mode = mode   # 'ru' transcribe / 'en' translate-to-English

    def run(self):
        try:
            ensure_transcription()   # lazy openai/httpx stack (usually pre-warmed by main)
            self.statusSignal.emit('transcribing')
            text = transcribe_file(self.path, self.mode)   # uploads the file as-is (any API format)
            self.statusSignal.emit('idle')
            self.resultSignal.emit(text or '', self.path)
        except Exception as e:
            log_error('ResendThread', e)
            self.statusSignal.emit(_warn_status(e))
            self.resultSignal.emit('', self.path)
