"""Editing and chart interactions loaded on first use, after the opening view.

Functions operate on the retained Form's state; they do not duplicate portfolio
state, authorization, validation, or save logic.
"""
from datetime import date
import math
import anvil.server
import anvil.users
import anvil.js
from anvil import set_url_hash
from .workspace_cache import invalidate_workspace

def _import_file_is_pdf(self):
  uploaded = self.holdings_image_loader.file
  return uploaded is not None and (
    str(getattr(uploaded, "content_type", "") or "").lower() == "application/pdf"
    or str(getattr(uploaded, "name", "") or "").lower().endswith(".pdf")
  )


def _read_pdf_page_range(self):
  pages = []
  for value, label, default in (
    (self.pdf_start_page_box.text, "start", 1),
    (self.pdf_end_page_box.text, "end", None),
  ):
    text = str("" if value is None else value).strip()
    if not text:
      pages.append(default)
      continue
    try:
      number = float(text)
    except (TypeError, ValueError):
      raise ValueError("Enter a whole-number %s page." % label)
    if not math.isfinite(number) or number < 1 or number != int(number):
      raise ValueError("Enter a whole-number %s page greater than zero." % label)
    pages.append(int(number))
  first, last = pages
  first = first if first is not None else 1
  if last is not None and (last < first or last - first + 1 > 20):
    raise ValueError("Choose a PDF range of 1–20 pages, with the end on or after the start.")
  return first, last


def holdings_image_loader_change(self, **event_args):
  if self._busy:
    return
  image = self.holdings_image_loader.file
  is_pdf = self._import_file_is_pdf()
  self._image_import_rows = []
  self.image_import_rows_panel.items = []
  self.image_import_review_region.visible = False
  self.holdings_image_preview.source = image if image is not None and not is_pdf else ""
  self.holdings_image_preview.visible = image is not None and not is_pdf
  self.pdf_import_options.visible = is_pdf
  self.pdf_start_page_box.text = "1"
  self.pdf_end_page_box.text = ""
  self.pdf_password_box.text = ""
  self._set_image_import_status(("PDF ready. Choose your page range, then read and review the positions." if is_pdf else "Image ready. Read it, then review the detected positions.") if image is not None else "")
  self._update_image_import_controls()


def read_image_button_click(self, **event_args):
  image = self.holdings_image_loader.file
  if self._busy or image is None:
    return
  if image.length > 10 * 1024 * 1024:
    self._set_image_import_status("Choose a PDF or image smaller than 10 MB.", is_error=True)
    return
  try:
    first_page, last_page = self._read_pdf_page_range() if self._import_file_is_pdf() else (1, None)
  except ValueError as error:
    self._set_image_import_status(str(error), is_error=True)
    return
  self._set_busy(True)
  self.read_image_button.text = "Reading file…"
  self._set_image_import_status("Reading the file. Scanned PDF pages may take longer. Current transactions stay in place until you apply the reviewed rows.")
  self._image_import_rows = []
  self.image_import_rows_panel.items = []
  self.image_import_review_region.visible = False
  try:
    reader = anvil.js.import_from("./_/theme/holdings-file-reader.js")
    image_url = image.get_url()
    if image_url is None:
      input_node = anvil.js.get_dom_node(self.holdings_image_loader).querySelector("input[type=file]")
      native_files = getattr(input_node, "files", None)
      if native_files is None or len(native_files) == 0:
        self._set_image_import_status("Choose the file again, then retry reading it.", is_error=True)
        return
      image_url = native_files[0]
    extracted = reader.readHoldingsFile(image_url, first_page, last_page, str(self.pdf_password_box.text or ""))
    if not extracted["ok"]:
      self._set_image_import_status(extracted["message"], is_error=True)
      return
    self._set_image_import_status("Text read. Organizing the detected positions for your review…")
    pdf_summary = ""
    if extracted["document_kind"] == "pdf":
      pdf_summary = "PDF pages %s of %d." % (
        ", ".join(str(page) for page in extracted["pages_read"]), extracted["total_pages"]
      )
      result = anvil.server.call("parse_holdings_document_text", extracted["page_blocks"])
    else:
      result = anvil.server.call("parse_holdings_image_text", extracted["blocks"])
    if not result["ok"]:
      self._set_image_import_status((result["message"] + " " + pdf_summary).strip(), is_error=True)
      return
    self._image_import_rows = result["rows"]
    existing_symbols = set(self._security_key(row) for row in self.transactions if row.get("ticker"))
    for row in self._image_import_rows:
      if self._security_key(row) in existing_symbols:
        row["notes"] = (row.get("notes", "") + " This security already has transactions in this portfolio; check for duplicate positions.").strip()
    self.image_import_rows_panel.items = self._image_import_rows
    warnings = list(extracted.get("warnings", [])) + result.get("warnings", [])
    self.image_import_warnings_label.text = "\n".join(warnings)
    self.image_import_warnings_label.visible = bool(warnings)
    self.image_import_review_region.visible = True
    self._set_image_import_status((result["message"] + " " + pdf_summary).strip())
  finally:
    self.read_image_button.text = "Read file"
    self._set_busy(False)


