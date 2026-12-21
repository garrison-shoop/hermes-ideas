"""Workflow rules: shipped defaults, overridden by the user's RULES.md in the data volume."""
from __future__ import annotations

import re
from pathlib import Path

from .store import data_dir

DEFAULTS_FILE = Path(__file__).resolve().parent.parent / "defaults" / "RULES.default.md"
SETTINGS_DEFAULTS = {
    "groomer": "",            # profile that grooms and plans ideas; "" = whichever profile is chatting
    "default_lead": "",       # lead for project ideas when the planner doesn't choose one
    "lanes": [],              # non-profile assignees (external agents), e.g. [claude]
    "allow_chat_promote": False,
    "max_review": 3,          # soft cap on promoted ideas waiting on you at once
}
_SETTINGS_RE = re.compile(r"```ya?ml\s*\n(.*?)```", re.S)


def user_rules_path() -> Path:
    return data_dir() / "RULES.md"


def is_set_up() -> bool:
    return user_rules_path().exists()


def _parse_settings(text: str) -> dict:
    m = _SETTINGS_RE.search(text)
    if not m:
        return {}
    block = m.group(1)
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(block) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        out: dict = {}
        for line in block.splitlines():
            if ":" in line and not line.strip().startswith("#"):
                k, v = line.split(":", 1)
                v = v.split("#", 1)[0].strip()
                if v.startswith("[") and v.endswith("]"):
                    out[k.strip()] = [x.strip() for x in v[1:-1].split(",") if x.strip()]
                elif v.lower() in ("true", "false"):
                    out[k.strip()] = v.lower() == "true"
                elif v.isdigit():
                    out[k.strip()] = int(v)
                else:
                    out[k.strip()] = v.strip("'\"")
        return out


def settings() -> dict:
    s = dict(SETTINGS_DEFAULTS)
    if is_set_up():
        s.update({k: v for k, v in _parse_settings(user_rules_path().read_text()).items() if k in SETTINGS_DEFAULTS})
    s["lanes"] = [str(x) for x in (s.get("lanes") or [])]
    return s


def full_text() -> str:
    """Defaults followed by the user's overrides, for agents to read."""
    parts = [DEFAULTS_FILE.read_text()]
    if is_set_up():
        parts.append("\n\n# User rules (these override the defaults above)\n\n" + user_rules_path().read_text())
    else:
        parts.append(
            "\n\n# User rules: NOT SET UP YET\n\nBefore grooming, run the onboarding interview described "
            "in 'Onboarding' above and save the result with the ideas_rules tool (action=save)."
        )
    return "".join(parts)


def save(text: str) -> Path:
    if not text.strip():
        raise ValueError("empty rules")
    p = user_rules_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text.rstrip() + "\n")
    tmp.replace(p)
    return p
