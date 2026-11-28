"""Built-in completion adapter for the private native proxy operation."""

# The current Coolify proxy writer queues work outside the detached unit, and
# its nested Docker errors do not reliably reach the caller.
SUPPORTED = False


def run(_context):
    raise RuntimeError("native proxy writer completion is unverified")
