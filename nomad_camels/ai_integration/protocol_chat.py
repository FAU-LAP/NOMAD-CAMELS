"""Chat window in which an AI of the user's choice writes measurement protocols.

The AI answers with text and, when it delivers a protocol, with the protocol as
JSON in the `.cprot` format. CAMELS loads it the same way as the "import"
button, so the user can check it in the protocol editor before running it.
"""

import copy
import html
import json
import re

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QWidget,
)

from nomad_camels.ai_integration import ai_communication, ai_login
from nomad_camels.utility import load_save_functions, variables_handling

# Tested with load_protocols_dict and the protocol editor. The channel names are
# placeholders, the AI gets the real ones in the system prompt.
EXAMPLE_PROTOCOL = {
    "name": "IV_sweep_example",
    "description": "IV curve from 0 V to V_max, stops early near the current limit.",
    "variables": {"V_max": 1.0, "I_limit": 0.001, "points": 51},
    "loop_steps": [
        {
            "step_type": "Set Channels",
            "name": "Set_compliance",
            "full_name": "Set Channels (Set_compliance)",
            "channels_values": {"Channels": ["smu_compliance"], "Values": ["I_limit"]},
        },
        {
            "step_type": "For Loop",
            "name": "Sweep",
            "full_name": "For Loop (Sweep)",
            "loop_type": "start - stop",
            "start_val": "0",
            "stop_val": "V_max",
            "n_points": "points",
            "sweep_mode": "linear",
            "include_end_points": True,
            "children": [
                {
                    "step_type": "Set Channels",
                    "name": "Set_V",
                    "full_name": "Set Channels (Set_V)",
                    "channels_values": {"Channels": ["smu_setV"], "Values": ["Sweep_Value"]},
                },
                {
                    "step_type": "Wait",
                    "name": "Settle",
                    "full_name": "Wait (Settle)",
                    "wait_time": 0.2,
                },
                {
                    "step_type": "Read Channels",
                    "name": "Read_IV",
                    "full_name": "Read Channels (Read_IV)",
                    "channel_list": ["smu_mesI", "smu_mesV"],
                    "read_variables": True,
                },
                {
                    "step_type": "If",
                    "name": "Near_limit",
                    "full_name": "If (Near_limit)",
                    "condition": "abs(smu_mesI) >= 0.9*I_limit",
                    "break_loop": True,
                    "children": [
                        {
                            "step_type": "If_Sub",
                            "name": "Near_limit_abs(smu_mesI) >= 0.9*I_limit",
                            "full_name": "If_Sub (Near_limit_abs(smu_mesI) >= 0.9*I_limit)",
                            "children": [],
                        }
                    ],
                },
            ],
        },
        {
            "step_type": "Set Channels",
            "name": "Back_to_0V",
            "full_name": "Set Channels (Back_to_0V)",
            "channels_values": {"Channels": ["smu_setV"], "Values": ["0"]},
        },
    ],
    "plots": [
        {
            "plt_type": "X-Y plot",
            "name": "IV",
            "title": "IV curve",
            "x_axis": "smu_mesV",
            "y_axes": {"formula": ["smu_mesI"], "axis": ["left"]},
            "xlabel": "Voltage (V)",
            "ylabel": "Current (A)",
        }
    ],
    "filename": "IV_{time}",
}

