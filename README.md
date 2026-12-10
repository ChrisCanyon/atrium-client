# Atrium client

## Named API keys and queues (0.5)

Ask the gateway operator to issue a separate named API key for each application.
After a key rotation, update the application credential; old keys receive HTTP 401.
Never put credentials in source control or use an operator/admin key for inference.

```powershell
atrium connect http://gateway.example:8025 --key-file ./private/app-key.txt
atrium whoami
```

`whoami` returns the name authenticated by the key. Sending a client-name header
does not change that identity. The gateway rotates queued clients round robin,
FIFO within each client, without interrupting running responses. Sharing a key
also shares one queue identity.

`chat_completion()` and CLI `chat` wait through valid queues without a default
client deadline. Pass `timeout=60` (or another number of seconds) if your app needs
one. HTTP 504 still reports stalled inference; queue time is excluded. Catch
`GatewayError` to inspect `status`, `code` and `retry_after`; no automatic retry
duplicates a request. Other helpers retain their explicit operation timeouts.

The gateway stores only key hashes in SQLite. The client necessarily retains the
raw credential in its user configuration or the key file you provide. These local
files are not encrypted by this package; protect them with OS access controls.

Install this command-line client to use an Atrium gateway from any working directory or project. The gateway owns model aliases, routing, and deployment settings; the client fetches the current inventory on each request.

## Install

Install from a release source checkout or the repository. If `pipx` is not installed, install it first with `py -m pip install --user pipx` and `py -m pipx ensurepath`, then open a new terminal.

```powershell
pipx install git+https://github.com/ChrisCanyon/atrium-client.git
```

For local development, run `python -m pip install -e .` from this directory. This package is distributed from the GitHub repository; the published Git commit is the version pip installs. Upgrade a pipx installation with `pipx upgrade atrium-client`. To import `AtriumClient` in another project's Python environment, install it there with `python -m pip install --upgrade git+https://github.com/ChrisCanyon/atrium-client.git`; pipx exposes the command without adding its Python module to other environments.

## Source and changes

`src/atrium_client/` is the one shipped implementation. `source-layout.json`
lists every package module, resource and test. The source boundary check rejects
undeclared files, generated build output, machine-specific paths and packaging
entry-point drift. Run it with `python scripts/check_source_truth.py`; CI runs it
with the tests on each pull request. Keep experiments on named branches and
remove retired files from the active tree when a change is promoted. See
`AGENTS.md` for the review and promotion rules.

## Connect

Ask the gateway operator to issue a named inference key specifically for your application. The key is never part of this repository. Run `atrium connect http://127.0.0.1:8021 --key-file ./private/app-key.txt`, or omit `--key-file` to enter that named key at the hidden prompt. Never copy an administrator or internal service key. From another machine, use the gateway's authenticated private route or a local SSH tunnel; the gateway normally binds to loopback.

`connect` stores the address and key in your user profile at `~/.config/atrium/client.json`. To supply settings without a saved file, set `ATRIUM_URL` and `ATRIUM_API_KEY` in the environment. Environment settings take precedence.

Local infrastructure scripts can instead set `ATRIUM_API_KEY_FILE` to a readable client-key file. Keep that file outside source control.

Check the connection with `atrium inventory`. The client cannot load or administer models. Use the cluster dashboard or operator CLI for that.

