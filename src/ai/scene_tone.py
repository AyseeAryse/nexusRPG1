"""Ask the local GM only for an allowlisted framing identifier."""

import json


def choose(ai, prompt, variants):
    if getattr(ai, "_connected", False) is not True:
        return variants["plain"]
    try:
        raw = ai.generate(
            system_prompt=prompt,
            messages=[{"role": "user", "content": "Выбери интонацию сцены."}],
            max_tokens=22, temperature=0.2, timeout=8,
        )
        answer = json.loads(raw)
        if (isinstance(answer, dict) and set(answer) == {"angle"}
                and isinstance(answer["angle"], str) and answer["angle"] in variants):
            return variants[answer["angle"]]
    except (ValueError, TypeError, TimeoutError, ConnectionError):
        pass
    return variants["plain"]
