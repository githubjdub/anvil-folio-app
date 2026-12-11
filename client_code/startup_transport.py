"""Recognize the specific temporary service failures seen during startup."""

import anvil.server


def service_unavailable(error):
  if isinstance(error, (anvil.server.AppOfflineError,
                        getattr(anvil.server, "RuntimeUnavailableError"))):
    return True
  if not isinstance(error, anvil.server.AnvilWrappedError):
    return False
  # Do not classify arbitrary wrapped application exceptions as outages.
  # Anvil's reference-only internal error was also returned by a direct REPL
  # probe before any app function could run.
  message = error.message
  prefix = "Internal server error: "
  if not isinstance(message, str) or not message.startswith(prefix):
    return False
  reference = message[len(prefix):]
  return 12 <= len(reference) <= 64 and all(c in "0123456789abcdef" for c in reference)
