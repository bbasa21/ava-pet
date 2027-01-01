# AVA PET - AVA CHAT
# A standalone chat experience layered onto AvaPetApp without disturbing BLE/game/OTA code.

import json
import threading
import urllib.error
import urllib.request

from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.graphics import Color, RoundedRectangle


CHAT_URL = "https://api.gapgpt.app/v1/chat/completions"
CHAT_HISTORY_LIMIT = 20


class ChatBubble(BoxLayout):
    def __init__(self, role, message, **kwargs):
        super().__init__(
            orientation="vertical",
            size_hint_y=None,
            padding=(dp(12), dp(9)),
            spacing=dp(4),
            **kwargs,
        )
        self.role = role
        self.message_label = Label(
            text=message,
            color=(0.91, 0.95, 1, 1) if role == "assistant" else (1, 1, 1, 1),
            font_size=dp(13),
            halign="left",
            valign="middle",
            size_hint_y=None,
        )
        self.message_label.bind(
            width=lambda label, width: setattr(label, "text_size", (max(1, width), None))
        )
        self.message_label.bind(
            texture_size=lambda label, size: setattr(label, "height", size[1] + dp(3))
        )
        self.add_widget(self.message_label)
        self.bind(minimum_height=self.setter("height"))
        with self.canvas.before:
            Color(*( (0.12, 0.19, 0.29, 1) if role == "assistant" else (0.25, 0.16, 0.43, 1) ))
            self._bubble_bg = RoundedRectangle(radius=[dp(13)])
        self.bind(pos=self._sync_bg, size=self._sync_bg)

    def _sync_bg(self, *_):
        self._bubble_bg.pos = self.pos
        self._bubble_bg.size = self.size


