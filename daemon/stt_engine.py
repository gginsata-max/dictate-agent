"""Offline faster-whisper int8 STT engine with lazy load and idle RAM auto-unload."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import numpy as np
from faster_whisper import WhisperModel

from config_loader import STTConfig


class OfflineSTTEngine:
    """Thread-safe offline speech-to-text engine optimized for low-RAM CPUs."""

    def __init__(self, cfg: STTConfig) -> None:
        self.cfg = cfg
        self._model: WhisperModel | None = None
        self._lock = threading.Lock()
        self._last_used_at: float = 0.0

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self) -> WhisperModel:
        if self._model is None:
            self._model = WhisperModel(
                self.cfg.model_size,
                device="cpu",
                compute_type=self.cfg.compute_type,
                cpu_threads=self.cfg.cpu_threads,
            )
        self._last_used_at = time.monotonic()
        return self._model

    def unload_if_idle(self) -> bool:
        with self._lock:
            if self._model is not None and self.cfg.idle_unload_seconds > 0:
                if (time.monotonic() - self._last_used_at) >= self.cfg.idle_unload_seconds:
                    self._model = None
                    return True
        return False

    def force_unload(self) -> None:
        with self._lock:
            self._model = None

    def transcribe_pcm_sync(self, pcm_bytes: bytes) -> dict[str, Any]:
        if not pcm_bytes:
            return {"text": "", "language": self.cfg.language, "duration": 0.0}
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        with self._lock:
            model = self._ensure_model()
            segments, info = model.transcribe(
                audio,
                language=self.cfg.language,
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            self._last_used_at = time.monotonic()
        return {
            "text": text,
            "language": getattr(info, "language", self.cfg.language),
            "duration": round(len(audio) / float(self.cfg.sample_rate), 2),
        }

    def transcribe_wav_sync(self, wav_path: str) -> dict[str, Any]:
        import wave

        with wave.open(wav_path, "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            raw = wf.readframes(wf.getnframes())

        if sampwidth == 2:
            audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        else:
            audio = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0

        if n_channels > 1:
            audio = audio.reshape(-1, n_channels).mean(axis=1)
        if framerate != self.cfg.sample_rate and len(audio) > 0:
            ratio = self.cfg.sample_rate / float(framerate)
            target_len = max(1, int(len(audio) * ratio))
            audio = np.interp(
                np.linspace(0, len(audio) - 1, target_len),
                np.arange(len(audio)),
                audio,
            ).astype(np.float32)

        with self._lock:
            model = self._ensure_model()
            segments, info = model.transcribe(
                audio,
                language=self.cfg.language,
                beam_size=1,
                vad_filter=True,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            self._last_used_at = time.monotonic()
        return {
            "text": text,
            "language": getattr(info, "language", self.cfg.language),
            "duration": round(len(audio) / float(self.cfg.sample_rate), 2),
        }

    async def transcribe_pcm(self, pcm_bytes: bytes) -> dict[str, Any]:
        return await asyncio.to_thread(self.transcribe_pcm_sync, pcm_bytes)

    async def transcribe_wav(self, wav_path: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.transcribe_wav_sync, wav_path)
