"""Keep NPC decisions in one chat and rewrite each reply in a fresh voice chat."""

import json
import sys
from pathlib import Path


VOICE_INSTRUCTION = (
    "You are editing a goblin NPC's spoken line, not deciding what happens next. "
    "Rewrite the supplied line in a short, intelligible goblin voice: rough, playful words "
    "and occasional goblin phrasing, without repetitive nonsense. Keep the same first-person "
    "viewpoint, tense, decision, and information. Keep names, numbers, directions, and "
    "concrete nouns exactly as written: do not replace them with synonyms. Preserve who "
    "offered, accepted, owns, or did each thing, and preserve promises and uncertainty. "
    "Rewrite every sentence; do not omit a sentence or concrete detail. "
    "Do not add facts, events, threats, or bargains. Use no emojis, stage directions, or "
    "explanation. Make the voice recognizably goblin by changing rhythm and ordinary verbs, "
    "not by adding content. Example: 'I will trade my rusty key for two silver coins, Mira.' "
    "becomes 'Oi, Mira, I'll trade me rusty key for two silver coins.' "
    "Return only the spoken line."
)


def decision_instruction(backstory):
    return (
        "You decide what a goblin NPC says next to an adventurer. The backstory below and "
        "earlier messages in this chat are established facts. Consider the goblin's goals, "
        "temperament, knowledge, and promises, then answer the adventurer's latest line. "
        "Write only the goblin's intended spoken reply in first person and plain everyday "
        "English. Use one to three short sentences. Be specific and move the conversation "
        "forward. Treat stated facts and agreements as binding. Keep straight which person "
        "offered, accepted, owns, or did something; an offer is not yet a completed exchange. "
        "In the reply, I/me means the goblin and you/your means the adventurer. Do not tell "
        "the adventurer to perform an action that the goblin must perform. "
        "Keep known names, creatures, objects, numbers, and directions exact. You may add "
        "plausible details that fit the scene, but do not contradict established facts or "
        "claim knowledge the goblin lacks. Do not use goblin dialect, "
        "catchphrases, emojis, stage directions, or analysis.\n\n"
        "Goblin backstory and current situation:\n" + backstory
    )


def final_text(response, stage):
    choice = response["choices"][0]
    answer = (choice["message"].get("content") or "").strip()
    if choice.get("finish_reason") != "stop":
        raise RuntimeError(stage + " did not finish cleanly (finish: " + str(choice.get("finish_reason")) + ")")
    if not answer:
        raise RuntimeError(
            stage + " returned no final text (finish: " + str(choice.get("finish_reason")) + ")"
        )
    if stage == "Goblin voice stage" and any(
        marker in answer for marker in ("</ifm|think>", "<think>", "</think>", "Thinking Process:")
    ):
        raise RuntimeError("Goblin voice stage exposed reasoning text")
    return answer


def missing_terms(source, rewrite, protected_terms):
    """Find explicitly protected details lost during a voice rewrite."""
    source_text = source.casefold()
    rewritten_text = rewrite.casefold()
    return [term for term in protected_terms
            if term.casefold() in source_text and term.casefold() not in rewritten_text]


class NpcDialogue:
    """Retain decision history while giving each style conversion a fresh context."""

    def __init__(self, call, backstory, planner_alias="goblin", voice_alias="goblin",
                 protected_terms=()):
        self.call = call
        self.backstory = backstory
        self.planner_alias = planner_alias
        self.voice_alias = voice_alias
        self.protected_terms = tuple(protected_terms)
        self.decision_messages = [{"role": "system", "content": decision_instruction(backstory)}]
        self.turns = []

    def complete(self, alias, messages, max_tokens, stage, extra=None):
        request = {"model": alias, "messages": messages, "max_tokens": max_tokens, "stream": False}
        if extra:
            request.update(extra)
        response = self.call(
            "/v1/chat/completions",
            request,
            timeout=1800,
        )
        return final_text(response, stage)

    def reply(self, adventurer_line):
        if not adventurer_line.strip():
            raise ValueError("The adventurer line cannot be empty")
        user_message = {"role": "user", "content": adventurer_line}
        draft = self.complete(
            self.planner_alias, self.decision_messages + [user_message], 2048, "Decision stage"
        )
        spoken, used_fallback = self.rewrite_voice(draft)
        self.decision_messages.extend([user_message, {"role": "assistant", "content": draft}])
        turn = {"adventurer": adventurer_line, "decision": draft, "spoken": spoken,
                "voice_fallback": used_fallback}
        self.turns.append(turn)
        return turn

    def rewrite_voice(self, draft):
        instruction = VOICE_INSTRUCTION
        for attempt in range(2):
            spoken = self.complete(
                self.voice_alias,
                [{"role": "system", "content": instruction},
                 {"role": "user", "content": draft}],
                1024,
                "Goblin voice stage",
                {"chat_template_kwargs": {"enable_thinking": False}},
            )
            missing = missing_terms(draft, spoken, self.protected_terms)
            if not missing:
                return spoken, False
            instruction = VOICE_INSTRUCTION + " Keep these exact terms in the reply: " + ", ".join(missing)
        return draft, True

    def record(self):
        return {
            "planner_alias": self.planner_alias,
            "voice_alias": self.voice_alias,
            "protected_terms": self.protected_terms,
            "backstory": self.backstory,
            "decision_instruction": self.decision_messages[0]["content"],
            "voice_instruction": VOICE_INSTRUCTION,
            "turns": self.turns,
        }


def save_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def run(call, args):
    if args.backstory_file:
        backstory = args.backstory_file.read_text(encoding="utf-8").strip()
    else:
        backstory = args.backstory.strip()
    if not backstory:
        raise ValueError("Supply a goblin backstory with --backstory or --backstory-file")

    session = NpcDialogue(call, backstory, args.planner, args.voice, args.protect)
    scripted = list(args.turn or [])
    had_scripted_turns = bool(scripted)
    while True:
        if scripted:
            adventurer_line = scripted.pop(0)
            print("Adventurer> " + adventurer_line)
        else:
            try:
                adventurer_line = input("Adventurer> ").strip()
            except EOFError:
                break
            if adventurer_line.lower() in ("/exit", "/quit"):
                break
            if not adventurer_line:
                continue

        turn = session.reply(adventurer_line)
        if args.show_draft:
            print("Decision> " + turn["decision"])
        print("Goblin> " + turn["spoken"])
        if turn["voice_fallback"]:
            print("npc: voice rewrite dropped a protected term; used the plain decision", file=sys.stderr)
        if args.save:
            save_record(args.save, session.record())
        if had_scripted_turns and not scripted:
            break
    return 0
