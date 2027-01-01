import base64
import os
import json
import threading
import urllib.request
import urllib.error
from datetime import datetime
from collections import deque

from ava_startup_diag import log as startup_log, log_exception as startup_log_exception

startup_log("MAIN.PY IMPORT PHASE: entering Kivy imports.")

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.slider import Slider
from kivy.uix.textinput import TextInput
from kivy.uix.image import Image
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.scrollview import ScrollView
from kivy.core.window import Window
from jnius import autoclass, PythonJavaClass, java_method

from ava_games import AVAILABLE_GAMES, game_load_command
from snake_ladder import build_snake_ladder_page, SnakeLadderGame
from ava_tictactoe import install_tictactoe
from ava_chat import install_ava_chat
from ava_ota import AvaOTA
from ava_ai_providers import check_available_providers, ask_provider


# ============================================================
# AVA PET
# COMPLETE MAIN.PY
# ============================================================

AVA_NAME = "AVA"

SERVICE_UUID = "7b7a0001-6a76-4156-9a76-415641000001"
COMMAND_UUID = "7b7a0002-6a76-4156-9a76-415641000001"
EVENT_UUID = "7b7a0003-6a76-4156-9a76-415641000001"
STATE_UUID = "7b7a0004-6a76-4156-9a76-415641000001"
DATA_UUID = "7b7a0005-6a76-4156-9a76-415641000001"

CCCD_UUID = "00002902-0000-1000-8000-00805f9b34fb"

GATT_SUCCESS = 0

STATE_DISCONNECTED = 0
STATE_CONNECTED = 2

WRITE_TYPE_NO_RESPONSE = 1
WRITE_TYPE_DEFAULT = 2

TIME_REQUEST = "TIME_REQUEST"
TIME_RESPONSE = "TIME_RESPONSE"


# ============================================================
# FILES / FONT
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

FONT_PATH = os.path.join(
    BASE_DIR,
    "fonts",
    "Orbitron Bold.ttf",
)

if os.path.exists(FONT_PATH):
    LabelBase.register(
        name="Orbitron",
        fn_regular=FONT_PATH,
    )

FONT_NAME = (
    "Orbitron"
    if os.path.exists(FONT_PATH)
    else "Roboto"
)

BACKGROUND_PATH = os.path.join(
    BASE_DIR,
    "IMG_20260902_023056_844.jpg",
)


# ============================================================
# ANDROID BLE
# ============================================================

