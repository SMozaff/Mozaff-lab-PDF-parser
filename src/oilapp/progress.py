"""Progress events shared by the pipeline stages and the UI progress modal.

Stages call an optional `progress(Event)` callback. With no callback the
stages behave exactly as before.
"""
from dataclasses import dataclass
from typing import Callable, Optional

# outcome values: moved | duplicate | held | error (organize)
#                 extracted | error (extract)
#                 merged | error (merge)
# level: info | ok | warn | error


@dataclass
class Event:
    stage: str                 # organize | extract | merge
    message: str
    index: int = 0             # 1-based position of the current item
    total: int = 0             # number of items in this stage
    level: str = "info"
    outcome: str = ""          # empty while the item is still being worked on
    item: str = ""             # file name, for the end-of-run summary
    reason: str = ""           # plain words, when the item was not processed


ProgressFn = Optional[Callable[[Event], None]]


class Cancelled(BaseException):
    """Raised by a progress callback to stop a job between two files. Not an
    Exception, so per-file error handling cannot swallow it."""


def noop(_event: Event) -> None:
    return None
