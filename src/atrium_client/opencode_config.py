"""Connect a consumer-owned OpenCode installation to the Atrium gateway."""

import json
import os
from pathlib import Path


def _models(aliases):
    models = {}
    for alias in aliases:
        if alias.get("kind") != "chat":
            continue
        context = alias.get("configured_context") or 32768
        models[alias["id"]] = {
            "name": alias.get("label") or alias["id"],
            "limit": {"context": context, "output": min(65536, context)},
        }
    if not models:
        raise ValueError("The gateway has no chat aliases")
    return models


def _provider(url, models, legacy):
    if legacy:
        return {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Atrium gateway",
            "options": {
                "baseURL": url + "/v1",
                "apiKey": "{env:ATRIUM_GATEWAY_KEY}",
            },
            "models": models,
        }
    return {
        "name": "Atrium gateway",
        "env": ["ATRIUM_GATEWAY_KEY"],
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": url + "/v1"},
        "models": models,
    }


def configure(path, url, aliases, default_alias=None, config=None):
    """Merge only the Atrium provider into an existing OpenCode JSON file.

    An existing legacy ``provider`` config keeps its schema. New files use the
    current V2 ``providers`` schema. Secrets stay in the caller's environment.
    """
    target = Path(path).expanduser().resolve()
    if target.suffix != ".json":
        raise ValueError("OpenCode config must be a .json file")
    if config is None:
        config = json.loads(target.read_text(encoding="utf-8-sig")) if target.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("OpenCode config must contain a JSON object")
    if "provider" in config and "providers" in config:
        raise ValueError("OpenCode config has both provider schemas")
    legacy = "provider" in config
    providers_key = "provider" if legacy else "providers"
    providers = config.setdefault(providers_key, {})
    if not isinstance(providers, dict):
        raise ValueError("OpenCode providers must be a JSON object")

    models = _models(aliases)
    config.setdefault("$schema", "https://opencode.ai/config.json")
    providers["atrium"] = _provider(url.rstrip("/"), models, legacy)
    if default_alias is not None and default_alias not in models:
        raise ValueError("Unknown chat alias: " + default_alias)
    if default_alias is not None:
        config["model"] = "atrium/" + default_alias
    else:
        config.setdefault("model", "atrium/" + next(iter(models)))

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, target)
    return target