def apply_image_import_button_click(self, **event_args):
  if self._busy:
    return
  imported = []
  fallback_date = self.image_import_date_picker.date
  try:
    for index, row in enumerate(self._image_import_rows, start=1):
      if not row.get("include", True):
        continue
      ticker = str(row.get("ticker") or "").strip().upper()
      if not 1 <= len(ticker) <= 40:
        raise ValueError("Import row %d: enter a ticker symbol of 1–40 characters." % index)
      trade_date = row.get("trade_date") or fallback_date
      if trade_date is None:
        raise ValueError("Import row %d: choose a snapshot / trade date, or set the fallback date above." % index)
      if self.as_of_date_picker.date is not None and trade_date > self.as_of_date_picker.date:
        raise ValueError("Import row %d: the date must be on or before the analysis date." % index)
      action = row.get("action", "Buy")
      if action not in ("Buy", "Sell"):
        raise ValueError("Import row %d: choose Buy or Sell." % index)
      shares = self._parse_number(row.get("shares"), "share count", index)
      if shares <= 0:
        raise ValueError("Import row %d: shares must be greater than zero." % index)
      raw_price = row.get("trade_price")
      price = None
      if raw_price is not None and str(raw_price).strip():
        price = self._parse_number(raw_price, "price per share", index)
        if price <= 0:
          raise ValueError("Import row %d: price per share must be greater than zero." % index)
      transaction = self._new_transaction(ticker, trade_date, action, str(shares), price)
      transaction["_collapsed"] = True
      imported.append(transaction)
    if not imported:
      raise ValueError("Select at least one detected row to import.")
    replacing = self.image_import_mode_dropdown.selected_value == "replace"
    if len(imported) + (0 if replacing else len(self.transactions)) > 1000:
      raise ValueError("A portfolio can contain up to 1,000 transactions. Import fewer rows or replace the current transactions.")
  except ValueError as error:
    self._set_image_import_status(str(error), is_error=True)
    return
  if replacing:
    self._collapsed_transaction_years.clear()
    self._collapsed_transaction_dates.clear()
    self._date_groups_on = None
  else:
    self._commit_transaction_inputs()
  self.transactions = imported if replacing else self.transactions + imported
  self._refresh_transactions()
  self._mark_portfolio_dirty()
  self._show_results(False)
  count = len(imported)
  self._clear_image_import()
  self._set_image_import_status("Imported %d row%s. Changes save automatically; Refresh updates prices." % (count, "" if count == 1 else "s"))
  self._set_status("Imported positions ready — sync history to calculate the updated readout.")


