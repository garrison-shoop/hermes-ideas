"""hermes-ideas: a shared idea backlog for every Hermes profile, promoted onto the kanban by you."""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from hermes_ideas_core import cli, tools  # noqa: E402


def register(ctx) -> None:
    tools.register(ctx)
    ctx.register_cli_command(
        name="ideas", help="Idea backlog: capture, shape, promote to the kanban",
        setup_fn=cli.setup, handler_fn=cli.handle,
        description="Shared idea backlog across profiles. Ideas become kanban work only when you promote them.",
    )
