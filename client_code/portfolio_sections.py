"""Deferred dashboard layouts. No portfolio data is copied or cached here."""


def create_section(name, owner):
  if name == 'transactions':
    from .Components.TransactionEditor import TransactionEditor
    return TransactionEditor(owner)
  if name == 'allocation':
    from .Components.AllocationView import AllocationView
    return AllocationView(owner)
  if name == 'performance':
    from .Components.PerformanceView import PerformanceView
    return PerformanceView(owner)
  raise ValueError("Unknown portfolio section")


def initialize_section(self, name):
  if name == 'allocation':
    self.allocation_map_region.visible = False
    self.allocation_history_plot.config = {"displayModeBar": False, "responsive": True, "scrollZoom": False}
    self.allocation_view_dropdown.items = [("Sectors", "sector"), ("Securities", "security")]
    self.allocation_view_dropdown.selected_value = "sector"
    self.allocation_quarter_dropdown.items = [("Latest", "latest")]
    self.allocation_quarter_dropdown.selected_value = "latest"
    self.allocation_position_dropdown.items = [("All positions", "all"), ("Open positions", "open"), ("Closed positions", "closed")]
    self.allocation_position_dropdown.selected_value = "all"
  if name == 'transactions':
    self.image_import_region.visible = False
    self.image_import_review_region.visible = False
    self.holdings_image_preview.visible = False
    self.pdf_import_options.visible = False
    self.image_import_date_picker.date = None
    self.image_import_mode_dropdown.items = [
      ("Add to current transactions", "append"),
      ("Replace current transactions", "replace"),
    ]
    self.image_import_mode_dropdown.selected_value = "append"
    self.transaction_view_dropdown.items = [("Group by date", "date"), ("Entry order", "entry"), ("Group by security", "security"), ("Group by year", "year")]
    self.transaction_view_dropdown.selected_value = "date"
    self.regroup_button.visible = False
  if name == 'performance':
    self.chart_trade_region.visible = False
    self.timeframe_dropdown.items = [
      ("1 month", "1M"), ("3 months", "3M"), ("6 months", "6M"),
      ("Year to date", "YTD"), ("1 year", "1Y"), ("3 years", "3Y"), ("5 years", "5Y"),
      ("All history", "ALL"), ("Custom dates", "CUSTOM"),
    ]
    self.timeframe_dropdown.selected_value = "3Y"
    self.timeframe_dropdown.visible = False
    self.benchmark_dropdown.items = [("S&P 500 index", "sp500")]
    self.benchmark_dropdown.selected_value = "sp500"
    self.benchmark_return_dropdown.items = [
      ("Total return · dividends reinvested", "total"),
      ("Price return · excludes dividends", "price"),
    ]
    self.benchmark_return_dropdown.selected_value = "total"
    for plot in (self.performance_plot, self.drawdown_plot, self.quarterly_plot):
      plot.config = {"displayModeBar": False, "displaylogo": False, "responsive": True, "scrollZoom": False}
    self.custom_period_region.visible = False
    if self._history is not None:
      self.comparison_start_picker.date = self._date_from_iso(self._history["series"][0]["date"])
      self.comparison_end_picker.date = self._date_from_iso(self._history["series"][-1]["date"])
    self._update_benchmark_options()
