"""Machine-readable help for the installed consumer client."""

from . import __version__


def capabilities():
    return {
        "client_version": __version__,
        "inventory": "The gateway lists current aliases, model kinds, and readiness.",
        "direct_requests": [
            "chat_completion", "generate_image", "edit_image", "describe_image", "speak", "transcribe",
        ],
        "image_prompt_enhancement": "Image methods accept enhance_prompt=True or False. Inventory advertises support per alias; unsupported aliases ignore the option.",
        "raw_opencode_sessions": {
            "method": "open_raw_session(alias, workspace=..., config_path=...)",
            "control": "Returns a raw OpenCode session with id, path, request(), and opencode.request().",
            "config": "Adds live gateway chat aliases to the consumer's OpenCode config without replacing its agents, plugins, or permissions.",
            "lifecycle": "The consumer owns OpenCode API calls; close() stops the server and preserves the session.",
        },
        "managed_sessions": {
            "requires": "OpenCode installed on the consumer machine",
            "methods": ["open_session", "attach_session", "send", "messages", "close"],
            "tools": "Selected read, write, edit, glob, and grep tools run in the consumer workspace.",
            "instructions": "Session-specific OpenCode instruction entries persist across turns, restarts, and compaction; open_session and attach_session verify the entry or fail.",
            "check_installed_opencode": "Call client.opencode_support() or atrium opencode-support.",
            "turn_controls": {
                "effort": ["low", "medium", "high", "xhigh"],
                "reasoning_budget_tokens": "-1 is unlimited; 0 or greater sets a token limit",
                "default": "Omitted fields use the gateway alias settings.",
                "scope": "Each send() turn, including its tool-call continuations; model support varies.",
            },
        },
    }
