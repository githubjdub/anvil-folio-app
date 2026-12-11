"""Record named page views without URLs, portfolio data, or visitor IDs."""

import anvil.js
import anvil.server
from .startup_transport import service_unavailable

_pending_pages = []
_scheduled = False


def _tracking_allowed():
  navigator = anvil.js.window.navigator
  return not (getattr(navigator, "globalPrivacyControl", False) is True
              or getattr(navigator, "doNotTrack", None) in ("1", "yes"))


def _flush_pages():
  global _scheduled
  # Server-owned sessions establish visits and limit repeated events. Nothing
  # is added to browser storage, and share tokens never leave the route parser.
  waiting = False
  try:
    while _pending_pages:
      if not _tracking_allowed():
        _pending_pages.clear()
        return
      page, ready = _pending_pages[0]
      if ready is not None and not ready():
        waiting = True
        return
      _pending_pages.pop(0)
      try:
        anvil.server.call_s("record_site_page", page)
      except (getattr(anvil.server, "RuntimeUnavailableError"), anvil.server.AppOfflineError,
              anvil.server.AnvilWrappedError) as error:
        if not service_unavailable(error):
          raise
        # Optional page counts must not interrupt startup during a confirmed
        # service outage. Drop this batch; a later navigation can try again.
        _pending_pages.clear()
        return
  finally:
    _scheduled = False
    if waiting:
      _schedule_flush()


def record_page(page, ready=None):
  if not _tracking_allowed():
    return
  _pending_pages.append((page, ready))
  _schedule_flush()


def _schedule_flush():
  global _scheduled
  if not _scheduled:
    _scheduled = True
    # Let the navigation event finish and the browser paint before analytics
    # makes its silent server call. Only one delivery is in flight at a time.
    anvil.js.window.setTimeout(anvil.js.report_exceptions(_flush_pages), 1000)
