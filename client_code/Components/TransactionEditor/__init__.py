"""Transactions controls, constructed after the opening holdings view."""
from ._anvil_designer import TransactionEditorTemplate


class TransactionEditor(TransactionEditorTemplate):
  def __init__(self, owner, **properties):
    self.owner = owner
    super().__init__(**properties)
    for name in (
      'sample_button', 'toggle_image_import_button', 'image_import_region',
      'holdings_image_loader', 'read_image_button', 'clear_image_import_button',
      'pdf_import_options', 'pdf_start_page_box', 'pdf_end_page_box', 'pdf_password_box',
      'holdings_image_preview', 'image_import_status_region', 'image_import_status_label',
      'image_import_review_region', 'image_import_count_label', 'image_import_warnings_label',
      'image_import_date_picker', 'image_import_mode_dropdown', 'image_import_rows_panel',
      'apply_image_import_button', 'transaction_view_dropdown', 'regroup_button',
      'collapse_prior_years_button', 'collapse_all_button', 'expand_all_button',
      'transaction_view_help', 'transactions_empty_region', 'holdings_panel',
      'transaction_years_panel', 'add_button'
    ):
      setattr(owner, name, getattr(self, name))

  def bind(self):
    self.toggle_image_import_button.set_event_handler('click', self.owner.toggle_image_import_button_click)
    self.holdings_image_loader.set_event_handler('change', self.owner.holdings_image_loader_change)
    self.clear_image_import_button.set_event_handler('click', self.owner.clear_image_import_button_click)
    self.read_image_button.set_event_handler('click', self.owner.read_image_button_click)
    self.image_import_rows_panel.set_event_handler('x-import-row-changed', self.owner.image_import_review_change)
    self.image_import_mode_dropdown.set_event_handler('change', self.owner.image_import_review_change)
    self.apply_image_import_button.set_event_handler('click', self.owner.apply_image_import_button_click)
    self.transaction_years_panel.set_event_handler('x-group-collapsed', self.owner.transaction_group_collapsed)
    self.transaction_view_dropdown.set_event_handler('change', self.owner.transaction_view_change)
    self.regroup_button.set_event_handler('click', self.owner.transaction_view_change)
    self.collapse_all_button.set_event_handler('click', self.owner.collapse_all_button_click)
    self.expand_all_button.set_event_handler('click', self.owner.expand_all_button_click)
    self.collapse_prior_years_button.set_event_handler('click', self.owner.collapse_prior_years_click)
    self.holdings_panel.set_event_handler('x-holding-changed', self.owner.portfolio_inputs_change)
    self.transaction_years_panel.set_event_handler('x-holding-changed', self.owner.portfolio_inputs_change)
    self.add_button.set_event_handler('click', self.owner.add_button_click)
    self.sample_button.set_event_handler('click', self.owner.sample_button_click)
    self.holdings_panel.set_event_handler('x-remove-holding', self.owner.holdings_panel_remove_holding)
    self.transaction_years_panel.set_event_handler('x-remove-holding', self.owner.holdings_panel_remove_holding)
