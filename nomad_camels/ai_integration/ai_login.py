"""Dialog to log in to an AI provider, built like the NOMAD login."""

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
)

from nomad_camels.ai_integration import ai_communication
from nomad_camels.utility import variables_handling
from nomad_camels.ui_widgets.warn_popup import WarnPopup


class AILoginDialog(QDialog):
    """Asks for the AI provider and the API key, tests the key and lets the
    user choose a model. Provider, model and URL are saved in the
    preferences, the key only in memory."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AI login - NOMAD CAMELS")
        prefs = variables_handling.preferences
        self.models = []

        self.comboBox_provider = QComboBox()
        self.comboBox_provider.addItems(list(ai_communication.providers))
        if prefs.get("AI_provider") in ai_communication.providers:
            self.comboBox_provider.setCurrentText(prefs["AI_provider"])

        self.label_url = QLabel("Server URL:")
        self.lineEdit_url = QLineEdit(prefs.get("AI_URL", ""))

        self.lineEdit_key = QLineEdit()
        self.lineEdit_key.setEchoMode(QLineEdit.Password)
        self.lineEdit_key.setPlaceholderText("Paste your API key here")
        self.pushButton_key_page = QPushButton("Get an API key")
        self.pushButton_key_page.clicked.connect(self.open_key_page)

        self.pushButton_test = QPushButton("Test key and load models")
        self.pushButton_test.clicked.connect(self.test_key)
        self.comboBox_model = QComboBox()
        self.comboBox_model.setEditable(True)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)

        layout = QGridLayout(self)
        layout.addWidget(QLabel("AI provider:"), 0, 0)
        layout.addWidget(self.comboBox_provider, 0, 1)
        layout.addWidget(self.label_url, 1, 0)
        layout.addWidget(self.lineEdit_url, 1, 1)
        self.label_key = QLabel("API key:")
        layout.addWidget(self.label_key, 2, 0)
        layout.addWidget(self.lineEdit_key, 2, 1)
        layout.addWidget(self.pushButton_key_page, 3, 1)
        layout.addWidget(self.pushButton_test, 4, 1)
        self.label_model = QLabel("Model:")
        layout.addWidget(self.label_model, 5, 0)
        layout.addWidget(self.comboBox_model, 5, 1)
        layout.addWidget(self.button_box, 6, 0, 1, 2)

        self.comboBox_provider.currentTextChanged.connect(self.change_provider)
        self.lineEdit_key.textChanged.connect(self.reset_login)
        self.lineEdit_url.textChanged.connect(self.reset_login)
        self.change_provider()
        if prefs.get("AI_model"):
            self.comboBox_model.setEditText(prefs["AI_model"])

    def provider_info(self):
        return ai_communication.providers[self.comboBox_provider.currentText()]

    def change_provider(self):
        """Shows the URL field only for local servers and the key button only
        where there is a key page."""
        info = self.provider_info()
        self.label_url.setHidden(not info["custom_url"])
        self.lineEdit_url.setHidden(not info["custom_url"])
        if info["custom_url"] and not self.lineEdit_url.text():
            self.lineEdit_url.setText(info["url"])
        self.pushButton_key_page.setHidden(not info["key_page"])
        # copy and paste needs no key and no model
        manual = info["format"] == "manual"
        for widget in [
            self.label_key,
            self.lineEdit_key,
            self.pushButton_test,
            self.label_model,
            self.comboBox_model,
        ]:
            widget.setHidden(manual)
        self.comboBox_model.clear()
        # a key entered earlier in this session is filled in again
        self.lineEdit_key.setText(
            ai_communication.api_keys.get(self.comboBox_provider.currentText(), "")
        )
        self.reset_login()

    def reset_login(self):
        """Provider, key or URL changed, so the last test no longer counts."""
        ai_communication.logout(forget_keys=False)
        self.models = []

    def open_key_page(self):
        variables_handling.open_link(self.provider_info()["key_page"])

    def get_url(self):
        info = self.provider_info()
        return self.lineEdit_url.text() if info["custom_url"] else info["url"]

    def test_key(self):
        """Logs in with the key and fills the model list. Returns True if it worked."""
        try:
            self.models = ai_communication.login(
                self.comboBox_provider.currentText(),
                self.lineEdit_key.text().strip(),
                self.get_url(),
            )
        except Exception as e:
            WarnPopup(self, text=str(e), title="AI login failed")
            return False
        current = self.comboBox_model.currentText()
        self.comboBox_model.clear()
        self.comboBox_model.addItems(self.models)
        if current in self.models:
            self.comboBox_model.setCurrentText(current)
        return True

    def accept(self):
        if not self.models and not self.test_key():
            return
        model = self.comboBox_model.currentText()
        if not model and not ai_communication.is_manual():
            WarnPopup(self, text="Choose a model first.", title="No model chosen")
            return
        ai_communication.model = model
        prefs = variables_handling.preferences
        prefs["AI_provider"] = self.comboBox_provider.currentText()
        prefs["AI_model"] = model
        prefs["AI_URL"] = self.lineEdit_url.text()
        super().accept()

    def reject(self):
        ai_communication.logout(forget_keys=False)
        super().reject()


def login_to_ai(parent=None):
    """Opens the AI login dialog. Returns True if the login worked."""
    dialog = AILoginDialog(parent)
    return dialog.exec() == QDialog.Accepted


def ensure_ai_login(parent=None):
    """Opens the AI login only if the user is not logged in yet.
    Returns True if the user is logged in afterwards."""
    if ai_communication.is_logged_in():
        return True
    return login_to_ai(parent)


if __name__ == "__main__":
    import sys

    app = QApplication(sys.argv)
    if login_to_ai():
        print("Logged in:", ai_communication.provider, ai_communication.model)
        print(
            ai_communication.ask(
                [{"role": "user", "content": "Say hello in five words."}]
            )
        )