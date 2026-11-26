"""Wayland/X11 clipboard and desktop notification helpers."""

from __future__ import annotations

import shutil
import subprocess


def copy_to_clipboard(text: str) -> bool:
    """Copy text to Wayland (wl-copy) or X11 clipboard without hanging."""
    if not text:
        return False

    if shutil.which("wl-copy"):
        try:
            proc = subprocess.Popen(
                ["wl-copy", "--type", "text/plain;charset=utf-8"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            assert proc.stdin is not None
            proc.stdin.write(text.encode("utf-8"))
            proc.stdin.close()
            # wl-copy forks into background; give it a brief moment to read stdin
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
            return True
        except Exception:
            pass

    for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(
                    cmd,
                    input=text.encode("utf-8"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=True,
                )
                return True
            except Exception:
                continue
    return False


def notify_desktop(title: str, body: str, timeout_ms: int = 2500) -> bool:
    """Send a best-effort desktop notification via notify-send."""
    if not shutil.which("notify-send"):
        return False
    try:
        subprocess.Popen(
            ["notify-send", "-t", str(timeout_ms), title, body[:200]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False