Managed conversations also need OpenCode **on the consumer machine**. Install the [OpenCode CLI](https://opencode.ai/v2/docs) with `npm install -g @opencode/cli`, or set `ATRIUM_OPENCODE_BINARY` to its executable path. The client starts an isolated local OpenCode server when the first managed session opens. Its model requests go to the configured gateway; its file and shell tools operate in the consumer's workspace. The gateway machine does not read the consumer's files.

## Commands

```powershell
atrium inventory
atrium capabilities
atrium models
atrium chat wizard "Hello"
atrium session wizard --workspace . --builtin grep --effort medium --reasoning-budget 2048
atrium run --alias wizard -- your-app.exe
atrium image-quick "a blue potion" .\potion.png
atrium describe-image .\scene.png
atrium speak "Welcome." .\welcome.wav
```

`inventory` reports the gateway's current aliases and readiness. `capabilities` reports what this installed client exposes, including managed-session turn controls; it does not need a gateway connection. `chat` sends one turn directly to the gateway. `session` opens an interactive local OpenCode conversation with selected built-in tools. `--effort` and `--reasoning-budget` apply to each interactive turn. An application with its own harness can use `run` to receive `OPENAI_BASE_URL`, `OPENAI_API_KEY`, and `OPENAI_MODEL`, then manage its own messages through the gateway's OpenAI-compatible API. `npc` runs the two-stage NPC dialogue helper. Run `atrium --help` and `atrium session --help` for all command options.

| Task | CLI | Python |
| --- | --- | --- |
| Discover live aliases | `inventory`, `models` | `inventory()`, `models()` |
| Discover client features | `capabilities` | `AtriumClient.capabilities()` |
| Chat through the gateway | `chat` | `chat_completion()` |
| Simple OpenCode session | `session` | `open_session()`, `attach_session()` |
| Raw OpenCode session | Python API | `open_raw_session()` |
| Generate images | `image`, `image-quick`, `image-detailed` | `generate_image()` |
| Edit an image | Python API | `edit_image()` with an editing-capable alias |
| Describe or read an image | `describe-image`, `read-image` | `describe_image()` |
| Synthesize or transcribe speech | `speak`, `transcribe` | `speak()`, `transcribe()` |
| Launch an OpenAI-compatible app | `run` | Use the gateway URL, key, and alias |
| Two-stage NPC dialogue | `npc` | CLI helper |

Python applications can use the same package directly:

```python
from atrium_client import AtriumClient

client = AtriumClient()
aliases = client.inventory()["aliases"]
reply = client.chat_completion("wizard", [{"role": "user", "content": "Hello"}])
png = client.generate_image("a blue potion", task="image-quick")
edited_png = client.edit_image("potion.png", "Make the potion green", model="image-detailed")
description = client.describe_image("scene.png")
spoken_wav = client.speak("Welcome to the village.")
transcript = client.transcribe("dialogue.m4a")
```

Methods with a task default use the current alias unless a `model` is supplied. Image editing requires an explicit editing-capable alias. `chat_completion` accepts the full message history and request settings for multi-turn applications.

`inventory()` includes `supports_edit` for image aliases. `edit_image()` accepts PNG, JPEG, or WebP bytes or a path (up to 10 MiB), a prompt, an editing-capable alias, and an optional `size` such as `1024x1024`. It returns PNG bytes. Generation and editing both load the selected model on demand when its machine is available.

To inspect an image service's prompt enhancement, use `generate_image_result()` or `edit_image_result()` with the same arguments. Each returns `{"image": png_bytes, "enhanced_prompt": text_or_none, "prompt_enhanced": bool_or_none}`. The prompt is present when the selected backend reports its rewritten prompt; `image-detailed` uses Qwen PE-T2I or PE-I2I and reports it. The existing `generate_image()` and `edit_image()` methods continue to return PNG bytes.

`image-detailed` enables prompt enhancement by default. An app can make it a setting for its image tool and pass that choice on each request:

```python
use_prompt_enhancement = False  # Saved in the app's chat or image-tool settings.
image = client.generate_image(
    "A blue potion bottle", model="image-detailed",
    enhance_prompt=use_prompt_enhancement,
)
```

The same `enhance_prompt=True` or `False` option works with `generate_image_result()`, `edit_image()`, and `edit_image_result()`. `None` leaves the alias's normal behavior in place. `inventory()` reports `supports_prompt_enhancement` as `true` or `false` for every image alias. The gateway ignores the option for aliases that do not support it. From the CLI, use `atrium image-detailed ... --no-prompt-enhancement` or `atrium image <alias> ... --no-prompt-enhancement`.

The installed client is versioned independently of the server. Alias and profile changes are immediately visible through `inventory` and direct requests without a client upgrade. A running local OpenCode process snapshots chat aliases at startup; start a new client after adding or renaming one.

## Simple sessions

`open_session()` starts an isolated local OpenCode process and creates a text conversation through a gateway alias. It enables `read`, `write`, and `glob` in the current workspace by default; you may select any subset of `read`, `write`, `edit`, `glob`, and `grep`. Pass `builtins=()` for text only. There are no application-defined tool schemas or handlers in this mode.

```python
from pathlib import Path
from atrium_client import AtriumClient

client = AtriumClient()
try:
    session = client.open_session(
        "wizard", workspace=Path("./my-project"),
        instructions="Help maintain the project notes.",
        builtins=("read", "write", "glob"),
    )
    print(session.send("Summarize the README.", effort="medium"))
    print(session.id)
finally:
    client.close()
```

OpenCode owns conversation history and compaction. The client stores nonempty `instructions` in a durable session instruction entry, so they are supplied again after compaction. Session creation fails if the installed OpenCode cannot retain that entry. `send(text, timeout=1800, *, effort=None, reasoning_budget_tokens=None)` returns final text; `messages()` exposes the raw turn history. Effort accepts `low`, `medium`, `high`, or `xhigh`; budget `-1` means unlimited. Overrides apply to one turn and its tool continuations. An empty final answer raises a diagnostic error rather than silently returning an empty string.

Save `session.id` and use `client.attach_session(session_id, instructions=..., builtins=...)` with the original settings after an app restart. `session.close()` deletes the conversation. `client.close()` stops the isolated OpenCode process and preserves its sessions. Use `client.opencode_support()` or `atrium opencode-support` to check the installed binary. The tested OpenCode release is V2 2.0.21.

## Raw OpenCode sessions

Use `open_raw_session()` when your application needs OpenCode's own agents, plugins, tools, streaming, or other API features. The client adds the live gateway aliases to the application's `opencode.json`, sets the requested alias as the default model, starts OpenCode in that workspace, and creates one session. Existing agents, plugins, and permissions in the file remain under the application's control. The gateway key is passed through the process environment and never written into the config file.

```python
from pathlib import Path
from atrium_client import AtriumClient

client = AtriumClient()
raw = client.open_raw_session("wizard", workspace=Path("./my-project"))
try:
    # Call OpenCode endpoints directly; the client does not interpret these bodies.
    history = raw.request("GET", raw.path + "/message")
    print(raw.id, history)
    print(raw.opencode.url)
finally:
    raw.close()
```

The returned `RawSession` has `id`, `alias`, `path`, `request(method, path, body=None)`, and `opencode` (the local server connection). OpenCode's [server API](https://opencode.ai/v2/docs/server) defines the request bodies and endpoints. For streaming or binary endpoints, use your own HTTP client with `raw.opencode.url` and `raw.opencode.auth_headers()`. This is raw HTTP access, not a separate Python reimplementation of the OpenCode SDK. The consumer manages prompts, tool behavior, and session deletion. `raw.close()` stops the server but keeps the saved OpenCode session. A custom config path can be passed as `config_path=...`.

OpenCode's [current V2 provider schema](https://opencode.ai/v2/docs/providers) is used for new config files. Existing older `provider` configs keep their original schema. The gateway's model list is captured when OpenCode starts, so reopen after adding or renaming an alias. If you already run OpenCode yourself, `client.configure_opencode(path)` merges the provider into its config and `client.opencode_environment()` supplies the key for its process environment.


## License

Gateway-independent client code is provided under the [MIT license](LICENSE). OpenCode and any model/runtime you connect retain their own terms.