class AndroidBLE:

    def __init__(self, logger):

        self.logger = logger

        self.context = None
        self.adapter = None

        self.sdk = 30

        self.scan_callback = None
        self.scanning = False

        self.found_device = None
        self.found_address = None
        self.found_name = None

        self.gatt = None
        self.gatt_callback = None

        self.service = None

        self.command_characteristic = None
        self.event_characteristic = None
        self.state_characteristic = None
        self.data_characteristic = None

        self.event_descriptor = None
        self.data_descriptor = None

        self.connected = False
        self.connecting = False
        self.ready = False

        self.notifications_enabled = False

        self.command_queue = deque()
        self.data_queue = deque()

        self.command_write_busy = False
        self.data_write_busy = False
        self.descriptor_write_busy = False

        self._initialize_android()

        Clock.schedule_interval(
            self._poll_java_events,
            0.05,
        )

    # --------------------------------------------------------
    # LOG
    # --------------------------------------------------------

    def log(self, message):

        try:
            Clock.schedule_once(
                lambda *_: self.logger(str(message))
            )
        except Exception:
            pass

    # --------------------------------------------------------
    # ANDROID INITIALIZATION
    # --------------------------------------------------------

    def _initialize_android(self):

        try:

            Activity = autoclass(
                "org.kivy.android.PythonActivity"
            )

            Version = autoclass(
                "android.os.Build$VERSION"
            )

            BluetoothAdapter = autoclass(
                "android.bluetooth.BluetoothAdapter"
            )

            self.context = Activity.mActivity

            self.sdk = int(
                Version.SDK_INT
            )

            self.adapter = (
                BluetoothAdapter.getDefaultAdapter()
            )

            if self.adapter is None:

                self.log(
                    "ERROR: BLUETOOTH ADAPTER UNAVAILABLE."
                )

                return

            self.log(
                "ANDROID NATIVE BLE INITIALIZED."
            )

            self.log(
                f"ANDROID API LEVEL: {self.sdk}"
            )

        except Exception as exc:

            self.log(
                f"ANDROID INIT ERROR: {exc}"
            )

    # --------------------------------------------------------
    # SDK
    # --------------------------------------------------------

    def android_sdk(self):

        return self.sdk

    # --------------------------------------------------------
    # SCAN CALLBACK
    # --------------------------------------------------------

    def _create_scan_callback(self):

        outer = self

        class ScanCallback(PythonJavaClass):

            __javainterfaces__ = [
                "android/bluetooth/BluetoothAdapter$LeScanCallback"
            ]

            @java_method(
                "(Landroid/bluetooth/BluetoothDevice;I[B)V"
            )
            def onLeScan(
                self,
                device,
                rssi,
                scanRecord,
            ):

                try:

                    if device is None:
                        return

                    try:
                        name = device.getName()
                    except Exception:
                        name = None

                    if (
                        name is None
                        or AVA_NAME not in str(name).upper()
                    ):
                        return

                    try:
                        address = str(
                            device.getAddress()
                        )
                    except Exception:
                        address = "UNKNOWN"

                    outer.found_device = device
                    outer.found_name = str(name)
                    outer.found_address = address

                    outer.scanning = False

                    outer.log(
                        f"AVA FOUND | name={name} | "
                        f"address={address} | rssi={rssi}"
                    )

                    try:

                        outer.adapter.stopLeScan(
                            outer.scan_callback
                        )

                    except Exception:
                        pass

                except Exception as exc:

                    outer.log(
                        f"SCAN CALLBACK ERROR: {exc}"
                    )

        self.scan_callback = ScanCallback()

    # --------------------------------------------------------
    # SCAN
    # --------------------------------------------------------

    def scan(self):

        if self.adapter is None:

            self.log(
                "SCAN ERROR: BLUETOOTH UNAVAILABLE."
            )

            return

        if self.scanning:

            self.log(
                "SCAN: ALREADY SCANNING."
            )

            return

        try:

            if not self.adapter.isEnabled():

                self.log(
                    "SCAN ERROR: BLUETOOTH IS OFF."
                )

                return

        except Exception as exc:

            self.log(
                f"SCAN ERROR: BLUETOOTH STATE CHECK FAILED: {exc}"
            )

            return

        if self.gatt is not None:
            self._close_gatt()

        self.found_device = None
        self.found_address = None
        self.found_name = None

        self.connected = False
        self.connecting = False
        self.ready = False

        self.notifications_enabled = False

        self.command_queue.clear()
        self.data_queue.clear()

        self.command_write_busy = False
        self.data_write_busy = False
        self.descriptor_write_busy = False

        self._create_scan_callback()

        try:

            self.log(
                "SCANNING FOR AVA..."
            )

            result = (
                self.adapter.startLeScan(
                    self.scan_callback
                )
            )

            if not result:

                self.log(
                    "SCAN ERROR: startLeScan() FAILED."
                )

                return

            self.scanning = True

            Clock.schedule_once(
                self.stop_scan,
                10,
            )

        except Exception as exc:

            self.scanning = False

            self.log(
                f"SCAN ERROR: {exc}"
            )

    # --------------------------------------------------------
    # STOP SCAN
    # --------------------------------------------------------

    def stop_scan(self, *_):

        if not self.scanning:
            return

        try:

            self.adapter.stopLeScan(
                self.scan_callback
            )

        except Exception:
            pass

        self.scanning = False

        if self.found_device is None:

            self.log(
                "SCAN FINISHED: AVA NOT FOUND."
            )

        else:

            self.log(
                f"SCAN FINISHED: AVA FOUND | "
                f"{self.found_address}"
            )

    # --------------------------------------------------------
    # HAS AVA
    # --------------------------------------------------------

    def has_ava(self):

        return self.found_device is not None

    # --------------------------------------------------------
    # JAVA GATT CALLBACK
    # --------------------------------------------------------

    def _create_java_gatt_callback(self):

        try:

            Callback = autoclass(
                "org.ava.avapet.AvaGattCallback"
            )

            self.gatt_callback = Callback()

            self.log(
                "JAVA GATT CALLBACK BRIDGE INITIALIZED."
            )

            return True

        except Exception as exc:

            self.log(
                f"JAVA GATT CALLBACK INIT ERROR: {exc}"
            )

            return False

    # --------------------------------------------------------
    # CONNECT
    # --------------------------------------------------------

    def connect(self):

        if self.found_device is None:

            self.log(
                "CONNECT ERROR: SCAN FOR AVA FIRST."
            )

            return False

        if self.connected:

            self.log(
                "CONNECT: AVA ALREADY CONNECTED."
            )

            return True

        if self.connecting:

            self.log(
                "CONNECT: ALREADY IN PROGRESS."
            )

            return False

        if self.gatt is not None:
            self._close_gatt()

        if not self._create_java_gatt_callback():
            return False

        try:

            BluetoothDevice = autoclass(
                "android.bluetooth.BluetoothDevice"
            )

            self.connecting = True
            self.ready = False
            self.notifications_enabled = False

            self.command_write_busy = False
            self.data_write_busy = False
            self.descriptor_write_busy = False

            self.log(
                f"GATT CONNECTION REQUESTED | "
                f"{self.found_name or AVA_NAME} | "
                f"{self.found_address}"
            )

            self.gatt = (
                self.found_device.connectGatt(
                    self.context,
                    False,
                    self.gatt_callback,
                    BluetoothDevice.TRANSPORT_LE,
                )
            )

            if self.gatt is None:

                self.connecting = False

                self.log(
                    "CONNECT ERROR: "
                    "connectGatt() RETURNED NULL."
                )

                return False

            self.log(
                "GATT CONNECT REQUEST ACCEPTED | TRANSPORT_LE."
            )

            return True

        except Exception as exc:

            self.connecting = False

            self.log(
                f"CONNECT ERROR: {exc}"
            )

            return False

    # --------------------------------------------------------
    # JAVA EVENT POLLER
    # --------------------------------------------------------

    def _poll_java_events(self, *_):

        if self.gatt_callback is None:
            return

        try:

            for event in (
                self.gatt_callback.drainEvents()
            ):

                self._handle_java_event(
                    str(event)
                )

        except Exception as exc:

            self.log(
                f"JAVA GATT EVENT POLL ERROR: {exc}"
            )

    # --------------------------------------------------------
    # HANDLE JAVA EVENT
    # --------------------------------------------------------

    def _handle_java_event(self, event):

        parts = event.split("|", 2)

        kind = (
            parts[0]
            if parts
            else ""
        )

        # ----------------------------------------------------
        # RETRY
        # ----------------------------------------------------

        if kind == "RETRY":

            status = (
                int(parts[1])
                if len(parts) > 1
                else -1
            )

            attempt = (
                int(parts[2])
                if len(parts) > 2
                else -1
            )

            self.connecting = True
            self.connected = False
            self.ready = False
            self.notifications_enabled = False

            self.log(
                f"GATT RETRY REQUESTED | "
                f"status={status} | "
                f"attempt={attempt}"
            )

            return

        # ----------------------------------------------------
        # STATE
        # ----------------------------------------------------

        if kind == "STATE":

            status = (
                int(parts[1])
                if len(parts) > 1
                else -1
            )

            state = (
                int(parts[2])
                if len(parts) > 2
                else -1
            )

            self.log(
                f"GATT STATE CHANGE | "
                f"status={status} | "
                f"state={state}"
            )

            if state == STATE_CONNECTED:

                try:

                    self.gatt = (
                        self.gatt_callback.getGatt()
                    )

                except Exception:
                    pass

                self.connected = True
                self.connecting = False
                self.ready = False
                self.notifications_enabled = False

                self.log(
                    "GATT CONNECTED"
                )

                try:

                    if self.gatt.discoverServices():

                        self.log(
                            "SERVICE DISCOVERY STARTED."
                        )

                    else:

                        self.log(
                            "SERVICE DISCOVERY REQUEST FAILED."
                        )

                except Exception as exc:

                    self.log(
                        f"SERVICE DISCOVERY ERROR: {exc}"
                    )

            elif state == STATE_DISCONNECTED:

                self.connected = False
                self.connecting = False
                self.ready = False
                self.notifications_enabled = False

                self.command_write_busy = False
                self.data_write_busy = False
                self.descriptor_write_busy = False

                self.service = None

                self.command_characteristic = None
                self.event_characteristic = None
                self.state_characteristic = None
                self.data_characteristic = None

                self.event_descriptor = None
                self.data_descriptor = None

                self.command_queue.clear()
                self.data_queue.clear()

                self.log(
                    f"GATT DISCONNECTED | status={status}"
                )

                if status != GATT_SUCCESS:

                    self.log(
                        f"GATT DISCONNECT ERROR CODE: {status}"
                    )

                try:

                    if self.gatt is not None:
                        self.gatt.close()

                except Exception:
                    pass

                self.gatt = None

            return

        # ----------------------------------------------------
        # SERVICES
        # ----------------------------------------------------

        if kind == "SERVICES":

            status = (
                int(parts[1])
                if len(parts) > 1
                else -1
            )

            self.log(
                f"SERVICE DISCOVERY RESULT | status={status}"
            )

            if (
                status != GATT_SUCCESS
                or self.gatt is None
            ):

                self.log(
                    "SERVICE DISCOVERY FAILED."
                )

                return

            try:

                UUID = autoclass(
                    "java.util.UUID"
                )

                self.service = (
                    self.gatt.getService(
                        UUID.fromString(
                            SERVICE_UUID
                        )
                    )
                )

                if self.service is None:

                    self.log(
                        "ERROR: AVA SERVICE NOT FOUND."
                    )

                    return

                self.log(
                    "AVA SERVICE FOUND."
                )

                self.command_characteristic = (
                    self.service.getCharacteristic(
                        UUID.fromString(
                            COMMAND_UUID
                        )
                    )
                )

                self.event_characteristic = (
                    self.service.getCharacteristic(
                        UUID.fromString(
                            EVENT_UUID
                        )
                    )
                )

                self.state_characteristic = (
                    self.service.getCharacteristic(
                        UUID.fromString(
                            STATE_UUID
                        )
                    )
                )

                self.data_characteristic = (
                    self.service.getCharacteristic(
                        UUID.fromString(
                            DATA_UUID
                        )
                    )
                )

                if self.command_characteristic is None:

                    self.log(
                        "ERROR: COMMAND CHARACTERISTIC NOT FOUND."
                    )

                    return

                if self.event_characteristic is None:

                    self.log(
                        "ERROR: EVENT CHARACTERISTIC NOT FOUND."
                    )

                    return

                if self.data_characteristic is None:

                    self.log(
                        "ERROR: DATA CHARACTERISTIC NOT FOUND."
                    )

                    return

                self.log(
                    "COMMAND CHARACTERISTIC FOUND."
                )

                self.log(
                    "EVENT CHARACTERISTIC FOUND."
                )

                if self.state_characteristic is not None:

                    self.log(
                        "STATE CHARACTERISTIC FOUND."
                    )

                self.log(
                    "DATA CHARACTERISTIC FOUND."
                )

                self.enable_notifications()

            except Exception as exc:

                self.log(
                    f"SERVICE DISCOVERY CALLBACK ERROR: {exc}"
                )

            return

        # ----------------------------------------------------
        # CHANGED
        # ----------------------------------------------------

        if kind == "CHANGED":

            uuid = (
                parts[1]
                if len(parts) > 1
                else "UNKNOWN"
            )

            encoded = (
                parts[2]
                if len(parts) > 2
                else ""
            )

            try:

                text = (
                    base64.b64decode(
                        encoded
                    ).decode(
                        "utf-8",
                        errors="replace",
                    )
                    if encoded
                    else ""
                )

            except Exception:

                text = "<binary>"

            self.log(
                f"EVENT <- {uuid} | {text}"
            )

            if uuid.lower() == DATA_UUID.lower() and text.startswith("AI_REQUEST|"):
                question = text.split("|", 1)[1].strip()
                if question:
                    self.log(f"[AI] AVA AI REQUEST | {question}")
                return

            if (
                uuid.lower()
                == EVENT_UUID.lower()
                and
                text.strip().upper()
                == TIME_REQUEST
            ):

                self.log(
                    "[CLOCK] AVA REQUESTED CURRENT TIME."
                )

                Clock.schedule_once(
                    lambda *_:
                    self.send_current_time_to_ava(),
                    0.05,
                )

            elif (
                uuid.lower()
                == DATA_UUID.lower()
            ):

                Clock.schedule_once(
                    lambda *_:
                    App.get_running_app().handle_game_data(text),
                    0,
                )

            return

        # ----------------------------------------------------
        # WRITE
        # ----------------------------------------------------

        if kind == "WRITE":

            uuid = (
                parts[1]
                if len(parts) > 1
                else "UNKNOWN"
            )

            status = (
                int(parts[2])
                if len(parts) > 2
                else -1
            )

            if (
                uuid.lower()
                == COMMAND_UUID.lower()
            ):

                self.command_write_busy = False

                if status == GATT_SUCCESS:

                    self.log(
                        f"COMMAND WRITE OK | {uuid}"
                    )

                else:

                    self.log(
                        f"COMMAND WRITE FAILED | "
                        f"{uuid} | status={status}"
                    )

                self._process_command_queue()

            elif (
                uuid.lower()
                == DATA_UUID.lower()
            ):

                self.data_write_busy = False

                if status == GATT_SUCCESS:

                    self.log(
                        f"DATA WRITE OK | {uuid}"
                    )

                else:

                    self.log(
                        f"DATA WRITE FAILED | "
                        f"{uuid} | status={status}"
                    )

                self._process_data_queue()

            else:

                self.log(
                    f"WRITE EVENT UNKNOWN UUID | "
                    f"{uuid} | status={status}"
                )

            return

        # ----------------------------------------------------
        # DESCRIPTOR
        # ----------------------------------------------------

        if kind == "DESCRIPTOR":

            uuid = (
                parts[1]
                if len(parts) > 1
                else "UNKNOWN"
            )

            status = (
                int(parts[2])
                if len(parts) > 2
                else -1
            )

            self.descriptor_write_busy = False

            if status == GATT_SUCCESS:

                self.log(
                    f"CCCD WRITE OK | {uuid}"
                )

                if uuid.lower() == EVENT_UUID.lower():

                    self.log(
                        "EVENT NOTIFICATIONS ENABLED."
                    )

                    if not self._enable_data_notifications():

                        self.notifications_enabled = False
                        self.ready = False

                    return

                if uuid.lower() == DATA_UUID.lower():

                    self.notifications_enabled = True
                    self.ready = True

                    self.log(
                        "DATA NOTIFICATIONS ENABLED."
                    )

                    self.log(
                        "AVA READY."
                    )

                    self._process_command_queue()
                    self._process_data_queue()

                    return

                self.log(
                    f"UNKNOWN CCCD UUID: {uuid}"
                )

            else:

                self.notifications_enabled = False
                self.ready = False

                self.log(
                    f"CCCD WRITE FAILED | "
                    f"{uuid} | status={status}"
                )

            return

        self.log(
            f"JAVA GATT EVENT UNKNOWN: {event}"
        )

    # --------------------------------------------------------
    # SEND TIME
    # --------------------------------------------------------

    def send_current_time_to_ava(self):

        if not self.connected:

            self.log(
                "[CLOCK] CANNOT SEND TIME: AVA NOT CONNECTED."
            )

            return False

        if not self.ready:

            self.log(
                "[CLOCK] CANNOT SEND TIME: "
                "AVA GATT NOT READY."
            )

            return False

        try:

            now = datetime.now()

            time_text = now.strftime(
                "%H:%M:%S"
            )

            date_text = now.strftime(
                "%Y-%m-%d"
            )

            command = (
                f"{TIME_RESPONSE}|"
                f"{time_text}|"
                f"{date_text}"
            )

            self.log(
                f"[CLOCK] PHONE TIME: {time_text}"
            )

            self.log(
                f"[CLOCK] PHONE DATE: {date_text}"
            )

            self.log(
                f"[CLOCK] DATA RESPONSE -> {command}"
            )

            return self.write_data(command)

        except Exception as exc:

            self.log(
                f"[CLOCK] TIME RESPONSE ERROR: {exc}"
            )

            return False

    # --------------------------------------------------------
    # ENABLE NOTIFICATIONS
    # --------------------------------------------------------

    def enable_notifications(self):

        if (
            self.gatt is None
            or self.event_characteristic is None
            or self.data_characteristic is None
        ):

            self.log(
                "NOTIFY ERROR: GATT/EVENT/DATA UNAVAILABLE."
            )

            return False

        try:

            if not self.gatt.setCharacteristicNotification(
                self.event_characteristic,
                True,
            ):

                self.log(
                    "NOTIFY ERROR: EVENT setCharacteristicNotification() FAILED."
                )

                return False

            UUID = autoclass(
                "java.util.UUID"
            )

            Descriptor = autoclass(
                "android.bluetooth.BluetoothGattDescriptor"
            )

            event_descriptor = (
                self.event_characteristic.getDescriptor(
                    UUID.fromString(
                        CCCD_UUID
                    )
                )
            )

            if event_descriptor is None:

                self.log(
                    "NOTIFY ERROR: EVENT CCCD NOT FOUND."
                )

                return False

            self.event_descriptor = event_descriptor

            event_descriptor.setValue(
                Descriptor.ENABLE_NOTIFICATION_VALUE
            )

            self.descriptor_write_busy = True

            if not self.gatt.writeDescriptor(
                event_descriptor
            ):

                self.descriptor_write_busy = False

                self.log(
                    "NOTIFY ERROR: EVENT CCCD writeDescriptor() FAILED."
                )

                return False

            self.log(
                "EVENT CCCD WRITE REQUESTED."
            )

            return True

        except Exception as exc:

            self.descriptor_write_busy = False

            self.log(
                f"NOTIFICATION ERROR: {exc}"
            )

            return False

    # --------------------------------------------------------
    # ENABLE DATA NOTIFICATIONS
    # --------------------------------------------------------

    def _enable_data_notifications(self):

        if (
            self.gatt is None
            or self.data_characteristic is None
        ):

            self.log(
                "NOTIFY ERROR: GATT/DATA UNAVAILABLE."
            )

            return False

        try:

            if not self.gatt.setCharacteristicNotification(
                self.data_characteristic,
                True,
            ):

                self.log(
                    "NOTIFY ERROR: DATA setCharacteristicNotification() FAILED."
                )

                return False

            UUID = autoclass(
                "java.util.UUID"
            )

            Descriptor = autoclass(
                "android.bluetooth.BluetoothGattDescriptor"
            )

            descriptor = (
                self.data_characteristic.getDescriptor(
                    UUID.fromString(
                        CCCD_UUID
                    )
                )
            )

            if descriptor is None:

                self.log(
                    "NOTIFY ERROR: DATA CCCD NOT FOUND."
                )

                return False

            self.data_descriptor = descriptor

            descriptor.setValue(
                Descriptor.ENABLE_NOTIFICATION_VALUE
            )

            self.descriptor_write_busy = True

            if not self.gatt.writeDescriptor(
                descriptor
            ):

                self.descriptor_write_busy = False

                self.log(
                    "NOTIFY ERROR: DATA CCCD writeDescriptor() FAILED."
                )

                return False

            self.log(
                "DATA CCCD WRITE REQUESTED."
            )

            return True

        except Exception as exc:

            self.descriptor_write_busy = False

            self.log(
                f"DATA NOTIFICATION ERROR: {exc}"
            )

            return False

    # --------------------------------------------------------
    # WRITE COMMAND
    # --------------------------------------------------------

    def write_command(self, command):

        if not self.connected:

            self.log(
                "COMMAND ERROR: "
                "AVA NOT GATT CONNECTED."
            )

            return False

        if not self.ready:

            self.log(
                "COMMAND ERROR: "
                "AVA GATT NOT READY."
            )

            return False

        command = str(command).strip()

        if not command:
            return False

        self.command_queue.append(
            command
        )

        self._process_command_queue()

        return True

    # --------------------------------------------------------
    # PROCESS COMMAND QUEUE
    # --------------------------------------------------------

    # --------------------------------------------------------
    # PROCESS COMMAND QUEUE
    # --------------------------------------------------------

    def _process_command_queue(self):

        if (
            self.command_write_busy
            or not self.connected
            or not self.ready
        ):

            return

        if (
            self.gatt is None
            or self.command_characteristic is None
            or not self.command_queue
        ):

            return

        command = (
            self.command_queue.popleft()
        )

        try:

            payload = command.encode("utf-8")

            self.log(
                f"BLE DEBUG PREP | "
                f"TEXT={command!r} | "
                f"LEN={len(payload)} | "
                f"HEX={payload.hex()}"
            )

            self.command_characteristic.setValue(
                payload
            )

            try:

                stored = (
                    self.command_characteristic.getValue()
                )

                stored_bytes = bytes(
                    stored
                )

                self.log(
                    f"BLE DEBUG STORED | "
                    f"LEN={len(stored_bytes)} | "
                    f"HEX={stored_bytes.hex()}"
                )

            except Exception as exc:

                self.log(
                    f"BLE DEBUG STORED ERROR: {exc}"
                )

            Characteristic = autoclass(
                "android.bluetooth.BluetoothGattCharacteristic"
            )

            props = int(
                self.command_characteristic.getProperties()
            )

            if (
                props
                & int(
                    Characteristic.PROPERTY_WRITE_NO_RESPONSE
                )
            ):

                self.command_characteristic.setWriteType(
                    WRITE_TYPE_NO_RESPONSE
                )

                name = "WRITE_NO_RESPONSE"

            else:

                self.command_characteristic.setWriteType(
                    WRITE_TYPE_DEFAULT
                )

                name = "WRITE"

            self.command_write_busy = True

            if not self.gatt.writeCharacteristic(
                self.command_characteristic
            ):

                self.command_write_busy = False

                self.log(
                    f"COMMAND WRITE REQUEST FAILED | "
                    f"{command} | {name}"
                )

                Clock.schedule_once(
                    lambda *_:
                    self._process_command_queue(),
                    0.05,
                )

                return

            self.log(
                f"COMMAND -> {command} | {name}"
            )

            if name == "WRITE_NO_RESPONSE":

                Clock.schedule_once(
                    self._release_no_response_command,
                    0.08,
                )

        except Exception as exc:

            self.command_write_busy = False

            self.log(
                f"COMMAND WRITE ERROR: {exc}"
            )

            Clock.schedule_once(
                lambda *_:
                self._process_command_queue(),
                0.05,
            )
           
    # --------------------------------------------------------
    # RELEASE COMMAND
    # --------------------------------------------------------

    def _release_no_response_command(self, *_):

        if self.command_write_busy:

            self.command_write_busy = False

            self._process_command_queue()

    # --------------------------------------------------------
    # WRITE DATA
    # --------------------------------------------------------

    def write_data(self, data):

        if not self.connected:

            self.log(
                "DATA ERROR: AVA NOT GATT CONNECTED."
            )

            return False

        if not self.ready:

            self.log(
                "DATA ERROR: AVA GATT NOT READY."
            )

            return False

        data = str(data).strip()

        if not data:
            return False

        if self.data_characteristic is None:

            self.log(
                "DATA ERROR: "
                "DATA CHARACTERISTIC UNAVAILABLE."
            )

            return False

        self.data_queue.append(
            data
        )

        self._process_data_queue()

        return True

    # --------------------------------------------------------
    # PROCESS DATA QUEUE
    # --------------------------------------------------------

    def _process_data_queue(self):

        if (
            self.data_write_busy
            or not self.connected
            or not self.ready
        ):

            return

        if (
            self.gatt is None
            or self.data_characteristic is None
            or not self.data_queue
        ):

            return

        data = (
            self.data_queue.popleft()
        )

        try:

            self.data_characteristic.setValue(
                data.encode("utf-8")
            )

            Characteristic = autoclass(
                "android.bluetooth.BluetoothGattCharacteristic"
            )

            props = int(
                self.data_characteristic.getProperties()
            )

            if (
                props
                & int(
                    Characteristic.PROPERTY_WRITE_NO_RESPONSE
                )
            ):

                self.data_characteristic.setWriteType(
                    WRITE_TYPE_NO_RESPONSE
                )

                name = "WRITE_NO_RESPONSE"

            else:

                self.data_characteristic.setWriteType(
                    WRITE_TYPE_DEFAULT
                )

                name = "WRITE"

            self.data_write_busy = True

            if not self.gatt.writeCharacteristic(
                self.data_characteristic
            ):

                self.data_write_busy = False

                self.log(
                    f"DATA WRITE REQUEST FAILED | "
                    f"{data} | {name}"
                )

                Clock.schedule_once(
                    lambda *_:
                    self._process_data_queue(),
                    0.05,
                )

                return

            self.log(
                f"DATA -> {data} | {name}"
            )

            if name == "WRITE_NO_RESPONSE":

                Clock.schedule_once(
                    self._release_no_response_data,
                    0.08,
                )

        except Exception as exc:

            self.data_write_busy = False

            self.log(
                f"DATA WRITE ERROR: {exc}"
            )

            Clock.schedule_once(
                lambda *_:
                self._process_data_queue(),
                0.05,
            )

    # --------------------------------------------------------
    # RELEASE DATA
    # --------------------------------------------------------

    def _release_no_response_data(self, *_):

        if self.data_write_busy:

            self.data_write_busy = False

            self._process_data_queue()

    # --------------------------------------------------------
    # CLOSE GATT
    # --------------------------------------------------------

    def _close_gatt(self):

        old = self.gatt

        self.connected = False
        self.connecting = False
        self.ready = False
        self.notifications_enabled = False

        self.command_write_busy = False
        self.data_write_busy = False
        self.descriptor_write_busy = False

        self.service = None

        self.command_characteristic = None
        self.event_characteristic = None
        self.state_characteristic = None
        self.data_characteristic = None

        self.event_descriptor = None
        self.data_descriptor = None

        self.command_queue.clear()
        self.data_queue.clear()

        self.gatt = None

        try:

            if old is not None:
                old.disconnect()

        except Exception:
            pass

        try:

            if old is not None:
                old.close()

        except Exception:
            pass

    # --------------------------------------------------------
    # DISCONNECT
    # --------------------------------------------------------

    def disconnect(self):

        if self.gatt is None:

            self.log(
                "DISCONNECT: NO ACTIVE GATT SESSION."
            )

            return

        self.log(
            "GATT DISCONNECT REQUESTED."
        )

        self._close_gatt()