def install_ava_chat(app_class, font_name="Orbitron"):
    original_build = app_class.build
    original_show_home = app_class.show_ava_home
    original_show_settings = app_class.show_settings
    original_scan = app_class.start_automatic_scan

    def build(self):
        root = original_build(self)

        self.home_chat_button = Button(
            text="AVA CHAT",
            font_name=font_name,
            font_size=dp(16),
            size_hint=(None, None),
            size=(dp(210), dp(54)),
            pos_hint={"center_x": 0.5, "center_y": 0.36},
            background_normal="",
            background_down="",
            background_color=(0.08, 0.55, 0.78, 1),
            color=(1, 1, 1, 1),
        )
        self.home_page.add_widget(self.home_chat_button)
        self.home_chat_button.bind(on_release=self.show_ava_chat)

        self.chat_page = BoxLayout(
            orientation="horizontal",
            spacing=dp(1),
            padding=dp(8),
            size_hint=(1, 1),
        )
        with self.chat_page.canvas.before:
            Color(0.025, 0.04, 0.075, 1)
            self._chat_page_bg = RoundedRectangle(radius=[dp(0)])
        self.chat_page.bind(
            pos=lambda *_: self._sync_chat_page_bg(),
            size=lambda *_: self._sync_chat_page_bg(),
        )

        # Compact identity rail.
        rail = BoxLayout(
            orientation="vertical",
            size_hint_x=0.25,
            padding=(dp(9), dp(12)),
            spacing=dp(10),
        )
        with rail.canvas.before:
            Color(0.045, 0.075, 0.13, 1)
            rail_bg = RoundedRectangle(radius=[dp(16)])
        rail.bind(pos=lambda *_: self._sync_widget_bg(rail, rail_bg),
                  size=lambda *_: self._sync_widget_bg(rail, rail_bg))

        brand = Label(
            text="[b]A V A[/b]",
            markup=True,
            font_name=font_name,
            font_size=dp(24),
            color=(0.22, 0.83, 1, 1),
            size_hint_y=None,
            height=dp(42),
        )
        rail.add_widget(brand)
        rail.add_widget(Label(
            text="PERSONAL AI COMPANION",
            font_name=font_name,
            font_size=dp(7),
            color=(0.48, 0.68, 0.82, 1),
            size_hint_y=None,
            height=dp(25),
        ))
        self.chat_connection_label = Label(
            text="● CHAT READY",
            font_name=font_name,
            font_size=dp(9),
            color=(0.22, 0.88, 0.68, 1),
            size_hint_y=None,
            height=dp(30),
        )
        rail.add_widget(self.chat_connection_label)
        rail.add_widget(WidgetSpacer())
        self.chat_new_button = Button(
            text="＋  NEW CHAT",
            font_name=font_name,
            font_size=dp(9),
            size_hint_y=None,
            height=dp(42),
            background_normal="",
            background_color=(0.10, 0.38, 0.55, 1),
        )
        self.chat_new_button.bind(on_release=self.chat_clear)
        rail.add_widget(self.chat_new_button)
        self.chat_back_button = Button(
            text="←  HOME",
            font_name=font_name,
            font_size=dp(9),
            size_hint_y=None,
            height=dp(40),
            background_normal="",
            background_color=(0.12, 0.16, 0.24, 1),
        )
        self.chat_back_button.bind(on_release=self.show_ava_home)
        rail.add_widget(self.chat_back_button)
        self.chat_page.add_widget(rail)

        # Main conversation area.
        main = BoxLayout(
            orientation="vertical",
            spacing=dp(8),
            padding=(dp(10), dp(6)),
            size_hint_x=0.75,
        )
        top = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(38),
            spacing=dp(6),
        )
        title = Label(
            text="AVA CHAT  /  NEURAL LINK",
            font_name=font_name,
            font_size=dp(12),
            color=(0.86, 0.94, 1, 1),
            halign="left",
        )
        top.add_widget(title)
        self.chat_state_label = Label(
            text="● READY",
            font_name=font_name,
            font_size=dp(8),
            color=(0.25, 0.86, 0.72, 1),
            size_hint_x=0.35,
        )
        top.add_widget(self.chat_state_label)
        main.add_widget(top)

        self.chat_scroll = ScrollView(
            do_scroll_x=False,
            do_scroll_y=True,
            bar_width=dp(3),
            scroll_type=["bars", "content"],
        )
        self.chat_messages = GridLayout(
            cols=1,
            spacing=dp(8),
            padding=(dp(4), dp(8)),
            size_hint_y=None,
        )
        self.chat_messages.bind(
            minimum_height=self.chat_messages.setter("height")
        )
        self.chat_scroll.add_widget(self.chat_messages)
        main.add_widget(self.chat_scroll)

        self.chat_key_input = TextInput(
            hint_text="GapGPT API key (kept in memory for this session)",
            password=True,
            multiline=False,
            font_size=dp(10),
            size_hint_y=None,
            height=dp(34),
            background_color=(0.06, 0.10, 0.16, 1),
            foreground_color=(0.85, 0.94, 1, 1),
            hint_text_color=(0.42, 0.56, 0.68, 1),
            cursor_color=(0.2, 0.82, 1, 1),
            padding=(dp(10), dp(8)),
        )
        main.add_widget(self.chat_key_input)

        composer = BoxLayout(
            orientation="horizontal",
            spacing=dp(7),
            size_hint_y=None,
            height=dp(48),
        )
        self.chat_input = TextInput(
            hint_text="Message AVA...",
            multiline=False,
            font_name="Roboto",
            font_size=dp(14),
            size_hint_x=0.78,
            background_color=(0.07, 0.11, 0.18, 1),
            foreground_color=(0.94, 0.97, 1, 1),
            hint_text_color=(0.48, 0.59, 0.70, 1),
            cursor_color=(0.2, 0.82, 1, 1),
            padding=(dp(12), dp(12)),
        )
        self.chat_input.bind(on_text_validate=self.chat_send)
        composer.add_widget(self.chat_input)
        self.chat_send_button = Button(
            text="SEND  ➤",
            font_name=font_name,
            font_size=dp(10),
            size_hint_x=0.22,
            background_normal="",
            background_color=(0.05, 0.55, 0.78, 1),
        )
        self.chat_send_button.bind(on_release=self.chat_send)
        composer.add_widget(self.chat_send_button)
        main.add_widget(composer)
        main.add_widget(Label(
            text="AVA PET  •  PRIVATE COMPANION INTERFACE",
            font_name=font_name,
            font_size=dp(7),
            color=(0.30, 0.46, 0.60, 1),
            size_hint_y=None,
            height=dp(15),
        ))
        self.chat_page.add_widget(main)

        root.add_widget(self.chat_page)
        self.chat_page.opacity = 0
        self.chat_page.disabled = True
        self.chat_history = []
        self.chat_busy = False
        self.chat_request_id = 0
        self.chat_add_message(
            "assistant",
            "Hey! I'm AVA. ✨\nI'm here. What would you like to talk about?"
        )
        return root

    def _sync_chat_page_bg(self):
        self._chat_page_bg.pos = self.chat_page.pos
        self._chat_page_bg.size = self.chat_page.size

    @staticmethod
    def _sync_widget_bg(widget, background):
        background.pos = widget.pos
        background.size = widget.size

    def chat_add_message(self, role, text):
        bubble = ChatBubble(role, str(text))
        row = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(10),
            padding=(dp(3), 0),
        )
        bubble.size_hint_x = 0.82
        if role == "assistant":
            row.add_widget(bubble)
            row.add_widget(WidgetSpacer(size_hint_x=0.18))
        else:
            row.add_widget(WidgetSpacer(size_hint_x=0.18))
            row.add_widget(bubble)
        bubble.bind(minimum_height=lambda inst, value: setattr(row, "height", value + dp(3)))
        self.chat_messages.add_widget(row)
        Clock.schedule_once(lambda *_: setattr(self.chat_scroll, "scroll_y", 0), 0.05)

    def show_ava_chat(self, *_):
        for name in (
            "finding_page", "home_page", "settings_page", "games_page",
            "math_page", "logic_page", "display_page", "network_page",
            "ai_page", "ttt_page",
        ):
            page = getattr(self, name, None)
            if page is not None:
                page.opacity = 0
                page.disabled = True
        self.connect_button.opacity = 0
        self.connect_button.disabled = True
        self.chat_page.opacity = 1
        self.chat_page.disabled = False
        self.root_layout.remove_widget(self.chat_page)
        self.root_layout.add_widget(self.chat_page)
        self.chat_connection_label.text = "● CHAT READY"
        self.chat_input.focus = True
        self.add_log("AVA CHAT PAGE OPENED")

    def chat_clear(self, *_):
        # Invalidate any in-flight response so it cannot leak into the new chat.
        self.chat_request_id += 1
        self.chat_busy = False
        self.chat_send_button.disabled = False
        self.chat_send_button.text = "SEND  ➤"
        self.chat_state_label.text = "● READY"
        self.chat_connection_label.text = "● CHAT READY"
        self.chat_history = []
        self.chat_messages.clear_widgets()
        self.chat_add_message(
            "assistant",
            "New conversation started. I'm listening. ✨"
        )
        self.add_log("AVA CHAT HISTORY CLEARED")

    def chat_send(self, *_):
        if self.chat_busy:
            return
        question = self.chat_input.text.strip()
        api_key = self.chat_key_input.text.strip()
        if not question:
            return
        if not api_key:
            self.chat_state_label.text = "ADD API KEY"
            self.chat_connection_label.text = "● KEY REQUIRED"
            self.chat_add_message(
                "assistant",
                "To start our conversation, enter your GapGPT API key in the secure session field above."
            )
            return

        self.chat_input.text = ""
        self.chat_add_message("user", question)
        self.chat_history.append({"role": "user", "content": question})
        self.chat_history = self.chat_history[-CHAT_HISTORY_LIMIT:]
        self.chat_request_id += 1
        request_id = self.chat_request_id
        self.chat_busy = True
        self.chat_send_button.disabled = True
        self.chat_state_label.text = "◌ THINKING..."
        self.chat_connection_label.text = "● THINKING"
        self.chat_send_button.text = "..."
        thread = threading.Thread(
            target=self._chat_request_worker,
            args=(api_key, list(self.chat_history), request_id),
            daemon=True,
        )
        thread.start()

    def _chat_request_worker(self, api_key, history, request_id):
        try:
            payload = {
                "model": "gpt-4o",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are AVA, a warm, curious, playful desktop companion robot. "
                            "Speak naturally and warmly. Keep replies concise but meaningful. "
                            "The user may speak Persian or English; reply in the same language. "
                            "You are the companion app for a physical ESP32 robot named AVA. "
                            "Never claim to have performed physical actions unless confirmed."
                        ),
                    },
                    *history,
                ],
            }
            request = urllib.request.Request(
                CHAT_URL,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + api_key,
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=45) as response:
                data = json.loads(response.read().decode("utf-8"))
            choices = data.get("choices") or []
            answer = str(
                (choices[0].get("message") or {}).get("content", "")
            ).strip() if choices else ""
            if not answer:
                raise RuntimeError("GapGPT returned an empty response.")
            Clock.schedule_once(
                lambda *_: self._chat_request_finished(answer, request_id),
                0,
            )
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            error = f"GapGPT HTTP {exc.code}: {detail[:180]}"
            Clock.schedule_once(
                lambda *_: self._chat_request_failed(error, request_id),
                0,
            )
        except Exception as exc:
            error = f"Connection error: {exc}"
            Clock.schedule_once(
                lambda *_: self._chat_request_failed(error, request_id),
                0,
            )

    def _chat_request_finished(self, answer, request_id):
        if request_id != self.chat_request_id:
            return
        self.chat_history.append({"role": "assistant", "content": answer})
        self.chat_history = self.chat_history[-CHAT_HISTORY_LIMIT:]
        self.chat_add_message("assistant", answer)
        self.chat_busy = False
        self.chat_send_button.disabled = False
        self.chat_send_button.text = "SEND  ➤"
        self.chat_state_label.text = "● RESPONSE READY"
        self.chat_connection_label.text = "● AVA ONLINE"
        self.add_log("AVA CHAT RESPONSE RECEIVED")

    def _chat_request_failed(self, error, request_id):
        if request_id != self.chat_request_id:
            return
        self.chat_add_message("assistant", "I couldn't reach my AI service.\n" + error)
        if self.chat_history and self.chat_history[-1].get("role") == "user":
            self.chat_history.pop()
        self.chat_busy = False
        self.chat_send_button.disabled = False
        self.chat_send_button.text = "SEND  ➤"
        self.chat_state_label.text = "● CONNECTION ERROR"
        self.chat_connection_label.text = "● RETRY AVAILABLE"
        self.add_log("AVA CHAT ERROR | " + error)

    def show_ava_home(self, *_):
        if hasattr(self, "chat_page"):
            self.chat_page.opacity = 0
            self.chat_page.disabled = True
        return original_show_home(self, *_)

    def show_settings(self, *_):
        if hasattr(self, "chat_page"):
            self.chat_page.opacity = 0
            self.chat_page.disabled = True
        return original_show_settings(self, *_)

    def start_automatic_scan(self, *args):
        if hasattr(self, "chat_page"):
            self.chat_page.opacity = 0
            self.chat_page.disabled = True
        return original_scan(self, *args)

    app_class.build = build
    app_class.show_ava_chat = show_ava_chat
    app_class.chat_add_message = chat_add_message
    app_class.chat_clear = chat_clear
    app_class.chat_send = chat_send
    app_class._chat_request_worker = _chat_request_worker
    app_class._chat_request_finished = _chat_request_finished
    app_class._chat_request_failed = _chat_request_failed
    app_class._sync_chat_page_bg = _sync_chat_page_bg
    app_class._sync_widget_bg = _sync_widget_bg
    app_class.show_ava_home = show_ava_home
    app_class.show_settings = show_settings
    app_class.start_automatic_scan = start_automatic_scan


class WidgetSpacer(BoxLayout):
    def __init__(self, **kwargs):
        kwargs.setdefault("size_hint_x", 1)
        super().__init__(**kwargs)
