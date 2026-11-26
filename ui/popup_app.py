"""Compact Kivy desktop pop-up for Dictate Agent (live STT, chat refinement, 0-15 scorecard, memory/vision tabs)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from typing import Any

os.environ.setdefault("KIVY_NO_ARGS", "1")

import httpx
import websockets
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.tabbedpanel import TabbedPanel, TabbedPanelItem
from kivy.uix.textinput import TextInput

SERVER_HTTP = os.getenv("DICTATE_SERVER_URL", "http://127.0.0.1:8795")
SERVER_WS = SERVER_HTTP.replace("http://", "ws://").replace("https://", "wss://") + "/ws/live"


class DictatePopupApp(App):
    """Kivy pop-up overlay with keyboard-first workflow and live WebSocket updates."""

    def __init__(self, start_hidden: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.start_hidden = start_hidden
        self.active_session_id: int | None = None
        self.is_recording = False
        self.visible = not start_hidden
        self._ws_stop = threading.Event()

    def build(self) -> BoxLayout:
        self.title = "Dictate Agent"
        Window.size = (680, 760)
        Window.clearcolor = (0.09, 0.10, 0.13, 1)
        Window.bind(on_key_down=self._on_key_down)
        if self.start_hidden:
            Clock.schedule_once(lambda *_: self._hide_window(), 0.1)

        root = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6))

        # 1. Header Bar
        header = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6))
        self.mic_btn = Button(
            text="Mikrofon (F2)",
            size_hint_x=None,
            width=dp(130),
            background_color=(0.18, 0.52, 0.88, 1),
        )
        self.mic_btn.bind(on_release=lambda *_: self._toggle_dictation())

        self.mode_spinner = Spinner(
            text="deep",
            values=("deep", "fast"),
            size_hint_x=None,
            width=dp(80),
        )
        self.score_label = Label(
            text="Puan: --/15",
            size_hint_x=None,
            width=dp(105),
            color=(0.45, 0.88, 0.62, 1),
            bold=True,
        )
        self.project_input = TextInput(
            hint_text="Proje yolu (opsiyonel)",
            multiline=False,
            font_size="12sp",
            background_color=(0.14, 0.16, 0.20, 1),
            foreground_color=(0.92, 0.94, 0.97, 1),
        )
        new_btn = Button(text="+ Yeni", size_hint_x=None, width=dp(70))
        new_btn.bind(on_release=lambda *_: self._new_session())
        header.add_widget(self.mic_btn)
        header.add_widget(self.mode_spinner)
        header.add_widget(self.score_label)
        header.add_widget(self.project_input)
        header.add_widget(new_btn)
        root.add_widget(header)

        # 2. Live Dictation Strip
        dict_strip = BoxLayout(size_hint_y=None, height=dp(88), spacing=dp(6))
        self.dictate_input = TextInput(
            hint_text="Canlı dikte metni burada akar veya doğrudan yazıp 'Derle' diyebilirsiniz...",
            multiline=True,
            font_size="13sp",
            background_color=(0.13, 0.15, 0.19, 1),
            foreground_color=(0.95, 0.96, 0.98, 1),
        )
        process_btn = Button(
            text="Derle",
            size_hint_x=None,
            width=dp(86),
            background_color=(0.20, 0.65, 0.45, 1),
        )
        process_btn.bind(on_release=lambda *_: self._process_dictation_text())
        dict_strip.add_widget(self.dictate_input)
        dict_strip.add_widget(process_btn)
        root.add_widget(dict_strip)

        self.status_label = Label(
            text="Hazır | Kısayollar: F2/Ctrl+R Dikte · Ctrl+Enter Gönder · Ctrl+Shift+C Kopyala · Esc Gizle",
            size_hint_y=None,
            height=dp(22),
            font_size="11sp",
            color=(0.68, 0.72, 0.78, 1),
            halign="left",
        )
        self.status_label.bind(size=lambda inst, val: setattr(inst, "text_size", (val[0], None)))
        root.add_widget(self.status_label)

        # 3. Tabs
        tabs = TabbedPanel(do_default_tab=False, tab_width=dp(190))

        # Tab 1: Chat & Final Output
        tab1 = TabbedPanelItem(text="Sohbet & Nihai Çıktı")
        t1_box = BoxLayout(orientation="vertical", padding=dp(4), spacing=dp(6))

        self.chat_view = TextInput(
            readonly=True,
            multiline=True,
            font_size="12sp",
            background_color=(0.11, 0.12, 0.15, 1),
            foreground_color=(0.88, 0.91, 0.95, 1),
        )
        t1_box.add_widget(self.chat_view)

        chat_row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
        self.chat_input = TextInput(
            hint_text="Çıktıyı geliştirmek için yazın (web ara / detay ekle / kısalt)...",
            multiline=False,
            font_size="13sp",
            background_color=(0.14, 0.16, 0.20, 1),
            foreground_color=(0.95, 0.96, 0.98, 1),
        )
        send_btn = Button(text="Gönder", size_hint_x=None, width=dp(84))
        send_btn.bind(on_release=lambda *_: self._send_chat())
        chat_row.add_widget(self.chat_input)
        chat_row.add_widget(send_btn)
        t1_box.add_widget(chat_row)

        out_header = BoxLayout(size_hint_y=None, height=dp(28), spacing=dp(6))
        out_header.add_widget(Label(text="Nihai Çıktı (Otomatik Panoda)", font_size="12sp", bold=True, halign="left"))
        copy_btn = Button(text="Panoya Kopyala", size_hint_x=None, width=dp(130), background_color=(0.24, 0.48, 0.80, 1))
        copy_btn.bind(on_release=lambda *_: self._copy_final())
        hide_btn = Button(text="Gizle (Esc)", size_hint_x=None, width=dp(95))
        hide_btn.bind(on_release=lambda *_: self._hide_window())
        out_header.add_widget(copy_btn)
        out_header.add_widget(hide_btn)
        t1_box.add_widget(out_header)

        self.final_output_box = TextInput(
            size_hint_y=0.45,
            multiline=True,
            font_size="13sp",
            background_color=(0.08, 0.11, 0.14, 1),
            foreground_color=(0.75, 0.95, 0.82, 1),
        )
        t1_box.add_widget(self.final_output_box)
        tab1.add_widget(t1_box)
        tabs.add_widget(tab1)

        # Tab 2: Agents & 0-15 Score
        tab2 = TabbedPanelItem(text="Ajanlar & Puan (0-15)")
        self.agents_box = TextInput(
            readonly=True,
            multiline=True,
            font_size="12sp",
            background_color=(0.11, 0.12, 0.15, 1),
            foreground_color=(0.88, 0.91, 0.95, 1),
        )
        tab2.add_widget(self.agents_box)
        tabs.add_widget(tab2)

        # Tab 3: Sessions, Memories & Visions
        tab3 = TabbedPanelItem(text="Oturumlar, Hafıza & Vizyon")
        t3_box = BoxLayout(orientation="vertical", padding=dp(4), spacing=dp(6))
        refresh_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        ref_btn = Button(text="Yenile", size_hint_x=None, width=dp(90))
        ref_btn.bind(on_release=lambda *_: self._refresh_lists())
        self.mem_search_input = TextInput(
            hint_text="Hafıza ara...",
            multiline=False,
            font_size="12sp",
            background_color=(0.14, 0.16, 0.20, 1),
            foreground_color=(0.95, 0.96, 0.98, 1),
        )
        mem_btn = Button(text="Ara", size_hint_x=None, width=dp(65))
        mem_btn.bind(on_release=lambda *_: self._search_memories())
        refresh_row.add_widget(ref_btn)
        refresh_row.add_widget(self.mem_search_input)
        refresh_row.add_widget(mem_btn)
        t3_box.add_widget(refresh_row)

        self.sessions_scroll = ScrollView(size_hint_y=0.45)
        self.sessions_list = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4))
        self.sessions_list.bind(minimum_height=self.sessions_list.setter("height"))
        self.sessions_scroll.add_widget(self.sessions_list)
        t3_box.add_widget(self.sessions_scroll)

        self.memory_vision_view = TextInput(
            readonly=True,
            multiline=True,
            font_size="12sp",
            background_color=(0.10, 0.11, 0.14, 1),
            foreground_color=(0.86, 0.89, 0.94, 1),
        )
        t3_box.add_widget(self.memory_vision_view)
        tab3.add_widget(t3_box)
        tabs.add_widget(tab3)

        root.add_widget(tabs)

        threading.Thread(target=self._run_ws_loop, daemon=True).start()
        Clock.schedule_once(lambda *_: self._refresh_lists(), 0.4)
        return root

    def on_stop(self) -> None:
        self._ws_stop.set()

    # -------------------- Window & Shortcuts --------------------
    def _show_window(self) -> None:
        Window.show()
        Window.raise_window()
        self.visible = True

    def _hide_window(self) -> None:
        Window.hide()
        self.visible = False

    def _on_key_down(self, _win: Any, key: int, _scancode: int, _codepoint: str, modifiers: list[str]) -> bool:
        if key == 27:  # Esc
            self._hide_window()
            return True
        if key == 283 or ("ctrl" in modifiers and key == ord("r")):  # F2 or Ctrl+R
            self._toggle_dictation()
            return True
        if "ctrl" in modifiers and "shift" in modifiers and key == ord("c"):
            self._copy_final()
            return True
        if "ctrl" in modifiers and key == ord("n"):
            self._new_session()
            return True
        if "ctrl" in modifiers and key in (13, 271):  # Ctrl+Enter
            if self.chat_input.text.strip():
                self._send_chat()
            elif self.dictate_input.text.strip():
                self._process_dictation_text()
            return True
        return False

    # -------------------- Async HTTP Actions --------------------
    def _run_bg(self, coro_fn: Any) -> None:
        threading.Thread(target=lambda: asyncio.run(coro_fn()), daemon=True).start()

    def _set_status(self, text: str) -> None:
        Clock.schedule_once(lambda *_: setattr(self.status_label, "text", text), 0)

    def _new_session(self) -> None:
        async def _task() -> None:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.post(
                    f"{SERVER_HTTP}/api/sessions",
                    json={"title": "Yeni Dikte", "active_project_path": self.project_input.text.strip() or None, "mode": self.mode_spinner.text},
                )
                data = r.json()
                self.active_session_id = data["id"]
            Clock.schedule_once(lambda *_: self._clear_active_views(), 0)
            self._set_status(f"Yeni oturum açıldı (#{self.active_session_id})")

        self._run_bg(_task)

    def _clear_active_views(self) -> None:
        self.dictate_input.text = ""
        self.chat_view.text = ""
        self.final_output_box.text = ""
        self.agents_box.text = ""
        self.score_label.text = "Puan: --/15"

    def _toggle_dictation(self) -> None:
        async def _task() -> None:
            self._set_status("Mikrofon durumu değiştiriliyor...")
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(f"{SERVER_HTTP}/api/dictate/toggle", params={"session_id": self.active_session_id} if self.active_session_id else {})
                data = r.json()
                self.is_recording = bool(data.get("recording"))
                if data.get("session_id"):
                    self.active_session_id = data["session_id"]
                if data.get("result"):
                    self._apply_process_result(data["result"])

        self._run_bg(_task)

    def _process_dictation_text(self) -> None:
        text = self.dictate_input.text.strip()
        if not text:
            return

        async def _task() -> None:
            self._set_status("Paralel alt-ajanlar ve 0-15 değerlendirme çalışıyor...")
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(
                    f"{SERVER_HTTP}/api/dictate/process",
                    json={
                        "text": text,
                        "session_id": self.active_session_id,
                        "mode": self.mode_spinner.text,
                        "project_path": self.project_input.text.strip() or None,
                    },
                )
                self._apply_process_result(r.json())

        self._run_bg(_task)

    def _send_chat(self) -> None:
        msg = self.chat_input.text.strip()
        if not msg or not self.active_session_id:
            return
        self.chat_input.text = ""
        self.chat_view.text += f"\n[Sen]: {msg}\n"

        async def _task() -> None:
            self._set_status("Chat yanıtı hazırlanıyor...")
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(f"{SERVER_HTTP}/api/sessions/{self.active_session_id}/chat", json={"text": msg})
                data = r.json()
                Clock.schedule_once(lambda *_: self._on_chat_done(data), 0)

        self._run_bg(_task)

    def _on_chat_done(self, data: dict[str, Any]) -> None:
        tools = data.get("tools_used") or []
        badge = f" [Araçlar: {', '.join(tools)}]" if tools else ""
        self.chat_view.text += f"\n[Asistan{badge}]:\n{data.get('reply', '')}\n"
        fo = data.get("final_output") or {}
        if fo.get("content"):
            self.final_output_box.text = fo["content"]
        self._set_status("Güncel çıktı panoya kopyalandı." if data.get("copied_to_clipboard") else "Güncellendi.")

    def _copy_final(self) -> None:
        text = self.final_output_box.text.strip()
        if not text:
            return

        async def _task() -> None:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(f"{SERVER_HTTP}/api/clipboard/copy", json={"text": text})
            self._set_status("Nihai çıktı panoya kopyalandı! (Esc ile gizleyip Ctrl+V yapabilirsiniz)")

        self._run_bg(_task)

    def _apply_process_result(self, res: dict[str, Any]) -> None:
        def _ui() -> None:
            self.active_session_id = res.get("session_id")
            fo = res.get("final_output") or {}
            ev = res.get("evaluation") or {}
            self.final_output_box.text = fo.get("content", "")
            self.score_label.text = f"Puan: {ev.get('total_score', 0)}/15"
            self.chat_view.text += f"\n[Sistem -> {ev.get('tier_label', '')}]:\n{fo.get('content', '')}\n"
            self.agents_box.text = json.dumps(
                {"routing": res.get("routing"), "evaluation": ev},
                indent=2,
                ensure_ascii=False,
            )
            self._set_status("Tamamlandı ve panoya kopyalandı!" if res.get("copied_to_clipboard") else "Tamamlandı.")
            self._refresh_lists()

        Clock.schedule_once(lambda *_: _ui(), 0)

    def _refresh_lists(self) -> None:
        async def _task() -> None:
            async with httpx.AsyncClient(timeout=5.0) as client:
                sessions = (await client.get(f"{SERVER_HTTP}/api/sessions")).json()
                memories = (await client.get(f"{SERVER_HTTP}/api/memories")).json()
                visions = (await client.get(f"{SERVER_HTTP}/api/visions")).json()
            Clock.schedule_once(lambda *_: self._render_lists(sessions, memories, visions), 0)

        self._run_bg(_task)

    def _search_memories(self) -> None:
        q = self.mem_search_input.text.strip()

        async def _task() -> None:
            async with httpx.AsyncClient(timeout=5.0) as client:
                url = f"{SERVER_HTTP}/api/memories/search" if q else f"{SERVER_HTTP}/api/memories"
                memories = (await client.get(url, params={"q": q} if q else {})).json()
                visions = (await client.get(f"{SERVER_HTTP}/api/visions")).json()
            Clock.schedule_once(lambda *_: self._render_mem_vision(memories, visions), 0)

        self._run_bg(_task)

    def _render_lists(self, sessions: list[dict], memories: list[dict], visions: list[dict]) -> None:
        self.sessions_list.clear_widgets()
        for s in sessions[:20]:
            score_txt = f" [{s['latest_score']}/15]" if s.get("latest_score") is not None else ""
            btn = Button(
                text=f"#{s['id']} {s['title']}{score_txt}",
                size_hint_y=None,
                height=dp(32),
                font_size="12sp",
            )
            sid = s["id"]
            btn.bind(on_release=lambda _b, x=sid: self._load_session(x))
            self.sessions_list.add_widget(btn)
        self._render_mem_vision(memories, visions)

    def _render_mem_vision(self, memories: list[dict], visions: list[dict]) -> None:
        lines = ["=== AKTİF VİZYONLAR ==="]
        for v in visions:
            lines.append(f"- [{v['scope']}] {v['title']}: {v['statement']}")
        lines.append("\n=== KAYITLI HAFIZALAR ===")
        for m in memories[:15]:
            lines.append(f"- [{m['domain']}/{m['category']}] {m['title']}: {m['content']}")
        self.memory_vision_view.text = "\n".join(lines)

    def _load_session(self, session_id: int) -> None:
        async def _task() -> None:
            async with httpx.AsyncClient(timeout=5.0) as client:
                detail = (await client.get(f"{SERVER_HTTP}/api/sessions/{session_id}")).json()
            Clock.schedule_once(lambda *_: self._render_loaded_session(detail), 0)

        self._run_bg(_task)

    def _render_loaded_session(self, detail: dict[str, Any]) -> None:
        sess = detail["session"]
        self.active_session_id = sess["id"]
        self.chat_view.text = "\n".join(f"[{m['role']}]: {m['content']}" for m in detail.get("messages", []))
        outputs = detail.get("final_outputs") or []
        if outputs:
            self.final_output_box.text = outputs[0]["content"]
            self.score_label.text = f"Puan: {outputs[0]['score_total']}/15"
        self.agents_box.text = json.dumps(
            {"agent_runs": detail.get("agent_runs", []), "evaluations": detail.get("evaluations", [])},
            indent=2,
            ensure_ascii=False,
        )
        self._set_status(f"Oturum #{sess['id']} yüklendi.")

    # -------------------- WebSocket Live Listener --------------------
    def _run_ws_loop(self) -> None:
        asyncio.run(self._ws_client())

    async def _ws_client(self) -> None:
        while not self._ws_stop.is_set():
            try:
                async with websockets.connect(SERVER_WS) as ws:
                    while not self._ws_stop.is_set():
                        raw = await ws.recv()
                        msg = json.loads(raw)
                        Clock.schedule_once(lambda *_, m=msg: self._handle_ws_event(m), 0)
            except Exception:
                await asyncio.sleep(1.5)

    def _handle_ws_event(self, msg: dict[str, Any]) -> None:
        ev = msg.get("event")
        data = msg.get("data") or {}
        if ev == "stt_status":
            st = data.get("status")
            if st == "recording":
                self.is_recording = True
                self.mic_btn.text = "Durdur (F2)"
                self.mic_btn.background_color = (0.85, 0.22, 0.24, 1)
                self._set_status("Dinleniyor (offline faster-whisper)...")
            elif st == "stopped":
                self.is_recording = False
                self.mic_btn.text = "Mikrofon (F2)"
                self.mic_btn.background_color = (0.18, 0.52, 0.88, 1)
                self._set_status("Dikte durdu, işleniyor...")
        elif ev == "stt_chunk":
            self.dictate_input.text = data.get("full_text", "")
        elif ev == "subagent_done":
            self._set_status(f"Alt-ajan tamamlandı: {data.get('agent_name')} ({data.get('duration_ms')}ms)")
        elif ev == "evaluation_done":
            ev_obj = data.get("evaluation") or {}
            self.score_label.text = f"Puan: {ev_obj.get('total_score', 0)}/15"
        elif ev == "popup_command":
            cmd = data.get("command")
            if cmd == "show":
                self._show_window()
            elif cmd == "hide":
                self._hide_window()
            elif cmd == "toggle":
                if self.visible:
                    self._hide_window()
                else:
                    self._show_window()


if __name__ == "__main__":
    import sys

    DictatePopupApp(start_hidden="--hidden" in sys.argv).run()
