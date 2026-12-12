"""Saved values appear before history; stale or failed reads cannot enable a partial analysis."""
import ast
import builtins
import copy
from contextlib import nullcontext
from types import SimpleNamespace
import unittest

from test_portfolio_workspace import APP, Control, Names, Portfolio, User, WorkspaceHarness
from test_navigation_cache import (AppOfflineError, RuntimeUnavailableError, AnvilWrappedError,
                                   service_unavailable, source_namespace)


class StartupValuesTests(unittest.TestCase):
    def ready(self):
        h = WorkspaceHarness(defer_load=True, transaction_render=True)
        portfolio = Portfolio('p1')
        portfolio.update(risk_free_rate=4.5, transactions=[dict(
            ticker='TEST', trade_date='2026-01-02', action='Buy', shares=5, trade_price=185)])
        overview = dict(summary={}, holdings={}, metrics=h.result['metrics'], metadata=h.result['metadata'])
        h.startup_result = dict(ok=True, portfolio=portfolio, overview=overview)
        h.history_result = dict(ok=True, portfolio=portfolio, analysis=h.result, holdings=overview['holdings'])
        return h

    def show_values(self, h):
        h.form.form_show()
        h.pending.pop(0)[0]()

    def test_saved_values_do_not_initialize_analysis_or_transaction_editors(self):
        h = self.ready()
        self.assertEqual(h.imported_client_modules, [])
        self.show_values(h)
        self.assertEqual(h.imported_client_modules, [])
        h.pending.pop(0)[0]()
        self.assertIn('analysis_selection', h.imported_client_modules)
        self.assertNotIn('transaction_groups', h.imported_client_modules)
        h.run_idle()
        self.assertIn('transaction_groups', h.imported_client_modules)

    def test_market_status_resolves_locally_while_saved_values_are_pending(self):
        h = self.ready()
        calls = []
        status = dict(label='Market closed', detail='Next session', scope='US stocks',
                      checked_at='2026-11-27', schedule_source='Calendar', state='closed')
        h.namespace['anvil'].server.call_s = lambda name: self.fail('Market status must not call the server')
        h.namespace['anvil'].js = SimpleNamespace(import_from=lambda path:
            (calls.append(path) or SimpleNamespace(statusAt=lambda: status)))
        h.form.market_status_timer.interval = 1
        h.form.market_status_timer_tick()
        self.assertEqual(calls, ['./_/theme/market_status.js'])
        self.assertTrue(h.form._startup_loading)
        self.assertEqual(h.form.market_status_label.text, 'Market closed')
        self.show_values(h)
        h.form.market_status_timer_tick()
        self.assertEqual(len(calls), 2)
        self.assertEqual(h.form.market_status_label.text, 'Market closed')
        self.assertEqual(h.form.market_status_timer.interval, 60)

    def test_profile_completion_runs_after_values_and_updates_the_existing_page(self):
        h = self.ready()
        h.profile_summary = {'investor_pending': True, 'investor': None}
        completed = {'investor_pending': False, 'investor': {'avatar': 'avatar'}}
        profile_calls, rendered = [], []
        h.namespace['account_workspace'] = lambda: (profile_calls.append('profile') or {'profile': completed})
        h.form._update_welcome = lambda: rendered.append(h.form._profile_summary)
        self.show_values(h)
        self.assertTrue(h.form.results_section.visible)
        self.assertEqual(profile_calls, [])
        self.assertTrue(h.form._profile_summary['investor_pending'])
        h.form._update_profile_ranking()
        self.assertEqual(h.form.summary_rank_note.text, 'Loading profile ranking…')
        h.run_idle()
        self.assertEqual(profile_calls, ['profile'])
        self.assertIs(h.form._profile_summary, completed)
        self.assertIs(rendered[-1], completed)

    def test_market_poll_does_not_interrupt_saved_holdings_rendering(self):
        h = self.ready()
        calls = []
        h.namespace['anvil'].server.call_s = lambda name: calls.append(name)
        def render_holdings():
            self.assertIsNotNone(h.form._startup_overview)
            h.form.market_status_timer_tick()
            self.assertEqual(calls, [])
        h.form._render_overview = render_holdings
        self.show_values(h)
        self.assertFalse(h.form._defer_control_updates)

    def test_market_clock_runs_while_direct_startup_request_is_pending(self):
        h = self.ready()
        status = dict(label='Market closed', detail='Next session', scope='US stocks',
                      checked_at='2026-12-11', schedule_source='Calendar', state='closed')
        h.namespace['anvil'].js = SimpleNamespace(
            import_from=lambda path: SimpleNamespace(statusAt=lambda: status))
        def pending():
            self.assertTrue(h.form._startup_loading)
            self.assertFalse(h.form._defer_control_updates)
            h.form.market_status_timer_tick()
            self.assertEqual(h.form.market_status_label.text, 'Market closed')
        h.startup_hook = pending
        self.show_values(h)

    def test_direct_startup_timeout_invalidates_response_before_caching(self):
        h = self.ready()
        def load(portfolio_id, is_current):
            self.assertTrue(is_current())
            h.form.startup_deadline_timer_tick()
            self.assertFalse(is_current())
            return h.startup_result
        h.namespace['startup_workspace'] = load
        self.show_values(h)
        self.assertTrue(h.form._startup_failed)
        self.assertIsNone(h.form._current_portfolio)
        self.assertFalse(h.form._defer_control_updates)

    def test_pending_profile_completion_survives_history_failure(self):
        h = self.ready()
        h.profile_summary = {'investor_pending': True, 'investor': None}
        completed = {'investor_pending': False, 'investor': {}}
        h.namespace['account_workspace'] = lambda: {'profile': completed}
        self.show_values(h)
        h.history_error = RuntimeError('History unavailable')
        with self.assertRaisesRegex(RuntimeError, 'History unavailable'):
            h.pending.pop(0)[0]()
        h.run_idle()
        self.assertIs(h.form._profile_summary, completed)

    def test_profile_completion_rejects_account_changes_before_and_during_read(self):
        for during_read in (False, True):
            with self.subTest(during_read=during_read):
                h = self.ready()
                h.profile_summary = {'investor_pending': True, 'investor': None}
                self.show_values(h)
                calls = []
                def complete():
                    calls.append('profile')
                    h.user = User('b')
                    return {'profile': {'investor_pending': False}}
                h.namespace['account_workspace'] = complete
                if not during_read:
                    h.user = User('b')
                h.form._load_startup_profile('a')
                self.assertTrue(h.form._profile_summary['investor_pending'])
                self.assertEqual(calls, ['profile'] if during_read else [])

    def prefetch(self, h):
        callbacks = []
        h.startup_result['workspace'] = {}
        namespace = source_namespace(APP / 'client_code/workspace_cache.py', dict(
            time=lambda: 100,
            service_unavailable=service_unavailable,
            startup_performance=h.namespace['startup_performance'],
            anvil=SimpleNamespace(
                users=SimpleNamespace(get_user=lambda: h.user),
                server=SimpleNamespace(call=h.server_call, no_loading_indicator=nullcontext(),
                                       RuntimeUnavailableError=RuntimeUnavailableError,
                                       AppOfflineError=AppOfflineError, AnvilWrappedError=AnvilWrappedError),
                js=SimpleNamespace(report_exceptions=lambda fn: fn,
                    window=SimpleNamespace(setTimeout=lambda fn, ms: callbacks.append(fn))))))
        request = namespace['StartupRequest']('a', None)
        h.namespace['StartupRequest'] = namespace['StartupRequest']
        h.form._startup_request = request
        request.start(h.form.form_show)
        return request, callbacks

    def test_timeout_shows_retry_and_discards_late_saved_values(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        def slow_response():
            # The deadline must already be armed before the RPC can stall.
            self.assertEqual(h.form.startup_deadline_timer.interval, 12)
            h.form.startup_deadline_timer_tick()
        h.startup_hook = slow_response
        callbacks.pop(0)()
        while callbacks:
            callbacks.pop(0)()
        self.assertTrue(h.form._startup_failed)
        self.assertEqual(h.form.startup_region.attrs['data-portfolio-state'], 'failed')
        self.assertTrue(h.form.startup_region.visible)
        self.assertTrue(h.form.startup_retry_button.visible)
        self.assertFalse(h.form.workspace_region.visible)
        self.assertFalse(h.form._busy)
        self.assertIsNone(h.form._current_portfolio)
        self.assertIsNone(request.result)
        self.assertEqual(h.form.saved_portfolios_dropdown.placeholder, 'Saved portfolios not loaded')

    def test_timeout_retry_reloads_without_another_account_or_portfolio_request(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        reloads = []
        h.namespace['anvil'].js = SimpleNamespace(window=SimpleNamespace(
            location=SimpleNamespace(reload=lambda: reloads.append(True))))
        def slow_response():
            h.form.startup_deadline_timer_tick()
            # Anvil serializes RPCs. Even a get_user() cache miss here would
            # wait behind the original request and prevent recovery.
            h.namespace['anvil'].users.get_user = lambda: self.fail('Retry must reload immediately')
            h.form.startup_retry_click()
        h.startup_hook = slow_response
        callbacks.pop(0)()
        while callbacks:
            callbacks.pop(0)()
        self.assertEqual(reloads, [True])
        self.assertTrue(h.form._startup_failed)
        self.assertFalse(h.form._busy)
        self.assertEqual(h.form.startup_region.attrs['data-portfolio-state'], 'failed')
        self.assertIsNone(h.form._current_portfolio)
        self.assertIsNone(request.result)
        self.assertEqual([name for name, args in h.calls].count('get_portfolio_startup'), 1)

    def test_repeated_internal_service_error_is_not_shown_as_an_empty_account(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        def fail():
            raise AnvilWrappedError('Internal server error: 80c5c34f8564')
        h.startup_hook = fail
        while callbacks:
            callbacks.pop(0)()
        self.assertEqual(len(h.calls), 2)
        self.assertTrue(h.form._startup_failed)
        self.assertFalse(h.form._busy)
        self.assertFalse(h.form.workspace_region.visible)
        self.assertTrue(h.form.startup_retry_button.visible)
        self.assertEqual(request.failure, 'unavailable')

    def test_retry_after_completed_service_failure_restores_saved_values_in_place(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        def fail():
            raise AnvilWrappedError('Internal server error: 895f97b429a3')
        h.startup_hook = fail
        while callbacks:
            callbacks.pop(0)()
        self.assertTrue(h.form._startup_failed)
        self.assertFalse(h.form._startup_timed_out)
        h.startup_hook = None
        h.form.startup_retry_click()
        while callbacks:
            callbacks.pop(0)()
        h.run_idle()
        self.assertFalse(h.form._startup_failed)
        self.assertFalse(h.form._busy)
        self.assertEqual(h.form.startup_region.attrs['data-portfolio-state'], 'ready')
        self.assertFalse(h.form.startup_region.visible)
        self.assertTrue(h.form.results_section.visible)
        self.assertEqual(h.form._history, h.result)
        self.assertEqual([name for name, args in h.calls].count('get_portfolio_startup'), 3)

    def test_empty_account_is_ready_and_stops_the_deadline(self):
        h = WorkspaceHarness(defer_load=True)
        self.show_values(h)
        self.assertEqual(h.form.startup_region.attrs['data-portfolio-state'], 'ready')
        self.assertEqual(h.form.startup_deadline_timer.interval, 0)
        self.assertFalse(h.form._startup_failed)
        self.assertTrue(h.form.workspace_region.visible)
        h.form.startup_deadline_timer_tick()
        self.assertFalse(h.form._startup_failed)

    def test_market_module_failure_releases_checking_state_and_still_raises(self):
        h = self.ready()
        def fail(path):
            raise RuntimeError('Unexpected calendar module error')
        h.namespace['anvil'].js = SimpleNamespace(import_from=fail)
        with self.assertRaisesRegex(RuntimeError, 'Unexpected calendar module error'):
            h.form.market_status_timer_tick()
        self.assertFalse(h.form._market_status_loading)
        self.assertEqual(h.form.market_status_label.text, 'US market status unavailable')

    def test_prefetch_reuses_one_request_for_both_fast_and_slow_responses(self):
        for slow in (False, True):
            with self.subTest(slow=slow):
                h = self.ready()
                request, callbacks = self.prefetch(h)
                if slow:
                    h.startup_hook = h.form.form_show
                callbacks.pop(0)()
                while callbacks:
                    callbacks.pop(0)()
                h.form.form_show()
                self.assertEqual(h.calls, [('get_portfolio_startup', (None,))])
                self.assertTrue(h.form.results_section.visible)
                self.assertIs(h.form._startup_overview, request.result['overview'])
                self.assertIsNone(h.form._startup_request)
                self.assertEqual(len(h.pending), 1)  # Only history remains.

    def test_prefetched_values_cannot_apply_after_account_changes_before_delivery(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        callbacks.pop(0)()
        h.user = User('b')
        while callbacks:
            callbacks.pop(0)()
        self.assertIsNone(h.form._current_portfolio)
        self.assertFalse(h.form._busy)
        self.assertEqual(h.account_reads, 0)
        self.assertEqual(len(h.calls), 1)

    def test_recovered_prefetch_displays_saved_values_then_loads_history(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        def fail():
            h.startup_hook = None
            raise RuntimeUnavailableError('Temporary disconnect')
        h.startup_hook = fail
        callbacks.pop(0)()
        self.assertFalse(request.done)
        self.assertEqual(h.form.startup_deadline_timer.interval, 12)
        self.assertFalse(h.form.results_section.visible)
        while callbacks:
            callbacks.pop(0)()
        self.assertTrue(h.form.results_section.visible)
        self.assertIs(h.form._startup_overview, request.result['overview'])
        self.assertIsNone(h.form._startup_request)
        self.assertEqual([name for name, args in h.calls], ['get_portfolio_startup'] * 2)
        h.run_idle()
        self.assertEqual(h.form._history, h.result)
        self.assertFalse(h.form._busy)
        self.assertFalse(h.form._startup_loading)

    def test_failed_prefetch_releases_controls_without_retrying_or_enabling_partial_data(self):
        h = self.ready()
        request, callbacks = self.prefetch(h)
        def fail():
            raise RuntimeError('Unexpected startup transport failure')
        h.startup_hook = fail
        with self.assertRaisesRegex(RuntimeError, 'Unexpected startup transport failure'):
            callbacks.pop(0)()
        while callbacks:
            callbacks.pop(0)()
        self.assertFalse(h.form._busy)
        self.assertFalse(h.form._startup_loading)
        self.assertFalse(h.form.results_section.visible)
        self.assertIsNone(h.form._current_portfolio)
        self.assertEqual(h.pending, [])
        self.assertEqual(len(h.calls), 1)

    def test_saved_values_are_visible_before_history_request_or_editor_work(self):
        h = self.ready()
        self.show_values(h)
        self.assertEqual(h.calls, [('get_portfolio_startup', (None,))])
        self.assertTrue(h.form.workspace_region.visible)
        self.assertTrue(h.form.results_section.visible)
        self.assertTrue(h.form.overview_panel.visible)
        self.assertFalse(h.form.startup_region.visible)
        self.assertIs(h.form._startup_overview, h.startup_result['overview'])
        self.assertIsNone(h.form._history)
        self.assertTrue(h.form._busy)
        self.assertTrue(h.form._startup_loading)
        self.assertIn('overview', h.rendered)
        self.assertFalse(hasattr(h.form, 'transaction_years_panel'))
        self.assertIn('Loading chart history', h.form.readout_tab_context.text)
        resets = h.form.portfolio_holdings_form.reset_count
        # A repeated show event cannot schedule another startup/history load.
        h.form.form_show()
        h.pending.pop(0)[0]()
        self.assertEqual([name for name, args in h.calls], ['get_portfolio_startup', 'get_portfolio_history'])
        self.assertIsNone(h.form._startup_overview)
        self.assertEqual(h.form._history, h.result)
        self.assertFalse(h.form._startup_loading)
        self.assertFalse(h.form._busy)
        self.assertTrue(h.form.results_section.visible)
        self.assertEqual(h.form.portfolio_holdings_form.reset_count, resets)
        self.assertIs(h.form.portfolio_holdings_form.contexts[-1][1]['snapshot'], h.history_result['holdings'])
        h.run_idle()
        self.assertEqual(h.form.transaction_years_panel.items_assignments, 1)

    def test_linked_portfolio_is_requested_directly(self):
        h = self.ready()
        h.form._initial_portfolio_id = 'p1'
        self.show_values(h)
        self.assertEqual(h.calls, [('get_portfolio_startup', ('p1',))])

    def test_empty_account_finishes_without_history_request(self):
        h = WorkspaceHarness(defer_load=True)
        self.show_values(h)
        self.assertEqual(len(h.calls), 1)
        self.assertFalse(h.form._startup_loading)
        self.assertFalse(h.form._busy)
        self.assertEqual(h.form._readout_page, 'transactions')

    def test_saved_inputs_without_analysis_open_the_editor(self):
        h = self.ready()
        h.startup_result['overview'] = None
        self.show_values(h)
        self.assertEqual(len(h.calls), 1)
        self.assertIsNone(h.form._history)
        self.assertFalse(h.form._busy)
        self.assertEqual(h.form._readout_page, 'transactions')
        self.assertEqual(h.form.transactions[0]['ticker'], 'TEST')

    def test_unavailable_link_displays_expected_error_and_releases_controls(self):
        h = self.ready()
        h.startup_result = dict(ok=False, message='This portfolio is no longer available to your account.')
        self.show_values(h)
        self.assertEqual(h.portfolio_statuses[-1], (h.startup_result['message'], True))
        self.assertIsNone(h.form._history)
        self.assertFalse(h.form._busy)
        self.assertEqual(len(h.calls), 1)

    def test_account_change_during_values_request_does_not_apply_values(self):
        h = self.ready()
        h.startup_hook = lambda: setattr(h, 'user', User('b'))
        self.show_values(h)
        self.assertIsNone(h.form._current_portfolio)
        self.assertIsNone(h.form._startup_overview)
        self.assertEqual(h.account_reads, 0)

    def test_account_change_before_history_skips_request_and_clears_snapshot(self):
        h = self.ready()
        self.show_values(h)
        h.user = User('b')
        h.pending.pop(0)[0]()
        self.assertEqual(len(h.calls), 1)
        self.assertIsNone(h.form._history)
        self.assertIsNone(h.form._startup_overview)
        self.assertFalse(h.form.results_section.visible)

    def test_account_change_during_history_discards_response(self):
        h = self.ready()
        self.show_values(h)
        h.history_hook = lambda: setattr(h, 'user', User('b'))
        h.pending.pop(0)[0]()
        self.assertIsNone(h.form._history)
        self.assertIsNone(h.form._startup_overview)
        self.assertFalse(h.form._busy)

    def test_new_portfolio_while_history_is_pending_cannot_be_replaced(self):
        h = self.ready()
        self.show_values(h)
        replacement = Portfolio('p2')
        replacement.update(risk_free_rate=3, transactions=[])
        h.history_hook = lambda: h.form._apply_portfolio(replacement)
        h.pending.pop(0)[0]()
        self.assertIs(h.form._current_portfolio, replacement)
        self.assertIsNone(h.form._history)

    def test_deleted_portfolio_clears_values_and_opens_new_workspace(self):
        h = self.ready()
        self.show_values(h)
        h.history_result = dict(ok=False, message='This portfolio is no longer available to your account.')
        h.pending.pop(0)[0]()
        self.assertIsNone(h.form._current_portfolio)
        self.assertIsNone(h.form._startup_overview)
        self.assertFalse(h.form._busy)
        self.assertTrue(h.portfolio_statuses[-1][1])

    def test_inputs_changed_elsewhere_replace_snapshot_with_current_editor(self):
        h = self.ready()
        self.show_values(h)
        h.history_result['analysis'] = None
        h.history_result['portfolio']['transactions'][0]['shares'] = 7
        h.pending.pop(0)[0]()
        self.assertIsNone(h.form._startup_overview)
        self.assertIsNone(h.form._history)
        self.assertFalse(h.form._busy)
        self.assertEqual(h.form._readout_page, 'transactions')
        self.assertEqual(h.form._read_transactions()[0]['shares'], 7)

    def test_unexpected_history_error_propagates_and_removes_partial_analysis(self):
        h = self.ready()
        self.show_values(h)
        h.history_error = RuntimeError('History transport failure')
        with self.assertRaisesRegex(RuntimeError, 'History transport failure'):
            h.pending.pop(0)[0]()
        self.assertIsNone(h.form._startup_overview)
        self.assertIsNone(h.form._history)
        self.assertFalse(h.form._busy)
        self.assertFalse(h.form._startup_loading)
        self.assertFalse(h.form.results_section.visible)
        self.assertNotIn('Loading chart history', h.statuses[-1][0])


class HoldingsSnapshotTests(unittest.TestCase):
    def fixture(self):
        from test_holdings_dashboard import point, source
        from client_test_loader import client_module, PACKAGE
        functions = vars(client_module('holdings_dashboard'))
        path = APP / 'client_code/Components/PortfolioHoldings/__init__.py'
        names = Names(path.with_name('form_template.html').read_text())
        class Template:
            def __init__(self, **properties):
                for name in names.names:
                    setattr(self, name, Control())
                self.dom_nodes = {name: SimpleNamespace(open=False) for name in names.dom_nodes}
                for node in self.dom_nodes.values():
                    node.hasAttribute = lambda name, node=node: name == 'open' and node.open
        tree = ast.parse(path.read_text())
        tree.body = [node for node in tree.body if isinstance(node, ast.ClassDef)]
        namespace = dict(functions, PortfolioHoldingsTemplate=Template,
                         __package__=PACKAGE + '.Components.PortfolioHoldings',
                         __spec__=None,
                         handle=lambda *args: lambda fn: fn,
                         defer=lambda *args, **kwargs: None)
        namespace['history_imports'] = []
        def import_client(name, globals=None, locals=None, fromlist=(), level=0):
            if level and name == 'holdings_dashboard':
                namespace['history_imports'].extend(fromlist)
                return SimpleNamespace(**{key: namespace[key] for key in fromlist})
            return builtins.__import__(name, globals, locals, fromlist, level)
        namespace['__builtins__'] = dict(vars(builtins), __import__=import_client)
        exec(compile(tree, str(path), 'exec'), namespace)
        form = namespace['PortfolioHoldings']()
        analysis = source([point(100, 1), point(100, 2), point(110, 2), point(110, 2)])
        snapshot = functions['build_dashboard'](analysis)
        return form, analysis, snapshot, namespace

    def test_header_clicks_toggle_and_switch_sort_without_loading_history(self):
        form, analysis, snapshot, namespace = self.fixture()
        base = snapshot['rows'][0]
        snapshot['rows'] = [dict(base, symbol='ALPHA', weight=.2, **{'return': -.1}),
                            dict(base, symbol='BRAVO', weight=.8, **{'return': .2})]
        form.set_startup_snapshot(snapshot)
        def symbols():
            return [row['symbol'] for row in form.holdings_panel.items]
        def click(key):
            form.sort_click(SimpleNamespace(currentTarget=SimpleNamespace(getAttribute=lambda name: key)))
        self.assertEqual(symbols(), ['BRAVO', 'ALPHA'])
        self.assertEqual(form.weight_header.attrs['aria-sort'], 'descending')
        click('weight')
        self.assertEqual(symbols(), ['ALPHA', 'BRAVO'])
        self.assertEqual(form.weight_header.attrs['aria-sort'], 'ascending')
        click('symbol')
        self.assertEqual(symbols(), ['ALPHA', 'BRAVO'])
        self.assertEqual(form.symbol_header.attrs['aria-sort'], 'ascending')
        self.assertEqual(form.weight_header.attrs['aria-sort'], 'none')
        click('symbol')
        self.assertEqual(symbols(), ['BRAVO', 'ALPHA'])
        self.assertEqual(form.symbol_header.attrs['aria-sort'], 'descending')
        click('return')
        self.assertEqual(symbols(), ['BRAVO', 'ALPHA'])
        self.assertEqual(form.return_header.attrs['aria-sort'], 'descending')
        self.assertEqual(form.symbol_header.attrs['aria-sort'], 'none')
        self.assertEqual(form.value_label.text, '$110.00')
        self.assertEqual(namespace['history_imports'], [])

    def test_sort_order_survives_filters_and_snapshot_refresh(self):
        form, analysis, snapshot, namespace = self.fixture()
        base = snapshot['rows'][0]
        snapshot['rows'] = [dict(base, symbol='BRAVO', shares=20), dict(base, symbol='ALPHA', shares=2)]
        form.set_startup_snapshot(snapshot)
        event = SimpleNamespace(currentTarget=SimpleNamespace(getAttribute=lambda name: 'shares'))
        form.sort_click(event)
        form.sort_click(event)
        form.search_box.text = 'BRAVO'
        form.table_filter_change()
        self.assertEqual([row['symbol'] for row in form.holdings_panel.items], ['BRAVO'])
        form.search_box.text = ''
        form.table_filter_change()
        updated = copy.deepcopy(snapshot)
        updated['rows'][0]['shares'] = 1
        form.set_startup_snapshot(updated)
        self.assertEqual([row['symbol'] for row in form.holdings_panel.items], ['BRAVO', 'ALPHA'])
        self.assertEqual(form.shares_header.attrs['aria-sort'], 'ascending')
        self.assertEqual(namespace['history_imports'], [])

    def test_closed_activity_does_not_delay_values_and_background_preparation_is_reused(self):
        form, analysis, snapshot, namespace = self.fixture()
        snapshot['activity_groups'] = [dict(key='opened', title='Opened', symbols=['TEST'])]
        assignments = form.activity_panel.items_assignments
        form.set_startup_snapshot(snapshot)
        self.assertEqual(form.value_label.text, '$110.00')
        self.assertEqual(form.activity_panel.items_assignments, assignments)
        form.prepare_activity()
        self.assertEqual(form.activity_panel.items[0]['chips'], [{'symbol': 'TEST', 'kind': 'opened'}])
        event = SimpleNamespace(currentTarget=form.dom_nodes['activity_details'])
        event.currentTarget.open = True
        form.activity_toggle(event)
        form.prepare_activity()
        self.assertEqual(form.activity_panel.items_assignments, assignments + 1)

    def test_opening_activity_early_loads_current_quarter_and_updates_when_quarter_changes(self):
        form, analysis, snapshot, namespace = self.fixture()
        snapshot['activity_groups'] = [dict(key='opened', title='Opened', symbols=['TEST'])]
        form.set_startup_snapshot(snapshot)
        event = SimpleNamespace(currentTarget=form.dom_nodes['activity_details'])
        event.currentTarget.open = True
        form.activity_toggle(event)
        self.assertEqual(form.activity_panel.items[0]['count_text'], '1')
        updated = copy.deepcopy(snapshot)
        updated['activity_groups'] = []
        form.set_startup_snapshot(updated)
        self.assertEqual(form.activity_panel.items, [])
        self.assertTrue(form.no_activity_label.visible)

    def test_closed_activity_uses_latest_snapshot_on_reopening_and_clears_on_reset(self):
        form, analysis, snapshot, namespace = self.fixture()
        snapshot['activity_groups'] = [dict(key='opened', title='Opened', symbols=['TEST'])]
        form.set_startup_snapshot(snapshot)
        form.prepare_activity()
        updated = copy.deepcopy(snapshot)
        updated['activity_groups'][0]['symbols'] = ['NEXT']
        form.set_startup_snapshot(updated)
        form.activity_toggle(SimpleNamespace(currentTarget=SimpleNamespace(open=True)))
        self.assertEqual(form.activity_panel.items[0]['chips'][0]['symbol'], 'NEXT')
        form.reset_workspace()
        form.prepare_activity()
        self.assertEqual(form.activity_panel.items, [])

    def test_snapshot_filters_work_and_full_history_restores_quarter_navigation(self):
        form, analysis, snapshot, namespace = self.fixture()
        form.set_startup_snapshot(snapshot)
        self.assertFalse(form.quarter_dropdown.enabled)
        self.assertTrue(form.dashboard_region.visible)
        self.assertEqual(form.value_label.text, '$110.00')
        self.assertEqual(len(form.holdings_panel.items), 1)
        form.search_box.text = 'missing'
        form.table_filter_change()
        self.assertEqual(form.holdings_panel.items, [])
        form.search_box.text = ''
        form.table_filter_change()
        preview_rows = form.holdings_panel.items
        self.assertEqual(namespace['history_imports'], [])
        form.set_analysis(analysis)
        form.redraw()
        self.assertTrue(form.quarter_dropdown.enabled)
        self.assertEqual(form.holdings_panel.items, preview_rows)

    def test_history_reuses_visible_rows_and_does_not_recalculate_latest_quarter(self):
        form, analysis, snapshot, namespace = self.fixture()
        form.set_startup_snapshot(snapshot)
        rows = form.holdings_panel.items
        assignments = form.holdings_panel.items_assignments
        activity_assignments = form.activity_panel.items_assignments
        def forbidden(*args, **kwargs):
            raise AssertionError('Latest snapshot was recalculated in the browser')
        namespace['build_dashboard'] = forbidden
        namespace['quarter_periods'] = forbidden
        form.set_analysis(analysis, snapshot=copy.deepcopy(snapshot))
        form.redraw()
        self.assertIs(form.holdings_panel.items, rows)
        self.assertEqual(form.holdings_panel.items_assignments, assignments)
        self.assertEqual(form.activity_panel.items_assignments, activity_assignments)
        self.assertTrue(form.quarter_dropdown.enabled)
        self.assertEqual(len(form.quarter_dropdown.items), len(snapshot['periods']))
        self.assertEqual(namespace['history_imports'], [])

    def test_changed_history_replaces_rows_without_losing_filters(self):
        form, analysis, snapshot, namespace = self.fixture()
        form.set_startup_snapshot(snapshot)
        form.search_box.text = 'Technology'
        form.table_filter_change()
        updated = copy.deepcopy(snapshot)
        updated['rows'][0]['sector'] = 'Industrials'
        assignments = form.holdings_panel.items_assignments
        form.set_analysis(analysis, snapshot=updated)
        form.redraw()
        self.assertEqual(form.search_box.text, 'Technology')
        self.assertEqual(form.holdings_panel.items, [])
        self.assertEqual(form.holdings_panel.items_assignments, assignments + 1)

    def test_other_quarters_still_calculate_from_complete_history(self):
        form, analysis, snapshot, namespace = self.fixture()
        form.set_startup_snapshot(snapshot)
        form.set_analysis(analysis, snapshot=copy.deepcopy(snapshot))
        form.redraw()
        form.quarter_dropdown.selected_value = snapshot['periods'][0]['key']
        form.quarter_change()
        self.assertEqual(form._snapshot, namespace['build_dashboard'](analysis, quarter_key=snapshot['periods'][0]['key']))
        self.assertEqual(form.value_label.text, '$100.00')
        self.assertEqual(namespace['history_imports'], ['build_dashboard'])


if __name__ == '__main__':
    unittest.main()
