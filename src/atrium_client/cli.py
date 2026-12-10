"""User-facing CLI for stable local model aliases and the inference gateway."""

import argparse
import getpass
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

from .api import AtriumClient
from .config import client_key, gateway_url, save_connection


def call(path, value=None, timeout=30):
    return AtriumClient().request(path, value, timeout=timeout)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Use published local model aliases")
    sub = parser.add_subparsers(dest="command", required=True)
    connect = sub.add_parser("connect", help="Save the gateway address and client key for this user")
    connect.add_argument("url", help="Gateway URL, for example http://127.0.0.1:8021")
    connect.add_argument('--key-file', type=Path, help='Read the named application key without displaying it')
    sub.add_parser('whoami', help='Show the authenticated API client name and queue policy')
    sub.add_parser("models")
    sub.add_parser("inventory", help="List alias names, descriptions, context contracts and readiness")
    sub.add_parser("capabilities", help="Show client commands and managed-session request controls")
    sub.add_parser("opencode-support", help="Check local OpenCode support for persistent session instructions")
    chat = sub.add_parser("chat")
    chat.add_argument("alias")
    chat.add_argument("prompt", nargs="?", help="Use - to read a prompt from stdin")
    chat.add_argument("--system")
    chat.add_argument("--max-tokens", type=int, default=512)
    chat.add_argument("--thinking-budget", type=int,
                      help="Reasoning tokens for this request; -1 means unlimited (default: alias setting)")
    npc = sub.add_parser("npc", help="Keep NPC decisions in one chat and rewrite replies in a fresh voice chat")
    npc.add_argument("--planner", default="goblin", help="Alias that decides what the NPC says")
    npc.add_argument("--voice", default="goblin", help="Alias that rewrites the NPC's spoken line")
    backstory = npc.add_mutually_exclusive_group(required=True)
    backstory.add_argument("--backstory", help="NPC backstory and current situation")
    backstory.add_argument("--backstory-file", type=Path, help="UTF-8 file with the NPC backstory")
    npc.add_argument("--turn", action="append", help="Adventurer line; repeat for a scripted conversation")
    npc.add_argument("--protect", action="append", default=[],
                     help="Name or phrase that the voice stage must preserve when present; repeat as needed")
    npc.add_argument("--save", type=Path, help="Save each completed turn with both stages")
    npc.add_argument("--show-draft", action="store_true", help="Show the plain first-person decision")
    picture = sub.add_parser("image", help="Generate an image through an image-generation alias")
    picture.add_argument("alias")
    picture.add_argument("prompt")
    picture.add_argument("output", type=Path)
    picture.add_argument("--size", help="Image size, when required by the selected service")
    picture.add_argument("--no-prompt-enhancement", action="store_true",
                         help="Send the prompt directly when the image alias supports enhancement")
    for task in ("describe-image", "read-image"):
        vision = sub.add_parser(task, help="Describe an image or extract its text")
        vision.add_argument("input", type=Path)
        vision.add_argument("--question", help="Optional question for image description")
        vision.add_argument("--alias")
    speech = sub.add_parser("speak", help="Synthesize speech to a WAV file")
    speech.add_argument("text", help="Text to speak, or - for stdin")
    speech.add_argument("output", type=Path)
    speech.add_argument("--alias")
    transcript = sub.add_parser("transcribe", help="Transcribe WAV, MP3, or M4A audio")
    transcript.add_argument("input", type=Path)
    transcript.add_argument("--output", type=Path)
    transcript.add_argument("--alias")
    for task in ("image-quick", "image-detailed"):
        generated = sub.add_parser(task, help="Generate an image with the selected quality tier")
        generated.add_argument("prompt")
        generated.add_argument("output", type=Path)
        generated.add_argument("--size", default="768x768" if task == "image-detailed" else "512x512")
        generated.add_argument("--alias")
        if task == "image-detailed":
            generated.add_argument("--no-prompt-enhancement", action="store_true",
                                   help="Send the prompt directly without Qwen prompt enhancement")
    run = sub.add_parser("run")
    run.add_argument("--alias", required=True)
    run.add_argument("application", nargs=argparse.REMAINDER)
    session = sub.add_parser("session", help="Chat through a simple local OpenCode session")
    session.add_argument("alias")
    session.add_argument("--workspace", type=Path, help="Directory for OpenCode file and shell tools")
    session.add_argument("--builtin", action="append",
                         help="Select a file tool; repeat as needed (default: read, write, glob)")
    session.add_argument("--no-tools", action="store_true",
                         help="Use a text-only session")
    session.add_argument("--instructions", default="")
    session.add_argument("--effort", choices=("low", "medium", "high", "xhigh"),
                         help="Reasoning effort for each turn (default: alias setting)")
    session.add_argument("--reasoning-budget", type=int,
                         help="Reasoning tokens for each turn; -1 means unlimited (default: alias setting)")
    args = parser.parse_args(argv)
    try:
        if args.command == "connect":
            key = args.key_file.read_text(encoding='ascii').strip() if args.key_file else getpass.getpass("Gateway client key: ")
            identity = AtriumClient(url=args.url, api_key=key).identity()
            save_connection(args.url, key)
            print("Connection saved for client " + identity['name'])
            return 0
        elif args.command == 'whoami':
            result = AtriumClient().identity()
        elif args.command == "models":
            result = call("/v1/models")
        elif args.command == "inventory":
            result = call("/v1/inventory")
        elif args.command == "capabilities":
            result = AtriumClient.capabilities()
        elif args.command == "opencode-support":
            from .local_opencode import installed_opencode_support
            result = installed_opencode_support()
        elif args.command == "chat":
            prompt = sys.stdin.read() if args.prompt == "-" else args.prompt
            if not prompt:
                raise ValueError("Supply a prompt or - for stdin")
            if not 1 <= args.max_tokens <= 65536:
                raise ValueError("Invalid output limit")
            if args.thinking_budget is not None and args.thinking_budget < -1:
                raise ValueError("Thinking budget must be -1 or a nonnegative token count")
            messages = ([{"role": "system", "content": args.system}] if args.system else []) + [
                {"role": "user", "content": prompt}]
            request = {"model": args.alias, "messages": messages, "max_tokens": args.max_tokens}
            if args.thinking_budget is not None:
                request["thinking_budget_tokens"] = args.thinking_budget
            result = call("/v1/chat/completions", request, timeout=None)
            answer = result["choices"][0]["message"].get("content") or ""
            if not answer:
                raise RuntimeError("Model returned no final text (finish: " + str(result["choices"][0].get("finish_reason")) + "); increase --max-tokens or change its reasoning setting")
            print(answer)
            return 0
        elif args.command == "npc":
            from .npc_dialogue import run
            return run(call, args)
        elif args.command == "image":
            image = AtriumClient().generate_image(args.prompt, model=args.alias,
                                                       size=args.size, timeout=390,
                                                       enhance_prompt=False if args.no_prompt_enhancement else None)
            args.output.write_bytes(image)
            print(args.output.resolve())
            return 0
        elif args.command in ("describe-image", "read-image"):
            print(AtriumClient().describe_image(args.input, model=args.alias,
                                                     question=args.question,
                                                     read_text=args.command == "read-image"))
            return 0
        elif args.command == "speak":
            spoken = sys.stdin.read() if args.text == "-" else args.text
            args.output.write_bytes(AtriumClient().speak(spoken, model=args.alias))
            print(args.output.resolve())
            return 0
        elif args.command == "transcribe":
            transcript = AtriumClient().transcribe(args.input, model=args.alias)
            if args.output:
                args.output.write_text(transcript, encoding="utf-8")
                print(args.output.resolve())
            else:
                print(transcript)
            return 0
        elif args.command in ("image-quick", "image-detailed"):
            image = AtriumClient().generate_image(args.prompt, model=args.alias,
                                                       size=args.size, task=args.command,
                                                       enhance_prompt=False if getattr(args, "no_prompt_enhancement", False) else None)
            args.output.write_bytes(image)
            print(args.output.resolve())
            return 0
        elif args.command == "run":
            command = args.application[1:] if args.application[:1] == ["--"] else args.application
            if not command:
                raise ValueError("Supply an application after --")
            models = call("/v1/models")["data"]
            if args.alias not in {row["id"] for row in models}:
                raise ValueError("Unknown alias")
            env = dict(os.environ, OPENAI_BASE_URL=gateway_url() + "/v1",
                       OPENAI_API_KEY=client_key(), OPENAI_MODEL=args.alias)
            return subprocess.call(command, env=env)
        elif args.command == "session":
            from .local_opencode import BUILTIN_TOOLS
            if args.no_tools and args.builtin:
                raise ValueError("--no-tools cannot be combined with --builtin")
            builtins = () if args.no_tools else (args.builtin or ("read", "write", "glob"))
            unknown = set(builtins) - BUILTIN_TOOLS
            if unknown:
                raise ValueError("Unknown OpenCode tool: " + ", ".join(sorted(unknown)))
            client = AtriumClient()
            try:
                with client.open_session(
                    args.alias, builtins=builtins, workspace=args.workspace,
                    instructions=args.instructions,
                ) as conversation:
                    print("Session " + conversation.id + ". Enter a message; Ctrl+Z then Enter to exit.")
                    while True:
                        try:
                            prompt = input("> ")
                        except EOFError:
                            break
                        if prompt.strip():
                            print(conversation.send(
                                prompt, effort=args.effort,
                                reasoning_budget_tokens=args.reasoning_budget))
            finally:
                client.close()
            return 0
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, urllib.error.URLError) as error:
        print("atrium: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
