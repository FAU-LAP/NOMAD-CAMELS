"""Communication with an AI provider (Claude, ChatGPT, Gemini or a local model).

The API key is only kept in memory, like the NOMAD token in
`nomad_communication`, and never written to a file.
"""

import requests

# "format" is the request format the provider understands: "anthropic" for
# Claude, "openai" for the others. Gemini and local servers such as Ollama or
# LM Studio also understand the OpenAI format.
providers = {
    "Claude (Anthropic)": {
        "url": "https://api.anthropic.com/v1",
        "format": "anthropic",
        "key_page": "https://console.anthropic.com/settings/keys",
        "custom_url": False,
    },
    "ChatGPT (OpenAI)": {
        "url": "https://api.openai.com/v1",
        "format": "openai",
        "key_page": "https://platform.openai.com/api-keys",
        "custom_url": False,
    },
    "Gemini (Google)": {
        "url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "format": "openai",
        "key_page": "https://aistudio.google.com/app/apikey",
        "custom_url": False,
    },
    "Local or other (OpenAI-compatible)": {
        "url": "http://localhost:11434/v1",
        "format": "openai",
        "key_page": "",
        "custom_url": True,
    },
    # no API: CAMELS puts the request on the clipboard, the user pastes it into
    # an AI chat website and pastes the answer back
    "Copy and paste (any AI chat website)": {
        "url": "",
        "format": "manual",
        "key_page": "",
        "custom_url": False,
    },
}

# The current login, only in memory
provider = ""
ai_url = ""
api_key = ""
model = ""
models = []
# keys entered in this session, per provider, so switching back needs no new key
api_keys = {}


def make_headers(provider_name, key):
    """Returns the HTTP headers with the API key in the form the provider expects."""
    if providers[provider_name]["format"] == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if key:
        return {"Authorization": f"Bearer {key}"}
    return {}


def check_response(response, fail_info=""):
    """Raises an Exception with the provider's error message if the request failed."""
    if response.status_code != 200:
        try:
            info = response.json()
        except ValueError:
            info = response.text
        raise Exception(f"{fail_info}\n{info}")


def get_models(provider_name, key, base_url):
    """Asks the provider which models the key can use. This also tests the key."""
    params = None
    if providers[provider_name]["format"] == "anthropic":
        params = {"limit": 1000}
    response = requests.get(
        f"{base_url}/models",
        headers=make_headers(provider_name, key),
        params=params,
        timeout=10,
    )
    check_response(response, "Could not connect to the AI.")
    return sorted(m["id"].removeprefix("models/") for m in response.json()["data"])


def login(provider_name, key, base_url=None):
    """Tests the key and keeps the login in memory. Returns the available models."""
    global provider, ai_url, api_key, models
    base_url = (base_url or providers[provider_name]["url"]).rstrip("/")
    if is_manual(provider_name):
        new_models = []  # nothing to test, the user copies the text by hand
    else:
        new_models = get_models(provider_name, key, base_url)
    provider, ai_url, api_key, models = provider_name, base_url, key, new_models
    api_keys[provider_name] = key
    return new_models


def logout(forget_keys=True):
    """Forgets the login. With `forget_keys`, also all API keys of this session."""
    global provider, ai_url, api_key, model, models
    provider = ai_url = api_key = model = ""
    models = []
    if forget_keys:
        api_keys.clear()


def get_login():
    """Returns the current login, to restore it later with `set_login`."""
    return provider, ai_url, api_key, model, list(models)


def set_login(login_state):
    """Restores a login returned by `get_login`."""
    global provider, ai_url, api_key, model, models
    provider, ai_url, api_key, model, models = login_state


def is_logged_in():
    return bool(provider)


def is_manual(provider_name=None):
    """True for the copy-and-paste provider (no API)."""
    name = provider_name or provider
    return name in providers and providers[name]["format"] == "manual"


def make_manual_text(messages, system=""):
    """The whole request as one text, to paste into an AI chat website."""
    text = system + "\n\nConversation so far:\n"
    for message in messages:
        who = "User" if message["role"] == "user" else "You (the AI)"
        text += f"\n{who}:\n{message['content']}\n"
    return text + "\nAnswer the user's last message."


def ask(messages, system="", max_tokens=8192):
    """Sends a conversation to the AI and returns its answer as text.

    Parameters
    ----------
    messages : list of dict
        The conversation, oldest first, e.g.
        [{"role": "user", "content": "IV curve of a diode"}].
        The roles are "user" and "assistant".
    system : str
        Instructions for the AI that come before the conversation.
    max_tokens : int
        Maximum length of the answer (only used by Claude).
    """
    if not is_logged_in():
        raise Exception("Not logged in to an AI.")
    headers = make_headers(provider, api_key)
    if providers[provider]["format"] == "anthropic":
        body = {"model": model, "max_tokens": max_tokens, "messages": messages}
        if system:
            body["system"] = system
        response = requests.post(
            f"{ai_url}/messages", headers=headers, json=body, timeout=300
        )
        check_response(response, "The AI request failed.")
        content = response.json()["content"]
        return "".join(block["text"] for block in content if block["type"] == "text")
    if system:
        messages = [{"role": "system", "content": system}] + messages
    body = {"model": model, "messages": messages}
    response = requests.post(
        f"{ai_url}/chat/completions", headers=headers, json=body, timeout=300
    )
    check_response(response, "The AI request failed.")
    return response.json()["choices"][0]["message"]["content"]