def _ensure_transaction_rows(self):
  self._ensure_section("transactions")
  if not self._transaction_rows_dirty:
    return
  from .transaction_groups import group_transactions_by_date, group_transactions_by_year
  self.transactions_empty_region.visible = not bool(self.transactions)
  self.add_button.text = "Add A Security!" if not self.transactions else "Add security / transaction"
  view = self.transaction_view_dropdown.selected_value
  grouped = view == "security"
  by_year = view == "year"
  by_date = view == "date"
  sections = by_year or by_date
  self.regroup_button.visible = grouped or sections
  self.collapse_prior_years_button.visible = sections
  self.collapse_prior_years_button.text = "Collapse older dates" if by_date else "Collapse prior years"
  self.collapse_all_button.text = "Collapse sections" if sections else "Collapse all"
  self.expand_all_button.text = "Expand sections" if sections else "Expand all"
  for row in self.transactions:
    row["_security_group"] = ""
    row["_security_group_detail"] = ""
  visible_rows = list(self.transactions)
  if grouped:
    groups = {}
    for row in self.transactions:
      groups.setdefault(self._security_key(row), []).append(row)
    visible_rows = []
    for key in sorted(groups, key=lambda value: (not bool(value), value)):
      group = groups[key]
      buys = sum(1 for row in group if row.get("action", "Buy") == "Buy")
      sells = len(group) - buys
      group[0]["_security_group"] = key or "Unassigned security"
      group[0]["_security_group_detail"] = "%d transaction%s · %d buy%s · %d sell%s" % (
        len(group), "" if len(group) == 1 else "s", buys, "" if buys == 1 else "s",
        sells, "" if sells == 1 else "s",
      )
      visible_rows.extend(group)
  # Callers commit editors before user-initiated rebuilds. Do not commit here:
  # Sync and portfolio replacement already supplied the authoritative rows.
  self.holdings_panel.raise_event_on_children("x-set-editable", editable=False)
  self.transaction_years_panel.raise_event_on_children("x-set-editable", editable=False)
  self.holdings_panel.visible = bool(self.transactions) and not sections
  self.transaction_years_panel.visible = bool(self.transactions) and sections
  if by_date:
    self.holdings_panel.items = []
    self._date_groups_on = date.today()
    self.transaction_years_panel.items = group_transactions_by_date(
      self.transactions, self._collapsed_transaction_dates, self._date_groups_on
    )
  elif by_year:
    self.holdings_panel.items = []
    self.transaction_years_panel.items = group_transactions_by_year(
      self.transactions, self._collapsed_transaction_years, date.today().year
    )
  else:
    self.transaction_years_panel.items = []
    self.holdings_panel.items = visible_rows
  self.holdings_panel.raise_event_on_children("x-set-editable", editable=not self._busy)
  self.transaction_years_panel.raise_event_on_children("x-set-editable", editable=not self._busy)
  self.transaction_view_help.text = (
    "Click a date heading to expand or condense its transactions. Older dates start folded; your choices stay while you switch views. Weeks start on Monday. Use Regroup after changing dates."
    if by_date else
    "Newest dates first. Click a year to fold it away. Use Regroup after changing dates."
    if by_year else
    "Trades are grouped by ticker. Use Regroup after editing a ticker or action."
    if grouped else "Transactions appear in the order you entered them."
  )
  self._update_image_import_controls()
  self._transaction_rows_dirty = False


def collapse_prior_years_click(self, **event_args):
  view = self.transaction_view_dropdown.selected_value
  if self._busy or view not in ("date", "year"):
    return
  self._commit_transaction_inputs()
  self._refresh_transactions()
  for group in self._transaction_year_forms():
    if view == "date":
      group.set_collapsed(not group.item["recent"])
    else:
      year = group.item["year"]
      group.set_collapsed(year is not None and year < date.today().year)