INSTRUCTIONS = """You help users of NOMAD-CAMELS, a measurement software for experimental physics, to design measurement protocols.

How to work:
- Think about the physics of the measurement. If important information is missing (what the sample or device is, safe limits such as maximum voltage, current or power, which instrument to use), ask short questions first instead of guessing.
- Use only the channels listed under "Available channels". Channels marked "set and read" can be set, all channels can be read. Never invent channel names.
- Make protocols safe: set protective limits (e.g. a current compliance) before applying a signal, stay within the limits the user gives, and end in a safe state (e.g. voltage back to 0).
- Where it helps, let the protocol react to measured values: read channels with "read_variables": true, then use an "If" step (with "break_loop" or "end_protocol") or a "While Loop".
- When you deliver a protocol, explain it in a few sentences and add the complete protocol as JSON in one code block (```json ... ```). Only one JSON block per answer. When the user asks for changes, deliver the complete changed protocol again.

Protocol JSON:
- Top level: "name" (letters, digits and underscores), "description", "variables" (protocol variables with start values, the user can change them before a run; use them for parameters such as start and stop values, limits, number of points), "loop_steps" (list of steps), "plots" (optional), "filename" (optional, e.g. "IV_{time}").
- Every step has "step_type", "name" (unique, letters, digits and underscores) and "full_name", which must be exactly "<step_type> (<name>)". Steps that contain other steps have "children" (a list of steps).
- Values and conditions are Python expressions written as strings. They may use numbers, protocol variables, channel names (after the channel was read) and numpy as np.

Step types:
- "Set Channels": "channels_values": {"Channels": [channel names], "Values": [expressions]}.
- "Read Channels": "channel_list": [channel names], "read_variables": true.
- "Wait": "wait_time": seconds as a number.
- "Set Variables": "variables_values": {"Variable": [names], "Value": [expressions]}. The variables must exist in "variables".
- "For Loop": "loop_type": "start - stop" (or "start - min - max - stop" to sweep from start to min to max to stop, e.g. for hysteresis), "start_val", "stop_val", "min_val", "max_val", "n_points" (expressions as strings), "sweep_mode": "linear" or "logarithmic", "include_end_points": true, "children". Inside the loop, "<name>_Value" is the current value and "<name>_Count" the index.
- "While Loop": "condition", "children". Runs as long as the condition is true; "<name>_Count" counts the iterations.
- "If": "condition" and "children" with exactly one step {"step_type": "If_Sub", "name": "<name of the If step>_<condition>", "full_name": "If_Sub (<name of the If step>_<condition>)", "children": [steps done when the condition is true]}. "break_loop": true leaves the surrounding loop after these steps, "end_protocol": true ends the protocol after these steps.

Plots (optional): a list like [{"plt_type": "X-Y plot", "name": "...", "title": "...", "x_axis": "<channel or expression>", "y_axes": {"formula": ["<channel or expression>"], "axis": ["left"]}, "xlabel": "...", "ylabel": "..."}]. Only plot channels that the protocol reads."""


def describe_channels():
    """Lists the channels of the installed instruments for the AI."""
    if not variables_handling.channels:
        return (
            'No instruments are installed yet. Tell the user to add instruments '
            'with "Manage Instruments" first.'
        )
    lines = []
    for name, channel in sorted(variables_handling.channels.items()):
        kind = "set and read" if channel.output else "read only"
        info = f"- {name} ({kind}, instrument {channel.device}"
        if channel.metadata:
            info += ", " + ", ".join(f"{k}: {v}" for k, v in channel.metadata.items())
        lines.append(info + ")")
    return "\n".join(lines)


def make_system_prompt():
    """Instructions, example, available channels and protocol names in use."""
    used = ", ".join(sorted(variables_handling.protocols)) or "none"
    return (
        INSTRUCTIONS
        + "\n\nExample (the channel names are placeholders):\n```json\n"
        + json.dumps(EXAMPLE_PROTOCOL, indent=1)
        + "\n```\n\nAvailable channels:\n"
        + describe_channels()
        + f"\n\nProtocol names already in use: {used}"
    )


JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def split_answer(answer):
    """Splits the AI's answer into the text to show and the JSON of the
    protocol (the last JSON block), which is None if there is none."""
    blocks = JSON_BLOCK.findall(answer)
    if blocks:
        return JSON_BLOCK.sub("(protocol)", answer).strip(), blocks[-1]
    # a pasted answer may have lost the ``` marks: take the text from the first
    # "{" to the last "}" if it looks like a protocol
    start, end = answer.find("{"), answer.rfind("}")
    if start != -1 and end > start and '"loop_steps"' in answer[start:end]:
        text = answer[:start] + "(protocol)" + answer[end + 1 :]
        return text.strip(), answer[start : end + 1]
    return answer.strip(), None


def complete_steps(steps):
    """Fills in "name" and "full_name" if the AI left them out."""
    for step in steps:
        step.setdefault("name", step["step_type"].replace(" ", "_"))
        step.setdefault("full_name", f'{step["step_type"]} ({step["name"]})')
        complete_steps(step.get("children", []))


