"""Performance controls, constructed after the opening holdings view."""
from ._anvil_designer import PerformanceViewTemplate


class PerformanceView(PerformanceViewTemplate):
  def __init__(self, owner, **properties):
    self.owner = owner
    super().__init__(**properties)
    for name in (
      'performance_heading_label', 'expand_charts_button', 'manager_weighted_button',
      'equal_weighted_button', 'range_1m_button', 'range_3m_button', 'range_6m_button',
      'range_ytd_button', 'range_1y_button', 'range_3y_button', 'range_5y_button',
      'range_all_button', 'range_custom_button', 'weighting_method_label', 'timeframe_dropdown',
      'benchmark_dropdown', 'benchmark_return_dropdown', 'benchmark_status_label',
      'custom_period_region', 'comparison_start_picker', 'comparison_end_picker',
      'comparison_period_label', 'window_return_caption', 'window_return_label',
      'benchmark_return_label', 'window_excess_label', 'window_annualized_label',
      'show_trades_checkbox', 'view_chart_trades_button', 'reset_chart_zoom_button',
      'trade_markers_status_label', 'chart_trade_region', 'chart_trade_title_label',
      'close_chart_trades_button', 'chart_trade_panel', 'performance_plot',
      'quarterly_period_label', 'quarterly_plot', 'quarterly_panel', 'drawdown_plot',
      'volatility_label', 'benchmark_volatility_label', 'sharpe_label', 'benchmark_sharpe_label',
      'risk_status_label'
    ):
      setattr(owner, name, getattr(self, name))

  def bind(self):
    self.performance_plot.set_event_handler('plot_click', self.owner.chart_trade_click)
    self.drawdown_plot.set_event_handler('plot_click', self.owner.chart_trade_click)
    self.chart_trade_panel.set_event_handler('x-open-chart-transaction', self.owner.chart_transaction_choice)
    self.view_chart_trades_button.set_event_handler('click', self.owner.view_chart_trades_click)
    self.close_chart_trades_button.set_event_handler('click', self.owner.close_chart_trades_click)
    self.expand_charts_button.set_event_handler('click', self.owner.expand_charts_click)
    self.reset_chart_zoom_button.set_event_handler('click', self.owner.reset_chart_zoom_click)
    self.range_1m_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_3m_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_6m_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_ytd_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_1y_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_3y_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_5y_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_all_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.range_custom_button.set_event_handler('click', self.owner.timeframe_shortcut_click)
    self.manager_weighted_button.set_event_handler('click', self.owner.performance_weighting_click)
    self.equal_weighted_button.set_event_handler('click', self.owner.performance_weighting_click)
    self.timeframe_dropdown.set_event_handler('change', self.owner.comparison_inputs_change)
    self.benchmark_dropdown.set_event_handler('change', self.owner.comparison_inputs_change)
    self.benchmark_return_dropdown.set_event_handler('change', self.owner.comparison_inputs_change)
    self.comparison_start_picker.set_event_handler('change', self.owner.comparison_inputs_change)
    self.comparison_end_picker.set_event_handler('change', self.owner.comparison_inputs_change)
    self.show_trades_checkbox.set_event_handler('change', self.owner.comparison_inputs_change)

  def performance_details_toggle(self, event):
    return self.owner.performance_details_toggle(event)
