"""Allocation controls, constructed after the opening holdings view."""
from ._anvil_designer import AllocationViewTemplate


class AllocationView(AllocationViewTemplate):
  def __init__(self, owner, **properties):
    self.owner = owner
    super().__init__(**properties)
    for name in (
      'allocation_legend_label', 'allocation_view_dropdown', 'allocation_quarter_dropdown',
      'sector_empty_label', 'sector_panel', 'allocation_change_label', 'allocation_history_plot',
      'allocation_history_title_label', 'allocation_history_status_label', 'sector_period_label',
      'allocation_value_label', 'allocation_count_label', 'allocation_largest_label',
      'allocation_top5_label', 'allocation_sector_count_label', 'allocation_largest_sector_label',
      'sector_status_label', 'allocation_map_region', 'allocation_map_plot',
      'select_all_securities_button', 'allocation_search_box', 'allocation_position_dropdown',
      'selection_status_label', 'security_panel', 'allocation_filter_empty_label'
    ):
      setattr(owner, name, getattr(self, name))

  def bind(self):
    self.sector_panel.set_event_handler('x-allocation-hover', self.owner.allocation_row_hover)
    self.allocation_history_plot.set_event_handler('plot_hover', self.owner.allocation_chart_hover)
    self.allocation_history_plot.set_event_handler('plot_unhover', self.owner.allocation_chart_unhover)
    self.allocation_view_dropdown.set_event_handler('change', self.owner.allocation_snapshot_change)
    self.allocation_quarter_dropdown.set_event_handler('change', self.owner.allocation_snapshot_change)
    self.allocation_history_plot.set_event_handler('plot_click', self.owner.allocation_history_click)
    self.allocation_search_box.set_event_handler('change', self.owner.allocation_search_change)
    self.allocation_position_dropdown.set_event_handler('change', self.owner.allocation_filter_change)
    self.security_panel.set_event_handler('x-sector-changed', self.owner.security_sector_change)
    self.security_panel.set_event_handler('x-security-selection-changed', self.owner.security_selection_change)
    self.select_all_securities_button.set_event_handler('click', self.owner.select_all_securities_button_click)

  def allocation_holdings_toggle(self, event):
    return self.owner.allocation_holdings_toggle(event)

  def allocation_hover_leave(self, event):
    return self.owner.allocation_hover_leave(event)