def _show_entry_order_for_error(self, message):
  if message.startswith("Row ") or message.startswith("Add at least one transaction"):
    self._set_transactions_collapsed(False)
  # Validation row numbers refer to the original transaction order.
  if message.startswith("Row ") and self.transaction_view_dropdown.selected_value != "entry":
    if self.transaction_view_dropdown.selected_value in ("date", "year"):
      number = message.split(":", 1)[0][4:]
      if number.isdigit() and 0 < int(number) <= len(self.transactions):
        target = self.transactions[int(number) - 1]
        for group in self._transaction_year_forms():
          if any(row is target for row in group.item["transactions"]):
            group.set_collapsed(False)
        for form in self._transaction_row_forms():
          if form.item is target:
            form.set_collapsed(False)
            return
    self.transaction_view_dropdown.selected_value = "entry"
    self._refresh_transactions()


def _adopt_saved_portfolio(self, result, revision):
  """Update saved references without rebinding the transaction editors."""
  self._current_portfolio = result["portfolio"]
  self._portfolio_dirty = revision != self._edit_revision
  entry = result["directory_entry"]
  entries = [entry] + [row for _, row in self.saved_portfolios_dropdown.items
                      if row["portfolio_id"] != entry["portfolio_id"]]
  self.saved_portfolios_dropdown.items = [(row["name"], row) for row in entries]
  self.saved_portfolios_dropdown.selected_value = entry
  self.saved_portfolios_dropdown.placeholder = "Choose a saved portfolio"
  invalidate_workspace()


def autosave_timer_tick(self, **event_args):
  self.autosave_timer.interval = 0
  if self._refresh_requested and not self._busy and not self._autosaving:
    self.analyze_button_click()
  else:
    self._autosave()


def _autosave(self):
  self.autosave_timer.interval = 0
  if self._initializing or self._busy or self._autosaving or not self._portfolio_dirty or self._user is None:
    return
  account_id = self.account_id
  portfolio_id = self._current_portfolio.get_id() if self._current_portfolio is not None else None
  generation = self._autosave_generation
  if not self._workspace_matches(account_id, portfolio_id):
    return
  try:
    transactions = self._read_transactions(allow_empty=True)
    name = str(self.portfolio_name_box.text or "").strip()
    if not name and self._current_portfolio is None and transactions:
      name = "My portfolio"
      self.portfolio_name_box.text = name
      self._update_welcome()
    if not 1 <= len(name) <= 80:
      raise ValueError("Enter a portfolio name to save changes automatically.")
    today = date.today()
    if any(row["trade_date"] > today for row in transactions):
      raise ValueError("Transaction dates cannot be after today.")
    as_of = self.as_of_date_picker.date or today
    if transactions:
      as_of = max(as_of, max(row["trade_date"] for row in transactions))
    rate = self._parse_number(self.risk_free_box.text, "risk-free rate", 1)
    if rate <= -100:
      raise ValueError("The annual risk-free rate must be greater than -100%.")
    document = [{"ticker": row["ticker"], "trade_date": row["trade_date"].isoformat(),
      "action": row["action"], "shares": row["shares"], "trade_price": row["trade_price"]} for row in transactions]
  except ValueError as error:
    self._set_portfolio_status('Not saved yet: %s' % error, is_error=True)
    return
  # Committing a pending editor can change state. Never send the captured
  # document if its account or portfolio changed while inputs were read.
  if generation != self._autosave_generation or not self._workspace_matches(account_id, portfolio_id):
    return
  revision = self._edit_revision
  self._autosaving = True
  self._set_portfolio_status("Saving changes…")
  try:
    result = anvil.server.call("save_portfolio", portfolio_id, name, document, as_of, rate)
    if generation != self._autosave_generation or not self._workspace_matches(account_id, portfolio_id):
      return
    if not result["ok"]:
      self._set_portfolio_status(result["message"], is_error=True)
      return
    self._adopt_saved_portfolio(result, revision)
    if self._portfolio_dirty:
      self._set_portfolio_status("Saving your latest changes…")
    else:
      self._set_portfolio_status("All changes saved." + (" Refresh to update prices." if self._history is None else ""))
  finally:
    self._autosaving = False
    if self._refresh_requested:
      self.autosave_timer.interval = .01
    elif self._portfolio_dirty and (generation != self._autosave_generation or revision != self._edit_revision):
      self.autosave_timer.interval = .7


