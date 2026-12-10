"""Reusable calls to published model aliases on an Atrium gateway."""

import base64
import json
import mimetypes
import uuid
import urllib.error
import urllib.request
from pathlib import Path

from .config import client_key, gateway_url


class GatewayError(RuntimeError):
    """An explicit gateway error, including expired/revoked credentials."""
    def __init__(self, message, *, status, code=None, retry_after=None):
        super().__init__(message)
        self.status, self.code, self.retry_after = status, code, retry_after


def _gateway_error(error):
    code, retry_after = None, error.headers.get('Retry-After') if error.headers else None
    try:
        response = json.load(error)
        detail = response.get('error', response) if isinstance(response, dict) else response
        message = detail.get('message') if isinstance(detail, dict) else detail
        if isinstance(detail, dict):
            code = detail.get('code')
        if not isinstance(message, str) or not message:
            raise ValueError('Missing gateway error message')
    except (ValueError, TypeError):
        message = 'Gateway returned HTTP ' + str(error.code)
    if error.code == 401:
        message += '. The API key may be revoked; configure the named key issued for this application.'
    return GatewayError(message, status=error.code, code=code, retry_after=retry_after)


class AtriumClient:
    @staticmethod
    def capabilities():
        """Describe the controls this installed client exposes to applications."""
        from .capabilities import capabilities
        return capabilities()

    def __init__(self, url=None, api_key=None, api_key_file=None,
                 opencode_binary=None, opencode_state_dir=None):
        self.url = (url or gateway_url()).rstrip("/")
        self.api_key = (api_key or
                        (Path(api_key_file).read_text(encoding="ascii").strip() if api_key_file else None) or
                        client_key())
        self.opencode_binary = opencode_binary
        self.opencode_state_dir = opencode_state_dir
        self._opencode = None

    def request(self, path, value=None, timeout=30):
        body = json.dumps(value).encode("utf-8") if value is not None else None
        request = urllib.request.Request(
            self.url + path, data=body,
            headers={"Authorization": "Bearer " + self.api_key,
                     "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise _gateway_error(error) from error

    def binary_request(self, path, body, content_type, timeout=900):
        request = urllib.request.Request(
            self.url + path, data=body,
            headers={"Authorization": "Bearer " + self.api_key,
                     "Content-Type": content_type})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raise _gateway_error(error) from error

    def identity(self):
        """Return the client name authenticated by this API key, never its value."""
        return self.request('/v1/client')

    def inventory(self):
        return self.request("/v1/inventory")

    def models(self):
        return self.request("/v1/models")

    def default_alias(self, task):
        matches = [row["id"] for row in self.inventory()["aliases"]
                   if task in row.get("default_for", [])]
        if len(matches) != 1:
            raise ValueError("No unique default alias for " + task)
        return matches[0]

    def chat_completion(self, model, messages, timeout=None, **options):
        """Wait through valid queues; pass a timeout to impose a caller deadline."""
        return self.request("/v1/chat/completions",
                            {"model": model, "messages": messages, **options}, timeout=timeout)

    def opencode_support(self):
        """Describe whether the installed OpenCode can retain session instructions."""
        from .local_opencode import installed_opencode_support

        return installed_opencode_support(self.opencode_binary)

    def _local_opencode(self):
        if self._opencode is None:
            from .local_opencode import LocalOpenCode
            self._opencode = LocalOpenCode(
                self, binary=self.opencode_binary, state_dir=self.opencode_state_dir)
        return self._opencode

    def open_session(self, alias, instructions="", builtins=("read", "write", "glob"),
                     workspace=None):
        """Start a simple local OpenCode conversation with selected file tools."""
        from .sessions import ManagedSession
        from .local_opencode import validate_session

        builtins = tuple(builtins)
        validate_session(builtins, instructions)
        host = self._local_opencode()
        if workspace is None:
            workspace = Path.cwd() if builtins else host.state_dir
        session_id = host.create_session(alias, instructions, builtins, workspace)
        return ManagedSession(host, session_id, alias)

    def attach_session(self, session_id, instructions="", builtins=("read", "write", "glob")):
        """Reattach to a saved simple session with its original instructions and tools."""
        from .sessions import ManagedSession
        from .local_opencode import validate_session

        builtins = tuple(builtins)
        validate_session(builtins, instructions)
        host = self._local_opencode()
        alias = host.attach_session(session_id, instructions, builtins)
        return ManagedSession(host, session_id, alias)

    def configure_opencode(self, path):
        """Merge this gateway's provider into a consumer-owned OpenCode config."""
        from .opencode_config import configure

        return configure(path, self.url, self.inventory()["aliases"])

    def opencode_environment(self):
        """Environment needed when launching a consumer-owned OpenCode process."""
        return {"ATRIUM_GATEWAY_KEY": self.api_key}

    def open_raw_session(self, alias, workspace=None, config_path=None):
        """Open a consumer-owned OpenCode session with unrestricted API access."""
        from .opencode_config import configure
        from .raw_opencode import RawOpenCode
        from .raw_session import RawSession

        workspace = Path(workspace or Path.cwd()).expanduser().resolve()
        if not workspace.is_dir():
            raise ValueError("OpenCode workspace must be an existing directory")
        aliases = self.inventory()["aliases"]
        config = configure(config_path or workspace / "opencode.json", self.url,
                           aliases, default_alias=alias)
        opencode = RawOpenCode(self, alias, workspace, config, self.opencode_binary)
        try:
            result = opencode.request("POST", "/api/session", {
                "model": {"providerID": "atrium", "id": alias},
                "location": {"directory": str(workspace)},
            })
            return RawSession(opencode, result["data"]["id"], alias)
        except Exception:
            opencode.close()
            raise

    def close(self):
        """Stop the local OpenCode process; sessions remain saved for reattachment."""
        if self._opencode is not None:
            self._opencode.close()
            self._opencode = None

    def generate_image_result(self, prompt, model=None, size=None, task="image-quick", timeout=900,
                              enhance_prompt=None):
        """Return image bytes and optional service metadata, such as an enhanced prompt."""
        if not prompt:
            raise ValueError("Image prompt cannot be empty")
        body = {"model": model or self.default_alias(task), "prompt": prompt, "n": 1}
        if size:
            body["size"] = size
        if enhance_prompt is not None:
            if type(enhance_prompt) is not bool:
                raise ValueError("enhance_prompt must be true or false")
            body["enhance_prompt"] = enhance_prompt
        result = self.request("/v1/images/generations", body, timeout=timeout)
        return {"image": base64.b64decode(result["data"][0]["b64_json"], validate=True),
                "enhanced_prompt": result.get("enhanced_prompt"),
                "prompt_enhanced": result.get("prompt_enhanced")}

    def generate_image(self, prompt, model=None, size=None, task="image-quick", timeout=900,
                       enhance_prompt=None):
        return self.generate_image_result(prompt, model, size, task, timeout, enhance_prompt)["image"]

    def edit_image_result(self, image, prompt, model, size=None, timeout=900, enhance_prompt=None):
        """Edit PNG, JPEG, or WebP bytes through an image alias that supports editing."""
        if not prompt:
            raise ValueError("Image prompt cannot be empty")
        if not model:
            raise ValueError("An image editing alias is required")
        if isinstance(image, (str, Path)):
            image = Path(image).read_bytes()
        if not isinstance(image, bytes) or not image or len(image) > 10 * 1024 * 1024:
            raise ValueError("Image must be at most 10 MiB")
        body = {"model": model, "prompt": prompt,
                "image_b64": base64.b64encode(image).decode("ascii")}
        if size:
            body["size"] = size
        if enhance_prompt is not None:
            if type(enhance_prompt) is not bool:
                raise ValueError("enhance_prompt must be true or false")
            body["enhance_prompt"] = enhance_prompt
        result = self.request("/v1/images/edits", body, timeout=timeout)
        return {"image": base64.b64decode(result["data"][0]["b64_json"], validate=True),
                "enhanced_prompt": result.get("enhanced_prompt"),
                "prompt_enhanced": result.get("prompt_enhanced")}

    def edit_image(self, image, prompt, model, size=None, timeout=900, enhance_prompt=None):
        return self.edit_image_result(image, prompt, model, size, timeout, enhance_prompt)["image"]

    def describe_image(self, path, model=None, question=None, read_text=False):
        source = Path(path)
        image = source.read_bytes()
        if not image or len(image) > 10 * 1024 * 1024:
            raise ValueError("Image must be at most 10 MiB")
        mime = mimetypes.guess_type(source.name)[0]
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            raise ValueError("Image must be PNG, JPEG, or WebP")
        task = "read-image" if read_text else "describe-image"
        prompt = ("Transcribe every visible word in reading order. Return only the extracted text."
                  if read_text else question or "Describe this image clearly and concisely.")
        content = [{"type": "text", "text": prompt},
                   {"type": "image_url", "image_url": {
                       "url": "data:" + mime + ";base64," + base64.b64encode(image).decode("ascii")}}]
        result = self.chat_completion(model or self.default_alias(task),
                                      [{"role": "user", "content": content}],
                                      timeout=600, stream=False, max_tokens=1024)
        return result["choices"][0]["message"].get("content", "")

    def speak(self, text, model=None):
        if not text:
            raise ValueError("Speech text cannot be empty")
        body = json.dumps({"model": model or self.default_alias("speak"),
                           "input": text}).encode("utf-8")
        audio = self.binary_request("/v1/audio/speech", body, "application/json", timeout=240)
        if not audio.startswith(b"RIFF"):
            raise RuntimeError("Speech service did not return WAV audio")
        return audio

    def transcribe(self, path, model=None):
        source = Path(path)
        audio = source.read_bytes()
        if not audio or len(audio) > 25 * 1024 * 1024:
            raise ValueError("Audio must be at most 25 MiB")
        if source.suffix.lower() not in (".wav", ".mp3", ".m4a"):
            raise ValueError("Audio must be WAV, MP3, or M4A")
        alias = model or self.default_alias("transcribe")
        boundary = "atrium" + uuid.uuid4().hex
        marker = boundary.encode("ascii")
        body = (b"--" + marker + b"\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n" +
                alias.encode("utf-8") + b"\r\n--" + marker + b"\r\n" +
                b"Content-Disposition: form-data; name=\"file\"; filename=\"" +
                ("audio" + source.suffix.lower()).encode("ascii") +
                b"\"\r\nContent-Type: application/octet-stream\r\n\r\n" +
                audio + b"\r\n--" + marker + b"--\r\n")
        result = self.binary_request("/v1/audio/transcriptions", body,
                                     "multipart/form-data; boundary=" + boundary)
        return json.loads(result)["text"]
