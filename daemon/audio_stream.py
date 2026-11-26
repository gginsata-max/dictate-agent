"""Real-time microphone audio capture with RMS energy VAD chunking."""

from __future__ import annotations

import asyncio
import math
import shutil
import struct
from collections.abc import Awaitable, Callable

ChunkCallback = Callable[[bytes], Awaitable[None]]


def _pcm16_rms(pcm: bytes) -> float:
    count = len(pcm) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    sq_sum = sum(s * s for s in samples)
    return math.sqrt(sq_sum / count)


class AudioStreamRecorder:
    """Captures 16kHz mono PCM via ffmpeg (or pw-record) and emits speech chunks via VAD."""

    def __init__(
        self,
        sample_rate: int = 16000,
        vad_silence_ms: int = 750,
        max_chunk_seconds: float = 6.0,
        energy_threshold: float = 320.0,
    ) -> None:
        self.sample_rate = sample_rate
        self.vad_silence_ms = vad_silence_ms
        self.max_chunk_seconds = max_chunk_seconds
        self.energy_threshold = energy_threshold
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._all_chunks: list[bytes] = []

    @property
    def is_recording(self) -> bool:
        return self._running

    def _build_cmd(self) -> list[str]:
        if shutil.which("ffmpeg"):
            return [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "pulse",
                "-i",
                "default",
                "-ar",
                str(self.sample_rate),
                "-ac",
                "1",
                "-f",
                "s16le",
                "-",
            ]
        if shutil.which("pw-record"):
            return [
                "pw-record",
                "--rate",
                str(self.sample_rate),
                "--channels",
                "1",
                "--format",
                "s16",
                "-",
            ]
        raise RuntimeError("Ses kaydı için ffmpeg veya pw-record bulunamadı.")

    async def start(self, on_chunk: ChunkCallback) -> None:
        if self._running:
            return
        cmd = self._build_cmd()
        self._all_chunks.clear()
        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._running = True
        self._task = asyncio.create_task(self._read_loop(on_chunk))

    async def _read_loop(self, on_chunk: ChunkCallback) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        frame_bytes = int(self.sample_rate * 0.02) * 2  # 20ms frame
        silence_frames_limit = max(5, self.vad_silence_ms // 20)
        max_chunk_bytes = int(self.sample_rate * self.max_chunk_seconds * 2)
        min_speech_bytes = int(self.sample_rate * 0.45 * 2)

        buf = bytearray()
        speech_active = False
        silent_frames = 0

        try:
            while self._running:
                frame = await self._proc.stdout.readexactly(frame_bytes)
                rms = _pcm16_rms(frame)
                if rms >= self.energy_threshold:
                    speech_active = True
                    silent_frames = 0
                    buf.extend(frame)
                else:
                    if speech_active:
                        silent_frames += 1
                        buf.extend(frame)

                if speech_active and (silent_frames >= silence_frames_limit or len(buf) >= max_chunk_bytes):
                    if len(buf) >= min_speech_bytes:
                        chunk = bytes(buf)
                        self._all_chunks.append(chunk)
                        await on_chunk(chunk)
                    buf.clear()
                    speech_active = False
                    silent_frames = 0
        except (asyncio.IncompleteReadError, asyncio.CancelledError):
            if len(buf) >= min_speech_bytes:
                chunk = bytes(buf)
                self._all_chunks.append(chunk)
                try:
                    await on_chunk(chunk)
                except Exception:
                    pass
        except Exception:
            pass

    async def stop(self) -> None:
        self._running = False
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self._proc.kill()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=2.0)
            except Exception:
                self._task.cancel()
        self._proc = None
        self._task = None