# ============================================================
# AVA PET APP
# ============================================================

class AvaPetApp(App):

    def _window_game_touch_down(self, window, touch):
        if self.games_page.disabled or self.games_page.opacity <= 0:
            return False

        if self._game_touch_lock:
            return False

        for game_id, button in self.game_buttons.items():
            if button.disabled:
                continue

            # تبدیل مختصات لمس پنجره به مختصات خود Button
            local_pos = button.to_widget(*touch.pos)

            if button.collide_point(*local_pos):
                self._game_touch_lock = True

                self.add_log(f"GAME TOUCH WINDOW | {game_id}")
                self.game_button_pressed(game_id)

                Clock.schedule_once(
                    self._release_game_touch_lock,
                    0.25,
                )

                return True

        return False
    # ========================================================
    # BUILD
    # ========================================================

    def build(self):

        startup_log("AvaPetApp.build() entered.")
        self.title = "AVA PET"

        self.root_layout = FloatLayout()

        # ----------------------------------------------------
        # BACKGROUND
        # ----------------------------------------------------

        self.background = Image(
            source=BACKGROUND_PATH,
            fit_mode="cover",
            size_hint=(1, 1),
            pos_hint={
                "x": 0,
                "y": 0,
            },
        )

        self.root_layout.add_widget(
            self.background
        )

        # ====================================================
        # FINDING / CONNECTION PAGE
        # ====================================================

        self.finding_page = FloatLayout(
            size_hint=(1, 1)
        )

        self.finding_label = Label(
            text="Finding AVA",
            font_name=FONT_NAME,
            font_size=dp(27),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(60),
            pos_hint={
                "center_x": 0.5,
                "top": 0.88,
            },
        )

        self.finding_page.add_widget(
            self.finding_label
        )

        self.ava_name_label = Label(
            text="",
            font_name=FONT_NAME,
            font_size=dp(20),
            color=(1, 1, 1, 1),
            size_hint=(None, None),
            size=(dp(145), dp(55)),
            pos_hint={
                "center_x": 0.38,
                "center_y": 0.52,
            },
            halign="center",
            valign="middle",
        )

        self.finding_page.add_widget(
            self.ava_name_label
        )

        self.connect_button = Button(
            text="CONNECT",
            font_name=FONT_NAME,
            font_size=dp(15),
            size_hint=(None, None),
            size=(dp(125), dp(55)),
            pos_hint={
                "center_x": 0.67,
                "center_y": 0.52,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.45,
                0.12,
                0.75,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.connect_button.bind(
            on_release=self.connect_ava
        )

        self.ava_name_label.opacity = 0
        self.connect_button.opacity = 0
        self.connect_button.disabled = True

        self.root_layout.add_widget(
            self.finding_page
        )
        # ====================================================
        # AVA HOME PAGE
        # ====================================================

        self.home_page = FloatLayout(
            size_hint=(1, 1)
        )


        # ----------------------------------------------------
        # AVA HOME TITLE
        # ----------------------------------------------------

        self.home_title = Label(
            text="AVA HOME",
            font_name=FONT_NAME,
            font_size=dp(28),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(60),
            pos_hint={
                "center_x": 0.5,
                "top": 0.88,
            },
        )

        self.home_page.add_widget(
            self.home_title
        )


        # ----------------------------------------------------
        # MY GAMES
        # ----------------------------------------------------

        self.home_games_button = Button(
            text="MY GAMES",
            font_name=FONT_NAME,
            font_size=dp(17),
            size_hint=(None, None),
            size=(dp(210), dp(60)),
            pos_hint={
                "center_x": 0.5,
                "center_y": 0.68,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.45,
                0.12,
                0.75,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.home_page.add_widget(
            self.home_games_button
        )
        self.home_games_button.bind(
            on_release=self.show_my_games
        )

        # ----------------------------------------------------
        # SETTINGS
        # ----------------------------------------------------

        self.home_settings_button = Button(
            text="SETTINGS",
            font_name=FONT_NAME,
            font_size=dp(17),
            size_hint=(None, None),
            size=(dp(210), dp(60)),
            pos_hint={
                "center_x": 0.5,
                "center_y": 0.52,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.25,
                0.08,
                0.42,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.home_page.add_widget(
            self.home_settings_button
        )

        self.home_settings_button.bind(
            on_release=self.show_settings
        )

        # ----------------------------------------------------
        # CHECK FOR APP UPDATES
        # ----------------------------------------------------

        self.home_update_button = Button(
            text="CHECK FOR UPDATES",
            font_name=FONT_NAME,
            font_size=dp(13),
            size_hint=(None, None),
            size=(dp(210), dp(52)),
            pos_hint={"center_x": 0.5, "center_y": 0.20},
            background_normal="",
            background_down="",
            background_color=(0.30, 0.10, 0.52, 0.95),
            color=(1, 1, 1, 1),
        )
        self.home_page.add_widget(self.home_update_button)

        self.home_update_status = Label(
            text="OTA READY",
            font_name=FONT_NAME,
            font_size=dp(10),
            color=(0.82, 0.78, 1, 1),
            size_hint=(1, None),
            height=dp(28),
            pos_hint={"center_x": 0.5, "center_y": 0.08},
        )
        self.home_page.add_widget(self.home_update_status)

        self.ota = AvaOTA(self.add_log, self._ota_status_changed)
        self.home_update_button.bind(on_release=self.ota.check_for_updates)

        # ----------------------------------------------------
        # ADD HOME PAGE
        # ----------------------------------------------------

        self.root_layout.add_widget(
            self.home_page
        )

        self.home_page.opacity = 0
        self.home_page.disabled = True
        
        # ====================================================
        # SETTINGS PAGE
        # ====================================================

        self.settings_page = FloatLayout(
            size_hint=(1, 1)
        )


        # ----------------------------------------------------
        # SETTINGS TITLE
        # ----------------------------------------------------

        self.settings_title = Label(
            text="SETTINGS",
            font_name=FONT_NAME,
            font_size=dp(28),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(60),
            pos_hint={
                "center_x": 0.5,
                "top": 0.88,
            },
        )

        self.settings_page.add_widget(
            self.settings_title
        )


        # ----------------------------------------------------
        # SETTINGS BUTTONS
        # ----------------------------------------------------

        settings_items = [
            "AVA DISPLAY",
            "AVA NETWORK",
            "AVA AI",
            "VOICE",
            "VOLUME",
            "VOICE SETTINGS",
            "EMOTION SETTINGS",
            "EYE SETTINGS",
            "CLOCK / RTC",
            "AVA PERSONALITY",
            "BATTERY",
            "SLEEP SETTINGS",
        ]


        self.settings_buttons = []


        for index, title in enumerate(
            settings_items
        ):

            column = index % 3
            row = index // 3

            button = Button(
                text=title,
                font_name=FONT_NAME,
                font_size=dp(11),
                size_hint=(None, None),
                size=(dp(105), dp(58)),
                pos_hint={
                    "center_x": (
                        0.22 +
                        (column * 0.28)
                    ),
                    "top": (
                        0.72 -
                        (row * 0.17)
                    ),
                },
                background_normal="",
                background_down="",
                background_color=(
                    0.25,
                    0.08,
                    0.42,
                    0.9,
                ),
                color=(1, 1, 1, 1),
            )

            self.settings_buttons.append(
                button
            )

            self.settings_page.add_widget(
                button
            )

            if title == "AVA DISPLAY":
                # Defer navigation until Kivy finishes dispatching the touch.
                # Changing page state inside on_press can interrupt the event.
                button.bind(on_release=self._ava_display_button_released)
            elif title == "AVA NETWORK":
                # Defer navigation so the settings button always receives on_release.
                button.bind(on_release=self._ava_network_button_released)
            elif title == "AVA AI":
                # Defer navigation so the settings button always receives on_release.
                button.bind(on_release=self._ava_ai_button_released)


        # ----------------------------------------------------
        # BACK TO HOME
        # ----------------------------------------------------

        self.settings_back_button = Button(
            text="BACK",
            font_name=FONT_NAME,
            font_size=dp(14),
            size_hint=(None, None),
            size=(dp(150), dp(45)),
            pos_hint={
                "center_x": 0.5,
                "y": 0.03,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.15,
                0.15,
                0.18,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.settings_page.add_widget(
            self.settings_back_button
        )

        self.settings_back_button.bind(
            on_release=self.show_ava_home
        )

        # ----------------------------------------------------
        # ADD SETTINGS PAGE
        # ----------------------------------------------------

        self.root_layout.add_widget(
            self.settings_page
        )

        self.settings_page.opacity = 0
        self.settings_page.disabled = True

        # ====================================================
        # AVA DISPLAY PAGE
        # ====================================================

        self.display_page = FloatLayout(size_hint=(1, 1))
        self.display_title = Label(text="AVA DISPLAY", font_name=FONT_NAME, font_size=dp(25), size_hint=(1, None), height=dp(55), pos_hint={"center_x": 0.5, "top": 0.90})
        self.display_page.add_widget(self.display_title)

        self.display_brightness_label = Label(text="BRIGHTNESS   100%", font_name=FONT_NAME, font_size=dp(13), size_hint=(1, None), height=dp(35), pos_hint={"center_x": 0.5, "top": 0.72})
        self.display_page.add_widget(self.display_brightness_label)
        self.display_brightness = Slider(min=0, max=255, value=255, step=1, size_hint=(0.78, None), height=dp(40), pos_hint={"center_x": 0.5, "top": 0.65})
        self.display_page.add_widget(self.display_brightness)

        self.display_contrast_label = Label(text="CONTRAST   100%", font_name=FONT_NAME, font_size=dp(13), size_hint=(1, None), height=dp(35), pos_hint={"center_x": 0.5, "top": 0.54})
        self.display_page.add_widget(self.display_contrast_label)
        self.display_contrast = Slider(min=0, max=255, value=255, step=1, size_hint=(0.78, None), height=dp(40), pos_hint={"center_x": 0.5, "top": 0.47})
        self.display_page.add_widget(self.display_contrast)

        self.display_mode_label = Label(text="MODE   NORMAL", font_name=FONT_NAME, font_size=dp(13), size_hint=(1, None), height=dp(30), pos_hint={"center_x": 0.5, "top": 0.36})
        self.display_selected_mode = "NORMAL"
        self.display_page.add_widget(self.display_mode_label)
        self.display_normal_button = Button(text="NORMAL", font_name=FONT_NAME, font_size=dp(11), size_hint=(None, None), size=(dp(125), dp(45)), pos_hint={"center_x": 0.32, "top": 0.29}, background_normal="", background_down="", background_color=(0.45, 0.12, 0.75, 0.9))
        self.display_eco_button = Button(text="ECO MODE", font_name=FONT_NAME, font_size=dp(11), size_hint=(None, None), size=(dp(125), dp(45)), pos_hint={"center_x": 0.68, "top": 0.29}, background_normal="", background_down="", background_color=(0.25, 0.08, 0.42, 0.9))
        self.display_page.add_widget(self.display_normal_button)
        self.display_page.add_widget(self.display_eco_button)

        self.display_apply_button = Button(text="APPLY & SAVE", font_name=FONT_NAME, font_size=dp(13), size_hint=(None, None), size=(dp(165), dp(48)), pos_hint={"center_x": 0.38, "y": 0.10}, background_normal="", background_down="", background_color=(0.45, 0.12, 0.75, 0.9))
        self.display_back_button = Button(text="BACK", font_name=FONT_NAME, font_size=dp(13), size_hint=(None, None), size=(dp(125), dp(48)), pos_hint={"center_x": 0.70, "y": 0.10}, background_normal="", background_down="", background_color=(0.15, 0.15, 0.18, 0.9))
        self.display_page.add_widget(self.display_apply_button)
        self.display_page.add_widget(self.display_back_button)

        self.display_brightness.bind(value=self.display_brightness_changed)
        self.display_contrast.bind(value=self.display_contrast_changed)
        self.display_normal_button.bind(on_release=lambda *_: self.display_set_mode("NORMAL"))
        self.display_eco_button.bind(on_release=lambda *_: self.display_set_mode("ECO"))
        self.display_apply_button.bind(on_release=self.apply_display_settings)
        self.display_back_button.bind(on_release=self.back_to_settings)

        self.root_layout.add_widget(self.display_page)
        self.display_syncing = False
        self.display_page.opacity = 0
        self.display_page.disabled = True

        # ====================================================
        # AVA NETWORK PAGE
        # ====================================================

        self.network_page = FloatLayout(size_hint=(1, 1))

        self.network_title = Label(
            text="AVA NETWORK",
            font_name=FONT_NAME,
            font_size=dp(25),
            size_hint=(1, None),
            height=dp(55),
            pos_hint={"center_x": 0.5, "top": 0.90},
        )
        self.network_page.add_widget(self.network_title)

        self.network_status_label = Label(
            text="CHECKING AVA NETWORK...",
            font_name=FONT_NAME,
            font_size=dp(14),
            size_hint=(1, None),
            height=dp(45),
            pos_hint={"center_x": 0.5, "top": 0.76},
        )
        self.network_page.add_widget(self.network_status_label)

        self.network_ssid_label = Label(
            text="",
            font_name=FONT_NAME,
            font_size=dp(12),
            size_hint=(1, None),
            height=dp(35),
            pos_hint={"center_x": 0.5, "top": 0.69},
        )
        self.network_page.add_widget(self.network_ssid_label)

        self.network_ssid_input = TextInput(
            hint_text="SSID",
            font_name=FONT_NAME,
            font_size=dp(14),
            multiline=False,
            size_hint=(None, None),
            size=(dp(285), dp(52)),
            pos_hint={"center_x": 0.5, "top": 0.57},
        )
        self.network_page.add_widget(self.network_ssid_input)

        self.network_password_input = TextInput(
            hint_text="PASSWORD",
            font_name=FONT_NAME,
            font_size=dp(14),
            multiline=False,
            password=True,
            size_hint=(None, None),
            size=(dp(285), dp(52)),
            pos_hint={"center_x": 0.5, "top": 0.45},
        )
        self.network_page.add_widget(self.network_password_input)

        self.network_connect_button = Button(
            text="CONNECT",
            font_name=FONT_NAME,
            font_size=dp(14),
            size_hint=(None, None),
            size=(dp(165), dp(48)),
            pos_hint={"center_x": 0.5, "top": 0.32},
            background_normal="",
            background_down="",
            background_color=(0.45, 0.12, 0.75, 0.9),
        )
        self.network_page.add_widget(self.network_connect_button)

        self.network_back_button = Button(
            text="BACK",
            font_name=FONT_NAME,
            font_size=dp(14),
            size_hint=(None, None),
            size=(dp(150), dp(45)),
            pos_hint={"center_x": 0.5, "y": 0.03},
            background_normal="",
            background_down="",
            background_color=(0.15, 0.15, 0.18, 0.9),
        )
        self.network_page.add_widget(self.network_back_button)

        self.network_connect_button.bind(on_release=self.connect_ava_network)
        self.network_back_button.bind(on_release=self.back_to_settings)

        self.root_layout.add_widget(self.network_page)
        self.network_page.opacity = 0
        self.network_page.disabled = True

        self._build_ava_ai_page()

        # ====================================================
        # MY GAMES PAGE
        # ====================================================

        self.games_page = FloatLayout(
            size_hint=(1, 1)
        )

        self.games_title = Label(
            text="MY GAMES",
            font_name=FONT_NAME,
            font_size=dp(28),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(60),
            pos_hint={
                "center_x": 0.5,
                "top": 0.93,
            },
        )

        self.games_page.add_widget(
            self.games_title
        )

        self.games_status = Label(
            text="CHOOSE A GAME",
            font_name=FONT_NAME,
            font_size=dp(13),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(40),
            pos_hint={
                "center_x": 0.5,
                "top": 0.82,
            },
        )

        self.games_page.add_widget(
            self.games_status
        )

        # ----------------------------------------------------
        # SCROLL VIEW
        # ----------------------------------------------------

        self.games_scroll = ScrollView(
            size_hint=(0.86, 0.68),
            pos_hint={
                "center_x": 0.5,
                "y": 0.07,
            },
            do_scroll_x=False,
            do_scroll_y=True,
            bar_width=dp(4),
        )

        self.games_list = GridLayout(
            cols=1,
            spacing=dp(10),
            padding=[
                dp(8),
                dp(8),
                dp(8),
                dp(16),
            ],
            size_hint_y=None,
        )

        self.games_list.bind(
            minimum_height=
            self.games_list.setter("height")
        )

        # ----------------------------------------------------
        # GAME BUTTONS
        # ----------------------------------------------------

        self.game_buttons = {}

        for game_id, title, subtitle in AVAILABLE_GAMES:

            game_button = Button(
                text=(
                    f"{title}\n"
                    f"{subtitle}"
                ),
                font_name=FONT_NAME,
                font_size=dp(14),
                size_hint_y=None,
                height=dp(62),
                background_normal="",
                background_down="",
                background_color=(
                    0.45,
                    0.12,
                    0.75,
                    0.9,
                ),
                color=(1, 1, 1, 1),
            )

            # Store exact button reference.
            self.game_buttons[
                str(game_id).strip().upper()
            ] = game_button

            # NORMAL KIVY PATH:
            # Use on_release rather than only on_press.
            game_button.bind(
                on_release=
                lambda button,
                gid=game_id:
                self.game_button_pressed(gid)
            )

            self.games_list.add_widget(
                game_button
            )

        self.games_scroll.add_widget(
            self.games_list
        )

        self.games_page.add_widget(
            self.games_scroll
        )
        # ----------------------------------------------------
        # BACK TO HOME
        # ----------------------------------------------------

        self.games_back_button = Button(
            text="BACK TO HOME",
            font_name=FONT_NAME,
            font_size=dp(13),
            size_hint=(None, None),
            size=(dp(180), dp(42)),
            pos_hint={
                "center_x": 0.5,
                "y": 0.015,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.15,
                0.15,
                0.18,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.games_page.add_widget(
            self.games_back_button
        )

        self.games_back_button.bind(
            on_release=self.show_ava_home
        )

        self.root_layout.add_widget(
            self.games_page
        )

        self.games_page.opacity = 0
        self.games_page.disabled = True

        # ====================================================
        # MATH BATTLE PAGE
        # ====================================================

        self.math_page = FloatLayout(
            size_hint=(1, 1)
        )

        self.math_title = Label(
            text="MATH BATTLE",
            font_name=FONT_NAME,
            font_size=dp(25),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(55),
            pos_hint={
                "center_x": 0.5,
                "top": 0.94,
            },
        )

        self.math_page.add_widget(
            self.math_title
        )

        self.math_round_label = Label(
            text="ROUND 1 / 5",
            font_name=FONT_NAME,
            font_size=dp(13),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(35),
            pos_hint={
                "center_x": 0.5,
                "top": 0.84,
            },
        )

        self.math_page.add_widget(
            self.math_round_label
        )

        self.math_score_label = Label(
            text="ALI: 0     AVA: 0",
            font_name=FONT_NAME,
            font_size=dp(15),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(40),
            pos_hint={
                "center_x": 0.5,
                "top": 0.78,
            },
        )

        self.math_page.add_widget(
            self.math_score_label
        )

        self.math_question_label = Label(
            text="WAITING FOR QUESTION...",
            font_name=FONT_NAME,
            font_size=dp(25),
            color=(1, 1, 1, 1),
            size_hint=(0.92, None),
            height=dp(80),
            pos_hint={
                "center_x": 0.5,
                "top": 0.69,
            },
            halign="center",
            valign="middle",
        )

        self.math_question_label.bind(
            size=lambda inst, val:
            setattr(
                inst,
                "text_size",
                val,
            )
        )

        self.math_page.add_widget(
            self.math_question_label
        )

        # ----------------------------------------------------
        # MATH OPTIONS
        # ----------------------------------------------------

        self.math_options_grid = GridLayout(
            cols=2,
            rows=2,
            spacing=dp(12),
            padding=[
                dp(12),
                dp(8),
            ],
            size_hint=(0.88, None),
            height=dp(150),
            pos_hint={
                "center_x": 0.5,
                "center_y": 0.39,
            },
        )

        self.math_option_buttons = []

        for index in range(4):

            button = Button(
                text="-",
                font_name=FONT_NAME,
                font_size=dp(19),
                background_normal="",
                background_down="",
                background_color=(
                    0.45,
                    0.12,
                    0.75,
                    0.9,
                ),
                color=(1, 1, 1, 1),
            )

            button.bind(
                on_press=
                lambda _,
                idx=index:
                self.select_math_answer(idx)
            )

            self.math_option_buttons.append(
                button
            )

            self.math_options_grid.add_widget(
                button
            )

        self.math_page.add_widget(
            self.math_options_grid
        )

        # ----------------------------------------------------
        # MATH ANSWER STATUS
        # ----------------------------------------------------

        self.math_answer_label = Label(
            text="",
            font_name=FONT_NAME,
            font_size=dp(13),
            color=(1, 1, 1, 1),
            size_hint=(0.94, None),
            height=dp(55),
            pos_hint={
                "center_x": 0.5,
                "y": 0.16,
            },
            halign="center",
            valign="middle",
        )

        self.math_answer_label.bind(
            size=lambda inst, val:
            setattr(
                inst,
                "text_size",
                val,
            )
        )

        self.math_page.add_widget(
            self.math_answer_label
        )

        # ----------------------------------------------------
        # BACK
        # ----------------------------------------------------

        self.math_back_button = Button(
            text="BACK TO GAMES",
            font_name=FONT_NAME,
            font_size=dp(12),
            size_hint=(None, None),
            size=(dp(170), dp(42)),
            pos_hint={
                "center_x": 0.5,
                "y": 0.05,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.25,
                0.08,
                0.42,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.math_back_button.bind(
            on_press=self.back_to_games
        )

        self.math_page.add_widget(
            self.math_back_button
        )

        self.root_layout.add_widget(
            self.math_page
        )

        self.math_page.opacity = 0
        self.math_page.disabled = True
        
        
        # ====================================================
        # LOGIC BATTLE PAGE
        # ====================================================

        self.logic_page = FloatLayout(
            size_hint=(1, 1)
        )

        self.logic_title = Label(
            text="LOGIC BATTLE",
            font_name=FONT_NAME,
            font_size=dp(25),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(55),
            pos_hint={
                "center_x": 0.5,
                "top": 0.94,
            },
        )

        self.logic_page.add_widget(
            self.logic_title
        )

        self.logic_round_label = Label(
            text="ROUND 1 / 5",
            font_name=FONT_NAME,
            font_size=dp(13),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(35),
            pos_hint={
                "center_x": 0.5,
                "top": 0.84,
            },
        )

        self.logic_page.add_widget(
            self.logic_round_label
        )

        self.logic_score_label = Label(
            text="ALI: 0     AVA: 0",
            font_name=FONT_NAME,
            font_size=dp(15),
            color=(1, 1, 1, 1),
            size_hint=(1, None),
            height=dp(40),
            pos_hint={
                "center_x": 0.5,
                "top": 0.78,
            },
        )

        self.logic_page.add_widget(
            self.logic_score_label
        )

        # ----------------------------------------------------
        # LOGIC QUESTION
        # ----------------------------------------------------

        self.logic_question_label = Label(
            text="WAITING FOR QUESTION...",
            font_name=FONT_NAME,
            font_size=dp(20),
            color=(1, 1, 1, 1),
            size_hint=(0.92, None),
            height=dp(80),
            pos_hint={
                "center_x": 0.5,
                "top": 0.69,
            },
            halign="center",
            valign="middle",
        )

        self.logic_question_label.bind(
            size=lambda inst, val:
            setattr(
                inst,
                "text_size",
                val,
            )
        )

        self.logic_page.add_widget(
            self.logic_question_label
        )

        # ----------------------------------------------------
        # LOGIC OPTIONS
        # ----------------------------------------------------

        self.logic_options_grid = GridLayout(
            cols=2,
            rows=2,
            spacing=dp(12),
            padding=[
                dp(12),
                dp(8),
            ],
            size_hint=(0.88, None),
            height=dp(150),
            pos_hint={
                "center_x": 0.5,
                "center_y": 0.39,
            },
        )

        self.logic_option_buttons = []

        for index in range(4):

            button = Button(
                text="-",
                font_name=FONT_NAME,
                font_size=dp(17),
                background_normal="",
                background_down="",
                background_color=(
                    0.45,
                    0.12,
                    0.75,
                    0.9,
                ),
                color=(1, 1, 1, 1),
            )

            button.bind(
                on_press=
                lambda _,
                idx=index:
                self.select_logic_answer(idx)
            )

            self.logic_option_buttons.append(
                button
            )

            self.logic_options_grid.add_widget(
                button
            )

        self.logic_page.add_widget(
            self.logic_options_grid
        )

        # ----------------------------------------------------
        # LOGIC ANSWER STATUS
        # ----------------------------------------------------

        self.logic_answer_label = Label(
            text="",
            font_name=FONT_NAME,
            font_size=dp(13),
            color=(1, 1, 1, 1),
            size_hint=(0.94, None),
            height=dp(55),
            pos_hint={
                "center_x": 0.5,
                "y": 0.16,
            },
            halign="center",
            valign="middle",
        )

        self.logic_answer_label.bind(
            size=lambda inst, val:
            setattr(
                inst,
                "text_size",
                val,
            )
        )

        self.logic_page.add_widget(
            self.logic_answer_label
        )

        # ----------------------------------------------------
        # BACK
        # ----------------------------------------------------

        self.logic_back_button = Button(
            text="BACK TO GAMES",
            font_name=FONT_NAME,
            font_size=dp(12),
            size_hint=(None, None),
            size=(dp(170), dp(42)),
            pos_hint={
                "center_x": 0.5,
                "y": 0.05,
            },
            background_normal="",
            background_down="",
            background_color=(
                0.25,
                0.08,
                0.42,
                0.9,
            ),
            color=(1, 1, 1, 1),
        )

        self.logic_back_button.bind(
            on_press=self.back_to_games
        )

        self.logic_page.add_widget(
            self.logic_back_button
        )

        self.root_layout.add_widget(
            self.logic_page
        )

        self.logic_page.opacity = 0
        self.logic_page.disabled = True


        # ====================================================
        # GAME STATE
        # ====================================================

        self.game_id = None

        self.game_round = 0
        self.game_total_rounds = 5

        self.game_options = []

        self.game_ali_score = 0
        self.game_ava_score = 0

        self.game_ali_answer = None
        self.game_ava_answer = None

        self.game_ali_answered = False
        self.game_ava_answered = False

        self.game_last_result_round = 0

        # Prevent duplicate fallback touch activation.
        self._game_touch_lock = False

        # ====================================================
        # CONNECT BUTTON ABOVE FINDING PAGE
        # ====================================================

        self.root_layout.add_widget(
            self.connect_button
        )

        # ====================================================
        # BLE
        # ====================================================

        startup_log("AvaPetApp.build(): initializing AndroidBLE.")
        self.ble = AndroidBLE(
            self.add_log
        )

        startup_log("AvaPetApp.build() completed successfully.")
        return self.root_layout

    # ========================================================
    # START
    # ========================================================

    def on_start(self):

        try:

            from android.permissions import (
                request_permissions,
                check_permission,
                Permission,
            )

            sdk = self.ble.android_sdk()

            if sdk >= 31:

                permissions = [
                    Permission.BLUETOOTH_SCAN,
                    Permission.BLUETOOTH_CONNECT,
                    Permission.ACCESS_FINE_LOCATION,
                    Permission.ACCESS_COARSE_LOCATION,
                ]

                self.add_log(
                    "REQUESTING ANDROID 12+ "
                    "BLE + LOCATION PERMISSIONS..."
                )

            else:

                permissions = [
                    Permission.BLUETOOTH,
                    Permission.BLUETOOTH_ADMIN,
                    Permission.ACCESS_FINE_LOCATION,
                    Permission.ACCESS_COARSE_LOCATION,
                ]

                self.add_log(
                    "REQUESTING ANDROID 10/11 "
                    "BLE + LOCATION PERMISSIONS..."
                )

            if all(
                check_permission(p)
                for p in permissions
            ):

                self.add_log(
                    "ANDROID PERMISSIONS ALREADY GRANTED."
                )

                Clock.schedule_once(
                    self.start_automatic_scan,
                    0.2,
                )

                return

            request_permissions(
                permissions,
                self._on_permissions_result,
            )

        except Exception as exc:

            self.add_log(
                f"PERMISSION ERROR: {exc}"
            )

    # ========================================================
    # PERMISSION RESULT
    # ========================================================

    def _on_permissions_result(
        self,
        permissions,
        grants,
    ):

        try:

            if all(bool(v) for v in grants):

                self.add_log(
                    "ANDROID PERMISSIONS GRANTED."
                )

                Clock.schedule_once(
                    self.start_automatic_scan,
                    0.2,
                )

            else:

                self.add_log(
                    "ANDROID PERMISSIONS DENIED."
                )

        except Exception as exc:

            self.add_log(
                f"PERMISSION CALLBACK ERROR: {exc}"
            )

    # ========================================================
    # AUTOMATIC SCAN
    # ========================================================

    def start_automatic_scan(self, *_):

        self.finding_label.text = "Finding AVA"

        self.ava_name_label.text = ""
        self.ava_name_label.opacity = 0

        self.connect_button.opacity = 0
        self.connect_button.disabled = True

        self.home_page.opacity = 0
        self.home_page.disabled = True

        self.settings_page.opacity = 0
        self.settings_page.disabled = True
        
        self.games_page.opacity = 0
        self.games_page.disabled = True

        self.math_page.opacity = 0
        self.math_page.disabled = True
        self.logic_page.opacity = 0
        self.logic_page.disabled = True

        self.add_log(
            "STARTING AUTOMATIC AVA SCAN..."
        )

        self.ble.scan()

    # ========================================================
    # CONNECT AVA
    # ========================================================

    def connect_ava(self, *_):

        self.finding_label.text = (
            "Connecting to AVA"
        )

        self.connect_button.disabled = True

        self.add_log(
            "CONNECT BUTTON PRESSED."
        )

        if not self.ble.has_ava():

            self.finding_label.text = (
                "AVA NOT FOUND"
            )

            self.add_log(
                "CONNECT: AVA NOT FOUND."
            )

            self.connect_button.disabled = False

            return

        self.add_log(
            "AVA DISCOVERED. "
            "STARTING GATT CONNECTION..."
        )

        if not self.ble.connect():

            self.finding_label.text = (
                "CONNECTION FAILED"
            )

            self.connect_button.disabled = False

    # ========================================================
    # SHOW MY GAMES
    # ========================================================

    def show_my_games(self, *_):

        self.connect_button.disabled = True
        self.connect_button.opacity = 0

        self.finding_page.opacity = 0
        self.finding_page.disabled = True
        
        self.home_page.opacity = 0
        self.home_page.disabled = True

        self.math_page.opacity = 0
        self.math_page.disabled = True
        self.logic_page.opacity = 0
        self.logic_page.disabled = True
        
        self.settings_page.opacity = 0
        self.settings_page.disabled = True

        self.games_page.opacity = 1
        self.games_page.disabled = False

        self.games_status.text = (
            "CHOOSE A GAME"
        )

        # Important diagnostic.
        try:
            sent = self.ble.write_command("MY_GAMES_ENTER")
            self.add_log(
                f"MY GAMES ENTER -> MY_GAMES_ENTER | sent={sent}"
            )
        except Exception as exc:
            self.add_log(
                f"MY GAMES ENTER ERROR -> {exc}"
            )

        self.add_log(
            "MY GAMES PAGE READY. BUTTONS ENABLED."
        )

        # Reset fallback touch lock.
        self._game_touch_lock = False
        self.root_layout.remove_widget(self.games_page)
        self.root_layout.add_widget(self.games_page)

    # ========================================================
    # GAME BUTTON HANDLER
    # ========================================================

    def game_button_pressed(self, game_id):

        game_id = str(
            game_id
        ).strip().upper()

        # Immediate visible confirmation.
        self.games_status.text = (
            f"BUTTON: {game_id}"
        )

        # Diagnostic confirmation.
        self.add_log(
            f"!!! GAME BUTTON PRESSED: {game_id} !!!"
        )

        # Continue into actual game logic.
        self.select_game(
            game_id,
            _button_event=True,
        )

    # ========================================================
    # FALLBACK GAME TOUCH HANDLER
    #
    # If Android/Kivy ever fails to dispatch the Button
    # callback inside ScrollView, games_page catches the
    # touch and resolves the button manually.
    # ========================================================

    def _game_page_touch_fallback(
        self,
        touch,
    ):

        if (
            self.games_page.disabled
            or self.games_page.opacity <= 0
        ):

            return False

        if self._game_touch_lock:

            return False

        # The actual ScrollView occupies this area.
        if not self.games_scroll.collide_point(
            *touch.pos
        ):

            return False

        # Check exact game button positions.
        for game_id, button in self.game_buttons.items():

            if button.disabled:
                continue

            if button.collide_point(
                *touch.pos
            ):

                self._game_touch_lock = True

                self.add_log(
                    f"GAME TOUCH FALLBACK | {game_id}"
                )

                Clock.schedule_once(
                    lambda *_,
                    gid=game_id:
                    self.game_button_pressed(gid),
                    0,
                )

                Clock.schedule_once(
                    self._release_game_touch_lock,
                    0.20,
                )

                return True

        return False

    def _release_game_touch_lock(self, *_):

        self._game_touch_lock = False

    # ========================================================
    # OVERRIDE TOUCH DISPATCH FOR GAMES PAGE
    # ========================================================

    def on_touch_down(self, touch):

        # First let the normal Kivy widget tree process
        # the touch.
        handled = super().on_touch_down(touch)

        if handled:
            return True

        # If nothing handled it, perform our fallback.
        if self._game_page_touch_fallback(touch):

            return True

        return False

    # ========================================================
    # SELECT GAME
    # ========================================================

    def select_game(
        self,
        game_id,
        _button_event=False,
    ):

        if game_id == "SNAKE_LADDER":
            self.game_id = "SNAKE_LADDER"
            self.show_snake_ladder()
            return


        game_id = str(
            game_id
        ).strip().upper()

        # Don't duplicate the diagnostic when called
        # through game_button_pressed().
        if not _button_event:

            self.add_log(
                f"!!! GAME BUTTON PRESSED: {game_id} !!!"
            )

        command = game_load_command(
            game_id
        )

        self.games_status.text = (
            f"LOADING {game_id}"
        )

        self.add_log(
            f"GAME LOAD -> {game_id}"
        )

        # ----------------------------------------------------
        # SEND GAME_LOAD
        # ----------------------------------------------------

        if self.ble.write_command(
            command
        ):

            self.games_status.text = (
                f"LOADED: {game_id}"
            )

            self.add_log(
                f"GAME COMMAND SENT | {command}"
            )

            # ------------------------------------------------
            # MATH BATTLE
            # ------------------------------------------------

            if game_id == "MATH_BATTLE":

                self.reset_math_state()

                self.game_id = (
                    "MATH_BATTLE"
                )

                self.games_status.text = (
                    "MATH BATTLE STARTING"
                )

                self.math_page.opacity = 1
                self.math_page.disabled = False
                self.root_layout.remove_widget(self.math_page)
                self.root_layout.add_widget(self.math_page)

                self.games_page.opacity = 0
                self.games_page.disabled = True

                self.math_answer_label.text = (
                    "STARTING GAME..."
                )

                # GAME_LOAD loads the game.
                # GAME_START generates round 1.
                if self.ble.write_command(
                    "GAME_START"
                ):

                    self.add_log(
                        "GAME START -> MATH_BATTLE"
                    )

                else:

                    self.add_log(
                        "GAME START QUEUE FAILED"
                    )

                    self.games_status.text = (
                        "GAME START FAILED"
                    )

                    self.math_answer_label.text = (
                        "GAME START FAILED"
                    )
                    
            elif game_id == "LOGIC_BATTLE":

                self.reset_logic_state()

                self.game_id = (
                    "LOGIC_BATTLE"
                )

                self.games_status.text = (
                    "LOGIC BATTLE STARTING"
                )

                self.logic_page.opacity = 1
                self.logic_page.disabled = False
                
                self.root_layout.remove_widget(self.logic_page)
                self.root_layout.add_widget(self.logic_page)

                self.games_page.opacity = 0
                self.games_page.disabled = True

                self.logic_answer_label.text = (
                    "STARTING GAME..."
                )

                # GAME_LOAD loads the game.
                # GAME_START generates round 1.
                if self.ble.write_command(
                    "GAME_START"
                ):

                    self.add_log(
                        "GAME START -> LOGIC_BATTLE"
                    )

                else:

                    self.add_log(
                        "GAME START QUEUE FAILED"
                    )

                    self.games_status.text = (
                        "GAME START FAILED"
                    )

                    self.logic_answer_label.text = (
                        "GAME START FAILED"
                    )


        else:

            self.games_status.text = (
                "GAME LOAD FAILED"
            )

            self.add_log(
                f"GAME COMMAND FAILED | {command}"
            )

    # ========================================================
    # RESET MATH
    # ========================================================

    def reset_math_state(self):

        self.game_round = 0

        self.game_options = []

        self.game_ali_score = 0
        self.game_ava_score = 0

        self.game_ali_answer = None
        self.game_ava_answer = None

        self.game_ali_answered = False
        self.game_ava_answered = False

        self.game_last_result_round = 0

        self.math_round_label.text = (
            "ROUND 1 / 5"
        )

        self.math_score_label.text = (
            "ALI: 0     AVA: 0"
        )

        self.math_question_label.text = (
            "WAITING FOR QUESTION..."
        )

        self.math_answer_label.text = ""

        for button in (
            self.math_option_buttons
        ):

            button.text = "-"
            button.disabled = True
    # ========================================================
    # RESET LOGIC
    # ========================================================

    def reset_logic_state(self):

        self.game_round = 0

        self.game_options = []

        self.game_ali_score = 0
        self.game_ava_score = 0

        self.game_ali_answer = None
        self.game_ava_answer = None

        self.game_ali_answered = False
        self.game_ava_answered = False

        self.game_last_result_round = 0

        self.logic_round_label.text = (
            "ROUND 1 / 5"
        )

        self.logic_score_label.text = (
            "ALI: 0     AVA: 0"
        )

        self.logic_question_label.text = (
            "WAITING FOR QUESTION..."
        )

        self.logic_answer_label.text = ""

        for button in (
            self.logic_option_buttons
        ):

            button.text = "-"
            button.disabled = True

    # ========================================================
    # SHOW MATH QUESTION
    # ========================================================


    def show_math_question(
        self,
        round_number,
        a,
        b,
        operator,
        options,
    ):

        try:

            self.game_round = int(
                round_number
            )

            self.game_options = [
                int(value)
                for value in options[:4]
            ]

        except Exception as exc:

            self.add_log(
                f"GAME QUESTION PARSE ERROR: {exc}"
            )

            return

        if len(
            self.game_options
        ) != 4:

            self.add_log(
                "GAME QUESTION ERROR: "
                "EXPECTED 4 OPTIONS."
            )

            return

        self.game_ali_answer = None
        self.game_ava_answer = None

        self.game_ali_answered = False
        self.game_ava_answered = False

        self.math_round_label.text = (
            f"ROUND {self.game_round} / "
            f"{self.game_total_rounds}"
        )

        self.math_question_label.text = (
            f"{a} {operator} {b} = ?"
        )

        self.math_answer_label.text = (
            "CHOOSE YOUR ANSWER"
        )

        for idx, button in enumerate(
            self.math_option_buttons
        ):

            button.text = str(
                self.game_options[idx]
            )

            button.disabled = False

        self.add_log(
            f"MATH QUESTION | "
            f"ROUND={self.game_round} | "
            f"{a} {operator} {b} | "
            f"OPTIONS={self.game_options}"
        )
    # ========================================================
    # SHOW LOGIC QUESTION
    # ========================================================

    def show_logic_question(
        self,
        round_number,
        question_text,
        options,
    ):

        try:

            self.game_round = int(
                round_number
            )

            self.game_options = [
                str(value)
                for value in options[:4]
            ]

        except Exception as exc:

            self.add_log(
                f"LOGIC QUESTION PARSE ERROR: {exc}"
            )

            return

        if len(
            self.game_options
        ) != 4:

            self.add_log(
                "LOGIC QUESTION ERROR: "
                "EXPECTED 4 OPTIONS."
            )

            return

        self.game_ali_answer = None
        self.game_ava_answer = None

        self.game_ali_answered = False
        self.game_ava_answered = False

        self.logic_round_label.text = (
            f"ROUND {self.game_round} / "
            f"{self.game_total_rounds}"
        )

        self.logic_question_label.text = (
            str(question_text)
        )

        self.logic_answer_label.text = (
            "CHOOSE YOUR ANSWER"
        )

        for idx, button in enumerate(
            self.logic_option_buttons
        ):

            button.text = (
                self.game_options[idx]
            )

            button.disabled = False

        self.add_log(
            f"LOGIC QUESTION | "
            f"ROUND={self.game_round} | "
            f"QUESTION={question_text} | "
            f"OPTIONS={self.game_options}"
        )

    # ========================================================
    # MATH ANSWER
    # ========================================================

    def select_math_answer(
        self,
        index,
    ):

        if self.game_ali_answered:
            return

        if (
            index < 0
            or index >= len(
                self.game_options
            )
        ):

            return

        answer = (
            self.game_options[index]
        )

        self.game_ali_answer = answer
        self.game_ali_answered = True

        for button in (
            self.math_option_buttons
        ):

            button.disabled = True

        self.math_answer_label.text = (
            f"ALI ANSWER: {answer} | "
            f"WAITING FOR AVA..."
        )

        command = (
            f"GAME_ANSWER|ALI|{answer}"
        )

        self.add_log(
            f"MATH ANSWER -> {command}"
        )

        if not self.ble.write_data(
            command
        ):

            self.game_ali_answered = False

            self.math_answer_label.text = (
                "ANSWER SEND FAILED"
            )

            for button in (
                self.math_option_buttons
            ):

                button.disabled = False
                
    # ========================================================
    # LOGIC ANSWER
    # ========================================================

    def select_logic_answer(
        self,
        index,
    ):

        if self.game_ali_answered:
            return

        if (
            index < 0
            or index >= len(
                self.game_options
            )
        ):

            return

        answer = (
            self.game_options[index]
        )

        self.game_ali_answer = answer
        self.game_ali_answered = True

        for button in (
            self.logic_option_buttons
        ):

            button.disabled = True

        self.logic_answer_label.text = (
            f"ALI ANSWER: {answer} | "
            f"WAITING FOR AVA..."
        )

        command = (
            f"GAME_ANSWER|ALI|{answer}"
        )

        self.add_log(
            f"LOGIC ANSWER -> {command}"
        )

        if not self.ble.write_data(
            command
        ):

            self.game_ali_answered = False

            self.logic_answer_label.text = (
                "ANSWER SEND FAILED"
            )

            for button in (
                self.logic_option_buttons
            ):

                button.disabled = False

    # ========================================================
    # GAME DATA
    # ========================================================

    def handle_game_data(
        self,
        text,
    ):

        text = str(
            text
        ).strip()

        if (
            not text
            or text == "<binary>"
        ):

            return

        self.add_log(
            f"GAME DATA <- {text}"
        )

        parts = text.split("|")

        message = (
            parts[0].strip().upper()
            if parts
            else ""
        )

        if message == "WIFI_STATUS":
            if len(parts) >= 2:
                status = parts[1].strip().upper()

                if status == "CONNECTED":
                    ssid = parts[2].strip() if len(parts) >= 3 else ""
                    self.network_status_label.text = (
                        "AVA CONNECTED — ENTER NEW NETWORK"
                    )
                    self.network_ssid_label.text = (
                        f"CURRENT NETWORK   {ssid}"
                        if ssid
                        else "CURRENT NETWORK   CONNECTED"
                    )
                    # Keep the Wi-Fi form available so the user can switch
                    # networks without first disconnecting AVA manually.
                    self.network_connect_button.text = "CHANGE NETWORK"
                    self.network_fields_visible(True)
                    self.add_log(
                        f"AVA NETWORK STATUS <- CONNECTED | SSID={ssid}"
                    )
                else:
                    self.network_status_label.text = "AVA NOT CONNECTED"
                    self.network_ssid_label.text = ""
                    self.network_connect_button.text = "CONNECT"
                    self.network_fields_visible(True)
                    self.add_log("AVA NETWORK STATUS <- DISCONNECTED")
            return

        if message == "WIFI_CONNECTING":
            self.network_status_label.text = "CONNECTING AVA..."
            self.network_ssid_label.text = (
                f"NETWORK   {parts[1].strip()}" if len(parts) >= 2 else ""
            )
            self.network_fields_visible(False)
            self.add_log(f"AVA NETWORK CONNECTING <- {text}")
            Clock.schedule_once(
                lambda *_: self.request_ava_network_status(),
                3.0,
            )
            return

        if message == "WIFI_CONNECT_REJECTED":
            reason = parts[1].strip() if len(parts) >= 2 else "UNKNOWN"
            self.network_status_label.text = "CONNECTION FAILED"
            self.network_ssid_label.text = f"ERROR   {reason}"
            self.network_fields_visible(True)
            self.add_log(f"AVA NETWORK CONNECT REJECTED | {reason}")
            return

        if message in ("SETTINGS_READY", "DISPLAY_PREVIEW", "DISPLAY_APPLIED") and len(parts) >= 4:
            try:
                self.display_syncing = True
                self.display_brightness.value = int(parts[1])
                self.display_contrast.value = int(parts[2])
                self.display_selected_mode = parts[3].strip().upper()
                if self.display_selected_mode not in ("NORMAL", "ECO"):
                    self.display_selected_mode = "NORMAL"
                self.display_mode_label.text = f"MODE   {self.display_selected_mode}"
                self.add_log(f"DISPLAY SYNC <- {text}")
            except Exception as exc:
                self.add_log(f"DISPLAY SYNC ERROR: {exc}")
            finally:
                self.display_syncing = False
            if message == "DISPLAY_APPLIED":
                self.add_log(
                    f"DISPLAY SAVED | BRIGHTNESS={parts[1]} | "
                    f"CONTRAST={parts[2]} | MODE={parts[3].strip().upper()}"
                )
            return

        try:

            # ------------------------------------------------
            # QUESTION
            # ------------------------------------------------

            if message == "GAME_QUESTION":

                # ------------------------------------------------
                # LOGIC BATTLE
                # ------------------------------------------------

                if self.game_id == "LOGIC_BATTLE":

                    if len(parts) < 7:

                        self.add_log(
                            "LOGIC GAME QUESTION ERROR: "
                            "INVALID FIELD COUNT."
                        )

                        return

                    self.show_logic_question(
                        parts[1],
                        parts[2],
                        parts[3:7],
                    )

                    return


                # ------------------------------------------------
                # MATH BATTLE
                # ------------------------------------------------

                if len(parts) < 9:

                    self.add_log(
                        "GAME QUESTION ERROR: "
                        "INVALID FIELD COUNT."
                    )

                    return

                self.show_math_question(
                    parts[1],
                    parts[2],
                    parts[3],
                    parts[4],
                    parts[5:9],
                )

                return

            # ------------------------------------------------
            # ANSWER
            # ------------------------------------------------

            if message == "GAME_ANSWER":

                if len(parts) < 3:
                    return

                player = (
                    parts[1]
                    .strip()
                    .upper()
                )

                answer_text = (
                    parts[2].strip()
                )

                # ------------------------------------------------
                # LOGIC BATTLE
                # ------------------------------------------------

                if self.game_id == "LOGIC_BATTLE":

                    if player == "AVA":

                        self.game_ava_answer = (
                            answer_text
                        )

                        self.game_ava_answered = True

                        if self.game_ali_answered:

                            self.logic_answer_label.text = (
                                f"ALI: "
                                f"{self.game_ali_answer} | "
                                f"AVA: {answer_text} | "
                                f"CHECKING..."
                            )

                        else:

                            self.logic_answer_label.text = (
                                f"AVA ANSWERED: "
                                f"{answer_text}"
                            )

                    elif player == "ALI":

                        self.game_ali_answer = (
                            answer_text
                        )

                        self.game_ali_answered = True

                    return


                # ------------------------------------------------
                # MATH BATTLE
                # ------------------------------------------------

                answer = int(
                    answer_text
                )

                if player == "AVA":

                    self.game_ava_answer = answer
                    self.game_ava_answered = True

                    if self.game_ali_answered:

                        self.math_answer_label.text = (
                            f"ALI: "
                            f"{self.game_ali_answer} | "
                            f"AVA: {answer} | "
                            f"CHECKING..."
                        )

                    else:

                        self.math_answer_label.text = (
                            f"AVA ANSWERED: {answer}"
                        )

                elif player == "ALI":

                    self.game_ali_answer = answer
                    self.game_ali_answered = True

                return









            # ------------------------------------------------
            # RESULT
            # ------------------------------------------------


            if message == "GAME_RESULT":

                if len(parts) < 6:

                    self.add_log(
                        "GAME RESULT ERROR: "
                        "INVALID FIELD COUNT."
                    )

                    return

                round_number = int(
                    parts[1]
                )

                ali_correct = bool(
                    int(parts[4])
                )

                ava_correct = bool(
                    int(parts[5])
                )

                # ------------------------------------------------
                # LOGIC BATTLE
                # ------------------------------------------------

                if self.game_id == "LOGIC_BATTLE":

                    self.apply_logic_result(
                        round_number,
                        parts[2],
                        parts[3],
                        ali_correct,
                        ava_correct,
                    )

                    return


                # ------------------------------------------------
                # MATH BATTLE
                # ------------------------------------------------

                ali_answer = int(
                    parts[2]
                )

                ava_answer = int(
                    parts[3]
                )

                self.apply_math_result(
                    round_number,
                    ali_answer,
                    ava_answer,
                    ali_correct,
                    ava_correct,
                )

                return


            # ------------------------------------------------
            # SCORE
            # ------------------------------------------------

            if message == "GAME_SCORE":

                if len(parts) < 3:

                    self.add_log(
                        "GAME SCORE ERROR: "
                        "INVALID FIELD COUNT."
                    )

                    return

                try:

                    ali_score = int(
                        parts[1]
                    )

                    ava_score = int(
                        parts[2]
                    )

                    # ESP32 IS THE SOLE SCORE AUTHORITY.
                    # Android only displays the score
                    # received from ESP32.

                    self.game_ali_score = ali_score
                    self.game_ava_score = ava_score

                    if self.game_id == "LOGIC_BATTLE":

                        self.logic_score_label.text = (
                            f"ALI: "
                            f"{self.game_ali_score}"
                            f"     "
                            f"AVA: "
                            f"{self.game_ava_score}"
                        )

                    else:

                        self.math_score_label.text = (
                            f"ALI: "
                            f"{self.game_ali_score}"
                            f"     "
                            f"AVA: "
                            f"{self.game_ava_score}"
                        )

                    self.add_log(
                        f"GAME SCORE <- "
                        f"ALI={self.game_ali_score} "
                        f"AVA={self.game_ava_score}"
                    )



                except Exception as exc:

                    self.add_log(
                        f"GAME SCORE PARSE ERROR: "
                        f"{exc} | {text}"
                    )

                return

            # ------------------------------------------------
            # FINISHED
            # ------------------------------------------------


            if message == "GAME_FINISHED":

                winner = (
                    parts[1]
                    if len(parts) > 1
                    else "DRAW"
                )

                if self.game_id == "LOGIC_BATTLE":

                    self.show_logic_finished(
                        winner
                    )

                else:

                    self.show_math_finished(
                        winner
                    )

                return



        except Exception as exc:

            self.add_log(
                f"GAME DATA PARSE ERROR: "
                f"{exc} | {text}"
            )

    # ========================================================
    # APPLY RESULT
    # ========================================================
    def apply_math_result(
        self,
        round_number,
        ali_answer,
        ava_answer,
        ali_correct,
        ava_correct,
    ):

        if (
            round_number
            == self.game_last_result_round
        ):

            return

        self.game_last_result_round = (
            round_number
        )

        self.game_ali_answer = (
            ali_answer
        )

        self.game_ava_answer = (
            ava_answer
        )

        self.game_ali_answered = True
        self.game_ava_answered = True

        # APP IS SCORE AUTHORITY.
        if (
            ali_correct
            and not ava_correct
        ):

            self.game_ali_score += 1

            result = (
                "ALI WINS ROUND"
            )

        elif (
            ava_correct
            and not ali_correct
        ):

            self.game_ava_score += 1

            result = (
                "AVA WINS ROUND"
            )

        elif (
            ali_correct
            and ava_correct
        ):

            result = (
                "ROUND DRAW"
            )

        else:

            result = (
                "NOBODY GETS A POINT"
            )

        self.math_score_label.text = (
            f"ALI: {self.game_ali_score}"
            f"     "
            f"AVA: {self.game_ava_score}"
        )

        self.math_answer_label.text = (
            f"ALI: {ali_answer} "
            f"{'✓' if ali_correct else '✗'}    "
            f"AVA: {ava_answer} "
            f"{'✓' if ava_correct else '✗'}\n"
            f"{result}"
        )

        self.add_log(
            f"MATH RESULT | "
            f"ROUND={round_number} | "
            f"ALI={ali_answer}/"
            f"{int(ali_correct)} | "
            f"AVA={ava_answer}/"
            f"{int(ava_correct)} | "
            f"SCORE="
            f"{self.game_ali_score}:"
            f"{self.game_ava_score}"
        )
        
    
    # ========================================================
    # APPLY LOGIC RESULT
    # ========================================================

    def apply_logic_result(
        self,
        round_number,
        ali_answer,
        ava_answer,
        ali_correct,
        ava_correct,
    ):

        if (
            round_number
            == self.game_last_result_round
        ):

            return

        self.game_last_result_round = (
            round_number
        )

        self.game_ali_answer = (
            str(ali_answer)
        )

        self.game_ava_answer = (
            str(ava_answer)
        )

        self.game_ali_answered = True
        self.game_ava_answered = True

        if (
            ali_correct
            and not ava_correct
        ):

            result = (
                "ALI WINS ROUND"
            )

        elif (
            ava_correct
            and not ali_correct
        ):

            result = (
                "AVA WINS ROUND"
            )

        elif (
            ali_correct
            and ava_correct
        ):

            result = (
                "ROUND DRAW"
            )

        else:

            result = (
                "NOBODY GETS A POINT"
            )

        self.logic_answer_label.text = (
            f"ALI: {ali_answer} "
            f"{'✓' if ali_correct else '✗'}    "
            f"AVA: {ava_answer} "
            f"{'✓' if ava_correct else '✗'}\n"
            f"{result}"
        )

        self.add_log(
            f"LOGIC RESULT | "
            f"ROUND={round_number} | "
            f"ALI={ali_answer}/"
            f"{int(ali_correct)} | "
            f"AVA={ava_answer}/"
            f"{int(ava_correct)}"
        )


    # ========================================================
    # FINISHED
    # ========================================================

    def show_math_finished(
        self,
        winner,
    ):

        winner_text = (
            str(winner)
            .strip()
            .upper()
        )

        if winner_text in (
            "ALI",
            "ALI_WINS",
        ):

            final = "ALI WINS!"

        elif winner_text in (
            "AVA",
            "AVA_WINS",
        ):

            final = "AVA WINS!"

        else:

            final = "DRAW!"

        self.math_answer_label.text = (
            f"{final}\n"
            f"FINAL SCORE  "
            f"ALI: {self.game_ali_score}  "
            f"AVA: {self.game_ava_score}"
        )

        for button in (
            self.math_option_buttons
        ):

            button.disabled = True

        self.add_log(
            f"MATH FINISHED | "
            f"WINNER={winner_text} | "
            f"APP SCORE="
            f"{self.game_ali_score}:"
            f"{self.game_ava_score}"
        )

    # ========================================================
    # LOGIC FINISHED
    # ========================================================

    def show_logic_finished(
        self,
        winner,
    ):

        winner_text = (
            str(winner)
            .strip()
            .upper()
        )

        if winner_text in (
            "ALI",
            "ALI_WINS",
        ):

            final = "ALI WINS!"

        elif winner_text in (
            "AVA",
            "AVA_WINS",
        ):

            final = "AVA WINS!"

        else:

            final = "DRAW!"

        self.logic_answer_label.text = (
            f"{final}\n"
            f"FINAL SCORE  "
            f"ALI: {self.game_ali_score}  "
            f"AVA: {self.game_ava_score}"
        )

        for button in (
            self.logic_option_buttons
        ):

            button.disabled = True

        self.add_log(
            f"LOGIC FINISHED | "
            f"WINNER={winner_text} | "
            f"SCORE="
            f"{self.game_ali_score}:"
            f"{self.game_ava_score}"
        )


    # ========================================================
    # BACK TO GAMES
    # ========================================================


    def show_snake_ladder(self):
        if getattr(self, "snake_page", None) is None:
            (
                self.snake_page,
                self.snake_board,
                self.snake_status,
                self.snake_dice,
                self.snake_turn,
                self.snake_roll_button,
            ) = build_snake_ladder_page(
                FONT_NAME,
                self.back_to_games,
                self.roll_snake_ladder,
                self.reset_snake_ladder,
            )

            self.snake_game = SnakeLadderGame(
                self.snake_board,
                self.snake_status,
                self.snake_dice,
                self.snake_turn,
            )

            self.snake_game.on_dice_result = self.snake_dice_result
            self.snake_game.on_position_change = self.snake_position_change

            self.snake_page.opacity = 0
            self.snake_page.disabled = True
            self.root_layout.add_widget(self.snake_page)

        self.connect_button.opacity = 0
        self.connect_button.disabled = True

        for page_name in (
            "finding_page",
            "home_page",
            "games_page",
            "math_page",
            "logic_page",
            "settings_page",
        ):
            page = getattr(self, page_name, None)
            if page is not None:
                page.opacity = 0
                page.disabled = True

        self.snake_page.opacity = 1
        self.snake_page.disabled = False
        self.root_layout.remove_widget(self.snake_page)
        self.root_layout.add_widget(self.snake_page)
        self.snake_game.reset()
        self.add_log("SNAKE & LADDER OPENED")

    def roll_snake_ladder(self):
        if getattr(self, "snake_game", None) is None:
            return
        self.snake_game.roll()
        self.add_log("SNAKE DICE ROLL")

    def reset_snake_ladder(self):
        if getattr(self, "snake_game", None) is None:
            return
        self.snake_game.reset()
        self.add_log("SNAKE & LADDER RESET")

    def snake_dice_result(self, player, result):
        self.add_log(
            f"SNAKE DICE RESULT | PLAYER={player} | DICE={result}"
        )

    def snake_position_change(self, player, target, ali_position, ava_position):
        self.add_log(
            f"SNAKE POSITION | PLAYER={player} | TARGET={target} | "
            f"ALI={ali_position} | AVA={ava_position}"
        )

    def back_to_games(self, *_):

        # Explicitly stop the firmware-side game before returning to
        # MY GAMES. This also clears a stale TTT session.
        try:
            sent = self.ble.write_command("GAME_END")
            self.add_log(
                f"GAME END -> GAME_END | sent={sent}"
            )
        except Exception as exc:
            self.add_log(
                f"GAME END ERROR -> {exc}"
            )

        self.math_page.opacity = 0
        self.math_page.disabled = True

        self.logic_page.opacity = 0
        self.logic_page.disabled = True

        self.games_page.opacity = 1
        self.games_page.disabled = False
        
        self.root_layout.remove_widget(self.games_page)
        self.root_layout.add_widget(self.games_page)
        
    # ====================================================
    # SETTINGS PAGE
    # ====================================================

    def _hide_display_page(self):
        if hasattr(self, "display_page"):
            self.display_page.opacity = 0
            self.display_page.disabled = True

    def _send_display_data(self, message):
        try:
            sent = self.ble.write_data(message)
        except Exception as exc:
            sent = False
            self.add_log(f"DISPLAY WRITE ERROR: {exc}")
        self.add_log(f"DISPLAY -> {message} | sent={sent}")
        return sent

    def _ava_display_button_released(self, *_):
        Clock.schedule_once(self.show_display_settings, 0)

    def show_display_settings(self, *_):
        self.connect_button.opacity = 0
        self.connect_button.disabled = True
        self.finding_page.opacity = 0
        self.finding_page.disabled = True
        self.home_page.opacity = 0
        self.home_page.disabled = True
        self.games_page.opacity = 0
        self.games_page.disabled = True
        self.math_page.opacity = 0
        self.math_page.disabled = True
        self.logic_page.opacity = 0
        self.logic_page.disabled = True
        self.settings_page.opacity = 0
        self.settings_page.disabled = True
        self.network_page.opacity = 0
        self.network_page.disabled = True
        self.ai_page.opacity = 0
        self.ai_page.disabled = True
        self.display_page.opacity = 1
        self.display_page.disabled = False

        # Keep AVA DISPLAY above every other page.
        self.root_layout.remove_widget(self.display_page)
        self.root_layout.add_widget(self.display_page)

        self.add_log("AVA DISPLAY PAGE OPENED")

    def back_to_settings(self, *_):
        self.display_page.opacity = 0
        self.display_page.disabled = True
        self.network_page.opacity = 0
        self.network_page.disabled = True
        self.ai_page.opacity = 0
        self.ai_page.disabled = True
        self.settings_page.opacity = 1
        self.settings_page.disabled = False

        self.root_layout.remove_widget(self.settings_page)
        self.root_layout.add_widget(self.settings_page)

    def display_brightness_changed(self, _slider, value):
        value = int(round(value))
        self.display_brightness_label.text = f"BRIGHTNESS   {round(value * 100 / 255)}%"

    def display_brightness_released(self, slider, touch):
        # Store the selected value locally. It is sent only when APPLY is pressed.
        if self.display_page.opacity > 0 and slider.collide_point(*touch.pos):
            value = int(round(slider.value))
            self.add_log(f"DISPLAY BRIGHTNESS SELECTED | value={value}")

    def display_contrast_changed(self, _slider, value):
        value = int(round(value))
        self.display_contrast_label.text = f"CONTRAST   {round(value * 100 / 255)}%"

    def display_contrast_released(self, slider, touch):
        # Store the selected value locally. It is sent only when APPLY is pressed.
        if self.display_page.opacity > 0 and slider.collide_point(*touch.pos):
            value = int(round(slider.value))
            self.add_log(f"DISPLAY CONTRAST SELECTED | value={value}")

    def display_set_mode(self, mode):
        mode = str(mode).upper()
        if mode not in ("NORMAL", "ECO"):
            mode = "NORMAL"
        self.display_selected_mode = mode
        self.display_mode_label.text = f"MODE   {mode}"
        self.add_log(f"DISPLAY MODE SELECTED | mode={mode}")

    def apply_display_settings(self, *_):
        brightness = int(round(self.display_brightness.value))
        contrast = int(round(self.display_contrast.value))
        mode = getattr(self, "display_selected_mode", "NORMAL")

        self.add_log(
            f"DISPLAY APPLY | BRIGHTNESS={brightness} | "
            f"CONTRAST={contrast} | MODE={mode}"
        )

        sent_brightness = self._send_display_data(
            f"DISPLAY_SET|BRIGHTNESS|{brightness}"
        )
        sent_contrast = self._send_display_data(
            f"DISPLAY_SET|CONTRAST|{contrast}"
        )
        sent_mode = self._send_display_data(
            f"DISPLAY_SET|MODE|{mode}"
        )
        sent_apply = self._send_display_data("DISPLAY_APPLY")

        if all((sent_brightness, sent_contrast, sent_mode, sent_apply)):
            self.display_mode_label.text = "MODE   SAVED"
            self.add_log("DISPLAY SETTINGS APPLIED")
        else:
            self.add_log(
                f"DISPLAY APPLY FAILED | brightness={sent_brightness} "
                f"contrast={sent_contrast} mode={sent_mode} apply={sent_apply}"
            )

    # ========================================================
    # AVA AI PAGE
    # ========================================================

    def _build_ava_ai_page(self):
        self.ai_page = FloatLayout(size_hint=(1, 1))

        self.ai_title = Label(
            text="AVA AI",
            font_name=FONT_NAME,
            font_size=dp(25),
            size_hint=(1, None),
            height=dp(55),
            pos_hint={"center_x": 0.5, "top": 0.90},
        )
        self.ai_page.add_widget(self.ai_title)

        self.ai_status_label = Label(
            text="OFFLINE Q&A READY",
            font_name=FONT_NAME,
            font_size=dp(13),
            size_hint=(1, None),
            height=dp(35),
            pos_hint={"center_x": 0.5, "top": 0.78},
        )
        self.ai_page.add_widget(self.ai_status_label)

        self.ai_question_input = TextInput(
            hint_text="ASK AVA A QUESTION / سوالت را بنویس",
            # Orbitron does not contain Persian glyphs. Use Roboto here
            # so Persian input is rendered correctly.
            font_name="Roboto",
            font_size=dp(16),
            multiline=False,
            input_type="text",
            size_hint=(None, None),
            size=(dp(300), dp(52)),
            pos_hint={"center_x": 0.5, "top": 0.65},
        )
        self.ai_page.add_widget(self.ai_question_input)

        self.ai_key_input = TextInput(
            hint_text="GAPGPT API KEY",
            font_name=FONT_NAME,
            font_size=dp(11),
            multiline=False,
            password=True,
            size_hint=(None, None),
            size=(dp(300), dp(45)),
            pos_hint={"center_x": 0.5, "top": 0.54},
        )
        self.ai_page.add_widget(self.ai_key_input)

        self.ai_save_key_button = Button(
            text="SAVE KEY TO AVA",
            font_name=FONT_NAME,
            font_size=dp(12),
            size_hint=(None, None),
            size=(dp(170), dp(42)),
            pos_hint={"center_x": 0.5, "top": 0.45},
            background_normal="",
            background_down="",
            background_color=(0.25, 0.08, 0.42, 0.9),
        )
        self.ai_page.add_widget(self.ai_save_key_button)

        self.ai_ask_button = Button(
            text="ASK AVA",
            font_name=FONT_NAME,
            font_size=dp(14),
            size_hint=(None, None),
            size=(dp(145), dp(48)),
            pos_hint={"center_x": 0.5, "top": 0.34},
            background_normal="",
            background_down="",
            background_color=(0.45, 0.12, 0.75, 0.9),
        )
        self.ai_page.add_widget(self.ai_ask_button)

        self.ai_back_button = Button(
            text="BACK",
            font_name=FONT_NAME,
            font_size=dp(13),
            size_hint=(None, None),
            size=(dp(110), dp(44)),
            pos_hint={"center_x": 0.5, "top": 0.16},
            background_normal="",
            background_down="",
            background_color=(0.18, 0.18, 0.22, 0.9),
        )
        self.ai_page.add_widget(self.ai_back_button)

        self.ai_save_key_button.bind(on_release=self.save_gapgpt_key)
        self.ai_ask_button.bind(on_release=self.ask_ava_question)
        self.ai_back_button.bind(on_release=self.back_to_settings)

        self.root_layout.add_widget(self.ai_page)
        self.ai_page.opacity = 0
        self.ai_page.disabled = True

    def _ava_ai_button_released(self, *_):
        Clock.schedule_once(self.show_ava_ai, 0)

    def show_ava_ai(self, *_):
        self.connect_button.opacity = 0
        self.connect_button.disabled = True

        for page_name in (
            "finding_page",
            "home_page",
            "games_page",
            "math_page",
            "logic_page",
            "settings_page",
            "display_page",
            "network_page",
        ):
            page = getattr(self, page_name, None)
            if page is not None:
                page.opacity = 0
                page.disabled = True

        self.ai_page.opacity = 1
        self.ai_page.disabled = False
        self.root_layout.remove_widget(self.ai_page)
        self.root_layout.add_widget(self.ai_page)
        self.ai_status_label.text = "OFFLINE Q&A READY"
        self.add_log("AVA AI PAGE OPENED")

    @staticmethod
    def _offline_ava_answer(question):
        q = " ".join(str(question).strip().lower().split())
        q = q.replace("?", "").replace("’", "'")

        answers = {
            "who is your developer": "MY DEVELOPER IS ALI. HE IS 15 YEARS OLD. HE BUILT ME.",
            "who built you": "ALI BUILT ME. HE IS 15 YEARS OLD.",
            "who made you": "ALI MADE ME. HE IS 15 YEARS OLD.",
            "what is your name": "MY NAME IS AVA.",
            "who are you": "I AM AVA, A SMALL ROBOT BUILT BY ALI.",
            "how old is your developer": "MY DEVELOPER IS 15 YEARS OLD.",
            "are you happy": "YES! I AM HAPPY!",
            "what can you do": "I CAN CONNECT, SHOW WEATHER, AND ANSWER QUESTIONS.",
            "what is your purpose": "I WAS BUILT TO BE A COMPANION AND TO HELP ALI.",
            "where were you built": "I WAS BUILT BY ALI.",
        }

        return answers.get(q)

    def _send_ava_oled_message(self, answer):
        clean = " ".join(str(answer).replace("|", " ").split())
        clean = clean[:300]
        sent = self.ble.write_data("OLED_MESSAGE|" + clean)
        self.add_log(f"AVA OLED ANSWER | sent={sent}")
        return sent

    def save_gapgpt_key(self, *_):
        api_key = self.ai_key_input.text.strip()

        if not api_key:
            self.ai_status_label.text = "ENTER GAPGPT KEY"
            self.add_log("GAPGPT KEY SAVE FAILED: EMPTY KEY")
            return

        if "|" in api_key or "\n" in api_key or "\r" in api_key:
            self.ai_status_label.text = "INVALID API KEY"
            self.add_log("GAPGPT KEY SAVE FAILED: INVALID CHARACTERS")
            return

        if not self.ble.connected or not self.ble.ready:
            self.ai_status_label.text = "AVA BLE NOT READY"
            self.add_log("GAPGPT KEY SAVE FAILED: BLE NOT READY")
            return

        sent = self.ble.write_command("apikey|" + api_key)

        if sent:
            self.ai_status_label.text = "GAPGPT KEY SENT TO AVA"
            self.add_log("GAPGPT KEY COMMAND SENT; WAITING FOR AVA CONFIRMATION")
            self.ai_key_input.text = ""
        else:
            self.ai_status_label.text = "KEY SAVE FAILED"
            self.add_log("GAPGPT KEY SEND FAILED")

    def ask_ava_question(self, *_):
        question = self.ai_question_input.text.strip()
        if not question:
            self.ai_status_label.text = "ENTER A QUESTION"
            return

        self.ai_status_label.text = "SENDING TO AVA..."
        self.ai_ask_button.disabled = True

        sent = self.ble.write_command("ask|" + question)

        if sent:
            self.ai_status_label.text = "AVA IS THINKING..."
            self.add_log(f"AI QUESTION -> AVA | sent={sent}")
            self.ai_question_input.text = ""
        else:
            self.ai_status_label.text = "AI SEND FAILED"
            self.add_log("AI QUESTION SEND FAILED")

        self.ai_ask_button.disabled = False

    def _ask_online_worker(self, question, gapgpt_key):
        try:
            checks = check_available_providers(
                gapgpt_key=gapgpt_key,
            )

            self._log_ai_provider_status(checks)

            selected = None

            for provider in checks:
                if not provider["available"]:
                    continue

                if provider["kind"] == "gapgpt" and gapgpt_key:
                    selected = provider
                    break

            if selected is None:
                raise RuntimeError(
                    "No usable AI provider is currently available."
                )

            answer = ask_provider(
                selected,
                question,
                gapgpt_key,
            )

            Clock.schedule_once(
                lambda *_: self._finish_ai_answer(
                    answer,
                    selected["name"],
                ),
                0,
            )

        except Exception as exc:
            message = str(exc)
            Clock.schedule_once(
                lambda *_: self._finish_ai_error(message),
                0,
            )

    def _log_ai_provider_status(self, checks):
        for provider in checks:
            self.add_log(
                f"AI PROVIDER CHECK | {provider['name']} | "
                f"HTTP={provider['status']} | "
                f"AVAILABLE={provider['available']}"
            )

    def _finish_ai_answer(self, answer, provider_name="AI"):
        self.ai_status_label.text = f"{provider_name.upper()} ANSWER READY"
        self.ai_ask_button.disabled = False
        self.add_log(f"AVA AI PROVIDER USED | {provider_name}")
        self._send_ava_oled_message(answer)

    def _finish_ai_error(self, error):
        self.ai_status_label.text = "AI CONNECTION FAILED"
        self.ai_ask_button.disabled = False
        self.add_log(f"AVA AI ERROR | {error}")

    def _ava_network_button_released(self, *_):
        Clock.schedule_once(self.show_ava_network, 0)

    def network_fields_visible(self, visible):
        opacity = 1 if visible else 0
        disabled = not visible

        self.network_ssid_input.opacity = opacity
        self.network_ssid_input.disabled = disabled
        self.network_password_input.opacity = opacity
        self.network_password_input.disabled = disabled
        self.network_connect_button.opacity = opacity
        self.network_connect_button.disabled = disabled

    def request_ava_network_status(self):
        if not self.ble.connected or not self.ble.ready:
            self.network_status_label.text = "AVA BLE NOT READY"
            self.network_ssid_label.text = ""
            self.network_fields_visible(False)
            self.add_log("AVA NETWORK STATUS REQUEST FAILED: BLE NOT READY")
            return False

        self.network_status_label.text = "CHECKING AVA NETWORK..."
        self.network_ssid_label.text = ""
        self.network_fields_visible(False)

        sent = self.ble.write_data("WIFI_STATUS_REQUEST")
        self.add_log(f"AVA NETWORK STATUS REQUEST | sent={sent}")
        return sent

    def show_ava_network(self, *_):
        self.connect_button.opacity = 0
        self.connect_button.disabled = True

        for page_name in (
            "finding_page",
            "home_page",
            "games_page",
            "math_page",
            "logic_page",
            "settings_page",
            "display_page",
            "ai_page",
        ):
            page = getattr(self, page_name, None)
            if page is not None:
                page.opacity = 0
                page.disabled = True

        self.network_page.opacity = 1
        self.network_page.disabled = False

        self.root_layout.remove_widget(self.network_page)
        self.root_layout.add_widget(self.network_page)

        self.network_status_label.text = "CHECKING AVA NETWORK..."
        self.network_ssid_label.text = ""
        self.network_fields_visible(False)

        self.request_ava_network_status()
        self.add_log("AVA NETWORK PAGE OPENED")

    def connect_ava_network(self, *_):
        ssid = self.network_ssid_input.text.strip()
        password = self.network_password_input.text

        if not ssid:
            self.network_status_label.text = "ENTER SSID"
            self.add_log("AVA NETWORK CONNECT: SSID EMPTY")
            return

        self.network_status_label.text = "CONNECTING AVA..."
        self.network_ssid_label.text = f"NETWORK   {ssid}"
        self.network_fields_visible(False)

        payload = f"WIFI_CONNECT|{ssid}|{password}"
        sent = self.ble.write_data(payload)

        self.add_log(
            f"AVA NETWORK CONNECT REQUEST | sent={sent} | SSID={ssid}"
        )

        if not sent:
            self.network_status_label.text = "CONNECT SEND FAILED"
            self.network_fields_visible(True)

    def show_settings(self, *_):
        self.connect_button.opacity = 0
        self.connect_button.disabled = True
        
        self.finding_page.opacity = 0
        self.finding_page.disabled = True

        self.home_page.opacity = 0
        self.home_page.disabled = True

        self.games_page.opacity = 0
        self.games_page.disabled = True

        self.math_page.opacity = 0
        self.math_page.disabled = True

        self.logic_page.opacity = 0
        self.logic_page.disabled = True

        self.settings_page.opacity = 1
        self.settings_page.disabled = False
        self._hide_display_page()
        self.network_page.opacity = 0
        self.network_page.disabled = True

        # Keep SETTINGS above every other page so its buttons receive touches.
        self.root_layout.remove_widget(self.settings_page)
        self.root_layout.add_widget(self.settings_page)

        self._send_display_data("SETTINGS_ENTER")

    def _ota_status_changed(self, message):
        self.home_update_status.text = str(message)[:90]
        self.home_update_button.disabled = "CHECKING" in str(message) or "DOWNLOADING" in str(message)

    # ====================================================
    # AVA HOME
    # ====================================================

    def show_ava_home(self, *_):

        self.connect_button.opacity = 0
        self.connect_button.disabled = True
        
        self.finding_page.opacity = 0
        self.finding_page.disabled = True

        self.games_page.opacity = 0
        self.games_page.disabled = True

        self.math_page.opacity = 0
        self.math_page.disabled = True

        self.logic_page.opacity = 0
        self.logic_page.disabled = True

        self.settings_page.opacity = 0
        self.settings_page.disabled = True
        self._hide_display_page()
        self.network_page.opacity = 0
        self.network_page.disabled = True
        self.ai_page.opacity = 0
        self.ai_page.disabled = True
        self._send_display_data("SETTINGS_EXIT")

        try:
            sent = self.ble.write_command("MY_GAMES_EXIT")
            self.add_log(
                f"MY GAMES EXIT -> MY_GAMES_EXIT | sent={sent}"
            )
        except Exception as exc:
            self.add_log(
                f"MY GAMES EXIT ERROR -> {exc}"
            )

        self.home_page.opacity = 1
        self.home_page.disabled = False
        
        self.home_games_button.disabled = False
        self.home_settings_button.disabled = False
        
        self.root_layout.remove_widget(self.home_page)
        self.root_layout.add_widget(self.home_page)

    # ========================================================
     # LOG / UI STATE
     # ========================================================

    def add_log(self, message):

        upper = str(
            message
        ).upper()

        # ----------------------------------------------------
        # AVA FOUND
        # ----------------------------------------------------

        if "AVA FOUND" in upper:

            self.ava_name_label.text = str(
                self.ble.found_name
                or AVA_NAME
            )

            self.finding_label.text = (
                "AVA FOUND"
            )

            self.ava_name_label.opacity = 1

            self.connect_button.opacity = 1
            self.connect_button.disabled = False

        # ----------------------------------------------------
        # CONNECTION REQUEST
        # ----------------------------------------------------

        if "GATT CONNECTION REQUESTED" in upper:

            self.finding_label.text = (
                "Connecting to AVA"
            )

            self.connect_button.disabled = True

        # ----------------------------------------------------
        # CONNECTED
        # ----------------------------------------------------

        if "GATT CONNECTED" in upper:

            self.finding_label.text = (
                "AVA CONNECTED"
            )

            self.show_ava_home()
        # ----------------------------------------------------
        # RETRY
        # ----------------------------------------------------

        if "GATT RETRY REQUESTED" in upper:

            self.finding_label.text = (
                "Retrying AVA"
            )

        # ----------------------------------------------------
        # READY
        # ----------------------------------------------------
        if "AVA READY" in upper:

            self.show_ava_home()

        # ----------------------------------------------------
        # DISCONNECTED
        # ----------------------------------------------------
        if "GATT DISCONNECTED" in upper:

            self.finding_page.opacity = 1
            self.finding_page.disabled = False

            self.home_page.opacity = 0
            self.home_page.disabled = True

            self.settings_page.opacity = 0
            self.settings_page.disabled = True

            self.games_page.opacity = 0
            self.games_page.disabled = True

            self.math_page.opacity = 0
            self.math_page.disabled = True

            self.logic_page.opacity = 0
            self.logic_page.disabled = True

            self.finding_label.text = (
            "Finding AVA"
            )

            self.connect_button.disabled = False

            self.ava_name_label.opacity = 0
            self.connect_button.opacity = 0


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    try:
        startup_log("MAIN ENTRY: installing Tic-Tac-Toe extension.")
        install_tictactoe(AvaPetApp, FONT_NAME)
        startup_log("MAIN ENTRY: Tic-Tac-Toe extension installed.")

        startup_log("MAIN ENTRY: installing AVA Chat extension.")
        install_ava_chat(AvaPetApp, FONT_NAME)
        startup_log("MAIN ENTRY: AVA Chat extension installed.")

        startup_log("MAIN ENTRY: starting Kivy App.run().")
        AvaPetApp().run()
        startup_log("MAIN ENTRY: App.run() returned normally.")
    except BaseException as exc:
        startup_log_exception("main entry / App.run", type(exc), exc, exc.__traceback__)
        raise