def account_button_click(self, **event_args):
  if self._busy:
    return
  if self._user is not None and not self._confirm_discard():
    return
  self._set_busy(True)
  try:
    if self._user is None:
      if self._ensure_signed_in():
        # Restore here too: the Portfolio hash may already be active, so
        # selecting it again does not necessarily cause a Router event.
        if not self._has_unsaved_work():
          self._restore_last_portfolio()
        self._restore_on_resume = False
        set_url_hash({"page": "portfolio"})
    else:
      anvil.users.logout(invalidate_client_objects=True)
      self._user = None
      self._current_portfolio = None
      self._new_portfolio()
      self._refresh_account()
      self._set_portfolio_status("Signed out. Your saved portfolios are kept in your account.")
  finally:
    self._set_busy(False)


def _parse_number(self, value, label, row_number):
  try:
    parsed = float(str(value).replace(",", "").strip())
  except (TypeError, ValueError):
    raise ValueError("Row %d: enter a valid %s." % (row_number, label))

  if math.isnan(parsed) or math.isinf(parsed):
    raise ValueError("Row %d: enter a valid %s." % (row_number, label))
  return parsed


def _read_transactions(self, allow_empty=False):
  # Read the editors before disabling or rebuilding them so Sync and Save
  # include the last active field even if its change event is still pending.
  self._commit_transaction_inputs()
  clean_transactions = []
  for row_number, row in enumerate(self.transactions, start=1):
    values = [
      row.get("ticker", ""),
      row.get("trade_date"),
      row.get("shares", ""),
      row.get("trade_price"),
    ]
    if not any(str(value).strip() for value in values if value is not None):
      continue

    ticker = str(row.get("ticker", "")).strip().upper()
    if not ticker:
      raise ValueError("Row %d: add a ticker symbol." % row_number)

    trade_date = row.get("trade_date")
    if trade_date is None:
      raise ValueError("Row %d: choose the date bought or sold." % row_number)

    action = str(row.get("action", "Buy")).strip().title()
    if action not in ("Buy", "Sell"):
      raise ValueError("Row %d: choose Buy or Sell." % row_number)

    shares = self._parse_number(row.get("shares"), "share count", row_number)
    if shares <= 0:
      raise ValueError("Row %d: shares must be greater than zero." % row_number)

    trade_price = row.get("trade_price")
    if trade_price is None or not str(trade_price).strip():
      trade_price = None
    else:
      trade_price = self._parse_number(trade_price, "price per share", row_number)
      if trade_price <= 0:
        raise ValueError("Row %d: price per share must be greater than zero." % row_number)

    row.update({
      "ticker": ticker,
      "trade_date": trade_date,
      "action": action,
      "shares": shares,
      "trade_price": trade_price,
    })
    clean_transactions.append(row)

  if not clean_transactions and not allow_empty:
    raise ValueError("Add at least one transaction before refreshing prices.")
  return clean_transactions


def _chart_button_node(self, button):
  node = anvil.js.get_dom_node(button)
  if node.tagName == "BUTTON":
    return node
  # The Anvil component wraps its native HTMLButtonElement. The browser stub
  # types querySelector as a generic Element, which omits button focus.
  native_button = getattr(node, "querySelector")("button")
  if native_button is None:
    raise RuntimeError("Chart control has no native button.")
  return native_button


def chart_trade_click(self, points, **event_args):
  if self._busy or self._history is None or not self.show_trades_checkbox.checked:
    return
  for point in points:
    curve = point.get("curve_number")
    number = point.get("point_number")
    if curve not in (2, 3) or not isinstance(number, int):
      continue
    indices = self._chart_point_groups[curve - 2]
    if number < 0 or number >= len(indices):
      continue
    group = self._chart_trade_groups[indices[number]]
    # Include both actions on a date so coincident buy/sell arrows never
    # hide access to an individual transaction.
    transactions = [row for same_day in self._chart_trade_groups
                    if same_day["date"] == group["date"]
                    for row in same_day["transactions"]]
    if len(transactions) == 1:
      self._open_chart_transaction(transactions[0]["transaction_index"])
    else:
      self._show_chart_trade_choices(transactions, "Trades on %s" % group["date"])
    return


