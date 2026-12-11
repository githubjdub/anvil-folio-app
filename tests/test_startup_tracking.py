"""Optional analytics must not compete with startup or hide application bugs."""
from types import SimpleNamespace
import unittest

from test_navigation_cache import (CLIENT, AppOfflineError, RuntimeUnavailableError,
                                   AnvilWrappedError, service_unavailable, source_namespace)


class StartupTrackingTests(unittest.TestCase):
    def setUp(self):
        self.pending, self.calls = [], []
        self.error = None
        self.navigator = SimpleNamespace(globalPrivacyControl=False, doNotTrack=None)
        def call(name, page):
            self.calls.append((name, page))
            if self.error is not None:
                raise self.error
        self.tracking = source_namespace(CLIENT / 'site_tracking.py', {
            'service_unavailable': service_unavailable,
            'anvil': SimpleNamespace(server=SimpleNamespace(call_s=call,
                AppOfflineError=AppOfflineError, RuntimeUnavailableError=RuntimeUnavailableError,
                AnvilWrappedError=AnvilWrappedError),
                js=SimpleNamespace(report_exceptions=lambda fn: fn,
                    window=SimpleNamespace(navigator=self.navigator,
                        setTimeout=lambda fn, delay: self.pending.append(fn))))})

    def test_no_analytics_call_until_initial_portfolio_resolves(self):
        ready = False
        self.tracking['record_page']('dashboard', ready=lambda: ready)
        self.pending.pop(0)()
        self.assertEqual(self.calls, [])
        ready = True
        self.pending.pop(0)()
        self.assertEqual(self.calls, [('record_site_page', 'dashboard')])
        self.assertEqual(self.pending, [])

    def test_known_service_failure_drops_batch_and_next_navigation_can_try(self):
        self.error = AnvilWrappedError('Internal server error: 80c5c34f8564')
        self.tracking['record_page']('dashboard')
        self.tracking['record_page']('overview')
        self.pending.pop(0)()
        self.assertEqual(self.pending, [])
        self.assertEqual(self.tracking['_pending_pages'], [])
        self.error = None
        self.tracking['record_page']('performance')
        self.pending.pop(0)()
        self.assertEqual(self.calls[-1], ('record_site_page', 'performance'))

    def test_unexpected_wrapped_error_propagates_without_automatic_retries(self):
        self.error = AnvilWrappedError('Unknown column: page_views')
        self.tracking['record_page']('dashboard')
        with self.assertRaisesRegex(AnvilWrappedError, 'Unknown column'):
            self.pending.pop(0)()
        self.assertFalse(self.tracking['_scheduled'])
        self.assertEqual(self.pending, [])

    def test_privacy_signal_changed_while_waiting_discards_queue(self):
        self.tracking['record_page']('dashboard', ready=lambda: False)
        self.navigator.globalPrivacyControl = True
        self.pending.pop(0)()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.pending, [])

    def test_only_reference_only_platform_errors_are_treated_as_unavailable(self):
        self.assertTrue(service_unavailable(AnvilWrappedError('Internal server error: 80c5c34f8564')))
        for message in ('Internal server error', 'Internal server error: bad',
                        'Internal server error: 80c5c34f8564 in app code', 'Invalid row'):
            self.assertFalse(service_unavailable(AnvilWrappedError(message)))