def unique_name(name):
    """Makes a valid protocol name that is not in use yet."""
    name = re.sub(r"\W", "_", name or "AI_protocol")
    new_name, i = name, 2
    while new_name in variables_handling.protocols:
        new_name = f"{name}_{i}"
        i += 1
    return new_name


def load_protocol(data):
    """Builds a CAMELS protocol from the AI's JSON, like the "import" button."""
    data = copy.deepcopy(data)
    complete_steps(data.get("loop_steps", []))
    name = unique_name(data.get("name"))
    prot_dict = {}
    load_save_functions.load_protocols_dict({name: data}, prot_dict)
    return prot_dict[name]


class AIWorker(QThread):
    """Sends the conversation to the AI in the background, so CAMELS does not
    freeze while the AI is thinking."""

    answer_ready = Signal(str)
    failed = Signal(str)

    def __init__(self, messages, system):
        super().__init__()
        self.messages = messages
        self.system = system

    def run(self):
        try:
            self.answer_ready.emit(ai_communication.ask(self.messages, self.system))
        except Exception as e:
            self.failed.emit(str(e))


class ProtocolChat(QWidget):
    """Chat window: the user describes a measurement, the AI asks questions
    and writes the protocol, which then opens in the protocol editor."""

    protocol_ready = Signal(object)
    logged_out = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Window)
        self.setWindowTitle("AI protocol assistant - NOMAD CAMELS")
        self.resize(600, 700)
        self.messages = []
        self.protocol_data = None
        self.note_for_ai = ""
        self.worker = None

        self.label_ai = QLabel()
        self.comboBox_model = QComboBox()
        self.comboBox_model.setToolTip("Model used for the next message")
        self.comboBox_model.currentTextChanged.connect(self.change_model)
        self.pushButton_switch = QPushButton("Switch AI")
        self.pushButton_switch.setToolTip(
            "Log in to another AI provider; the conversation continues with it"
        )
        self.pushButton_switch.clicked.connect(self.switch_ai)
        self.pushButton_logout = QPushButton("Log out")
        self.pushButton_logout.clicked.connect(self.logout)
        self.text_chat = QTextBrowser()
        self.pushButton_open = QPushButton("Open in protocol editor")
        self.pushButton_open.setEnabled(False)
        self.pushButton_open.clicked.connect(self.open_protocol)
        self.lineEdit_message = QLineEdit()
        self.lineEdit_message.setPlaceholderText(
            "Describe your measurement, e.g. IV curve of a diode, max 1 mA"
        )
        self.lineEdit_message.returnPressed.connect(self.send)
        self.pushButton_send = QPushButton("Send")
        self.pushButton_send.clicked.connect(self.send)

        header = QHBoxLayout()
        header.addWidget(self.label_ai)
        header.addWidget(self.comboBox_model, 1)
        header.addWidget(self.pushButton_switch)
        header.addWidget(self.pushButton_logout)

        layout = QGridLayout(self)
        layout.addLayout(header, 0, 0, 1, 2)
        layout.addWidget(self.text_chat, 1, 0, 1, 2)
        layout.addWidget(self.pushButton_open, 2, 0, 1, 2)
        layout.addWidget(self.lineEdit_message, 3, 0)
        layout.addWidget(self.pushButton_send, 3, 1)

        self.show_ai()
        self.show_message(
            "CAMELS",
            "Describe the measurement you want to do. The AI asks if it needs "
            "more information and then writes the protocol.",
        )

    def show_ai(self):
        """Shows the current AI provider and its models in the header."""
        manual = ai_communication.is_manual()
        self.label_ai.setText(
            ai_communication.provider if manual else f"{ai_communication.provider}, model:"
        )
        self.comboBox_model.setHidden(manual)
        self.comboBox_model.blockSignals(True)
        self.comboBox_model.clear()
        self.comboBox_model.addItems(ai_communication.models or [ai_communication.model])
        self.comboBox_model.setCurrentText(ai_communication.model)
        self.comboBox_model.blockSignals(False)

    def change_model(self, model):
        """The next message goes to the chosen model; it is also saved as the
        default for the next login."""
        if not model:
            return
        ai_communication.model = model
        variables_handling.preferences["AI_model"] = model
        load_save_functions.save_preferences(variables_handling.preferences)

    def switch_ai(self):
        """Opens the AI login for another provider. If the user cancels, the
        current AI stays. The conversation continues with the new AI."""
        old_login = ai_communication.get_login()
        if not ai_login.login_to_ai(self):
            ai_communication.set_login(old_login)
            return
        load_save_functions.save_preferences(variables_handling.preferences)
        self.show_ai()
        self.show_message(
            "CAMELS",
            f"Switched to {ai_communication.provider}, model "
            f"{ai_communication.model}. The conversation continues.",
        )

    def show_message(self, who, text):
        text = html.escape(text).replace("\n", "<br>")
        self.text_chat.append(f"<p><b>{html.escape(who)}:</b><br>{text}</p>")

    def set_waiting(self, waiting):
        self.lineEdit_message.setEnabled(not waiting)
        self.pushButton_send.setEnabled(not waiting)
        self.comboBox_model.setEnabled(not waiting)
        self.pushButton_switch.setEnabled(not waiting)
        self.pushButton_logout.setEnabled(not waiting)
        self.pushButton_send.setText("AI is thinking..." if waiting else "Send")

    def send(self):
        text = self.lineEdit_message.text().strip()
        if not text or self.worker is not None:
            return
        self.lineEdit_message.clear()
        self.show_message("You", text)
        self.messages.append({"role": "user", "content": self.note_for_ai + text})
        self.note_for_ai = ""
        if ai_communication.is_manual():
            self.ask_by_copy_and_paste()
            return
        self.set_waiting(True)
        self.worker = AIWorker(list(self.messages), make_system_prompt())
        self.worker.answer_ready.connect(self.receive)
        self.worker.failed.connect(self.request_failed)
        self.worker.finished.connect(self.worker_done)
        self.worker.start()

    def ask_by_copy_and_paste(self):
        """Puts the whole request on the clipboard and lets the user paste the
        answer from an AI chat website. The answer is then handled like one
        from an API."""
        QApplication.clipboard().setText(
            ai_communication.make_manual_text(self.messages, make_system_prompt())
        )
        answer, ok = QInputDialog.getMultiLineText(
            self,
            "Paste the AI's answer - NOMAD CAMELS",
            "The request is on your clipboard. Paste it into an AI chat website\n"
            "(e.g. claude.ai, chatgpt.com or gemini.google.com), then copy the\n"
            "AI's whole answer (with its copy button) and paste it here:",
        )
        if ok and answer.strip():
            self.receive(answer)
        else:
            self.request_failed("No answer was pasted.")

    def worker_done(self):
        self.worker = None
        self.set_waiting(False)
        self.lineEdit_message.setFocus()

    def receive(self, answer):
        self.messages.append({"role": "assistant", "content": answer})
        text, json_text = split_answer(answer)
        self.show_message("AI", text)
        if json_text is None:
            return
        try:
            data = json.loads(json_text)
            name = load_protocol(data).name
        except Exception as e:
            # the AI gets the error with the user's next message
            self.note_for_ai = f"(CAMELS could not load your last protocol: {e})\n"
            self.show_message(
                "CAMELS",
                f"Could not load the protocol: {e}\n"
                'Write for example "please fix it", and the AI gets this error.',
            )
            return
        self.protocol_data = data
        self.pushButton_open.setEnabled(True)
        self.show_message(
            "CAMELS",
            f'Protocol "{name}" is ready. Click "Open in protocol editor" to check it.',
        )

    def request_failed(self, error):
        # the AI never got the last message, so take it out of the conversation
        self.messages.pop()
        self.show_message(
            "CAMELS", f"The request failed, your last message was not sent:\n{error}"
        )

    def open_protocol(self):
        """Builds a fresh protocol each time, so it can be opened again."""
        if self.protocol_data is not None:
            self.protocol_ready.emit(load_protocol(self.protocol_data))

    def logout(self):
        ai_communication.logout()
        self.logged_out.emit()
        self.close()