def _open_chart_transaction(self, index):
  if self._history is None or index < 0 or index >= len(self.transactions):
    return
  target = self.transactions[index]
  self._set_charts_expanded(False)
  self._set_transactions_collapsed(False)
  self.chart_trade_region.visible = False
  for row in self.transactions:
    row["_chart_target"] = row is target
  for group in self._transaction_year_forms():
    if any(row is target for row in group.item["transactions"]):
      group.set_collapsed(False)
  for form in self._transaction_row_forms():
    selected = form.item is target
    form.classes["is-chart-target"] = selected
    if selected:
      form.set_collapsed(collapsed=False)
      node = anvil.js.get_dom_node(form)
      node.setAttribute("tabindex", "-1")
      node.focus({"preventScroll": True})
      node.scrollIntoView({"block": "center", "behavior": "smooth"})


def _set_charts_expanded(self, expanded, resize=True):
  if expanded == self._charts_expanded:
    return
  self._charts_expanded = expanded
  self.performance_panel.classes["is-expanded"] = expanded
  node = self.dom_nodes["performance_dialog"]
  node.setAttribute("role", "dialog" if expanded else "region")
  if expanded:
    node.setAttribute("aria-modal", "true")
  else:
    node.removeAttribute("aria-modal")
  self.expand_charts_button.text = "Restore chart size" if expanded else "Expand charts"
  self.expand_charts_button.icon = "fa:compress" if expanded else "fa:expand"
  self.performance_plot.height = "620px" if expanded else "520px"
  self.drawdown_plot.height = "360px" if expanded else "300px"
  self.quarterly_plot.height = "390px" if expanded else "330px"
  if resize:
    self._resize_readout_charts()
  if expanded:
    node.scrollTop = 0
    node.focus({"preventScroll": True})


def performance_keydown(self, event):
  if not self._charts_expanded:
    return
  if event.key == "Escape":
    event.preventDefault()
    self._set_charts_expanded(False)
    self._chart_button_node(self.expand_charts_button).focus()
  elif event.key == "Tab":
    # Keep keyboard navigation within the expanded chart dialog.
    nodes = self.dom_nodes["performance_dialog"].querySelectorAll(
      "button:not([disabled]), input:not([disabled]), select:not([disabled]), a[href], summary, [tabindex='0']"
    )
    node_at = getattr(nodes, "item")
    visible = [node_at(index) for index in range(nodes.length)
               if node_at(index).getClientRects().length]
    if visible:
      active = anvil.js.window.document.activeElement
      if event.shiftKey and (active == visible[0] or active == self.dom_nodes["performance_dialog"]):
        event.preventDefault()
        visible[-1].focus()
      elif not event.shiftKey and active == visible[-1]:
        event.preventDefault()
        visible[0].focus()


def timeframe_shortcut_click(self, sender, **event_args):
  if not self._busy:
    for timeframe, button in self._timeframe_buttons():
      if sender is button:
        self.timeframe_dropdown.selected_value = timeframe
        self._render_comparison()
        return


def add_button_click(self, **event_args):
  if self._busy:
    return
  self._commit_transaction_inputs()
  self._collapsed_transaction_years[None] = False
  self._collapsed_transaction_dates["undated"] = False
  self.transactions.append(self._new_transaction())
  self._refresh_transactions()
  self._mark_portfolio_dirty()
  self._show_results(False)
  self._set_status("New transaction added — enter its ticker, date, action, shares, and optional price.")


def sample_button_click(self, **event_args):
  if not self._confirm_discard():
    return
  self._current_portfolio = None
  self.portfolio_name_box.text = "Sample portfolio"
  self.saved_portfolios_dropdown.selected_value = None
  self._load_sample_transactions()
  self._mark_portfolio_dirty()
  self._show_results(False)
  self._update_controls()


def holdings_panel_remove_holding(self, item, **event_args):
  if not self._busy and any(row is item for row in self.transactions):
    self._commit_transaction_inputs()
    self.transactions = [row for row in self.transactions if row is not item]
    self._refresh_transactions()
    self._mark_portfolio_dirty()
    self._show_results(False)
    self._set_status("Transaction removed.")


def analyze_button_click(self, **event_args):
  if self._busy:
    return
  if self._autosaving:
    self._refresh_requested = True
    self._set_portfolio_status("Finishing the automatic save, then refreshing prices…")
    self._update_controls()
    return
  original_account_id = self.account_id
  original_portfolio_id = self._current_portfolio.get_id() if self._current_portfolio is not None else None
  original_generation = self._autosave_generation
  if not self._workspace_matches(original_account_id, original_portfolio_id):
    return
  self._refresh_requested = False
  self.autosave_timer.interval = 0
  try:
    transactions = self._read_transactions()
    name = str(self.portfolio_name_box.text or "").strip() or "My portfolio"
    if len(name) > 80:
      raise ValueError("Give your portfolio a name of 1–80 characters.")
    risk_free_rate = self._parse_number(self.risk_free_box.text, "risk-free rate", 1)
    if risk_free_rate <= -100:
      raise ValueError("The annual risk-free rate must be greater than -100%.")
    document = [{"ticker": row["ticker"], "trade_date": row["trade_date"].isoformat(),
      "action": row["action"], "shares": row["shares"], "trade_price": row["trade_price"]} for row in transactions]
  except ValueError as error:
    self._set_status(str(error), is_error=True)
    self._update_controls()
    return
  self._refreshing = True
  self._set_busy(True)
  try:
    if self._user is None or not self._username:
      if not self._ensure_signed_in():
        return
    account_id = self.account_id
    # Guest drafts can be adopted at first sign-in. A draft already owned by
    # an account must never be submitted under a different account or target.
    if ((original_account_id is not None and account_id != original_account_id)
        or original_generation != self._autosave_generation
        or not self._workspace_matches(account_id, original_portfolio_id)):
      return
    portfolio_id = original_portfolio_id
    generation, revision = self._autosave_generation, self._edit_revision
    self._set_status("Refreshing prices through today and saving your portfolio…")
    result = anvil.server.call("refresh_portfolio", portfolio_id, name, document, risk_free_rate)
    if generation != self._autosave_generation or not self._workspace_matches(account_id, portfolio_id):
      return
    if result.get("portfolio") is not None:
      self._adopt_saved_portfolio(result, revision)
      self.portfolio_name_box.text = result["portfolio"]["name"]
      self.as_of_date_picker.date = result["portfolio"]["as_of_date"]
    if not result["ok"]:
      self._set_status(result["message"], is_error=True)
      return
    self._apply_analysis(result["analysis"], transactions)
    self._set_last_refreshed(result["portfolio"]["analysis_updated_at"])
    self._set_portfolio_status('All changes saved · prices refreshed through %s.' % result["portfolio"]["as_of_date"])
    self._readout_page = "overview"
    self._apply_readout_page(redraw=True)
    analysis = result["analysis"]
    if analysis["metadata"].get("provisional_date"):
      stamp = analysis["metadata"]["quoted_at"].replace("T", " ").replace("+00:00", " UTC")
      message = "Latest regular-session prices updated · oldest portfolio quote %s. Today's values are provisional; daily risk uses completed sessions." % stamp
    else:
      message = "Prices and analysis updated. All changes saved."
    moved = analysis["metadata"]["moved_transaction_dates"]
    if moved:
      message += " %d non-trading date(s) use the next available session." % moved
    self._set_status(message)
  finally:
    self._refreshing = False
    self._set_busy(False)
  self.prepare_navigation()

