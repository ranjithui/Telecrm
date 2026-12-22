/** The Google Apps Script a manager pastes into their sheet. It sends new rows to the CRM. */
export function sheetScript(name: string, url: string, key: string): string {
  return `// CUG CRM: sends new rows of this sheet to the CRM as leads.
// Connection: ${name.replace(/[\r\n]/g, " ")}
// This script holds the CRM key: share the sheet for editing only with people you trust.
const CRM_URL = ${JSON.stringify(url)};
const CRM_KEY = ${JSON.stringify(key)};
const TAB_NAME = "";            // leave empty to use the first tab, or type the tab's name
const STATUS_HEADER = "CRM status";

function onOpen() {
  SpreadsheetApp.getUi().createMenu("CUG CRM")
    .addItem("Turn on automatic sending", "turnOnAutoSend")
    .addItem("Send new rows now", "sendNewRows")
    .addItem("Skip rows already in the sheet", "skipExistingRows")
    .addItem("Turn off automatic sending", "turnOffAutoSend")
    .addToUi();
}

function turnOnAutoSend() {
  removeTriggers_();
  ScriptApp.newTrigger("sendNewRows").timeBased().everyMinutes(1).create();
  sendNewRows();
  SpreadsheetApp.getActive().toast("New rows now go to the CRM every minute.", "CUG CRM", 8);
}

function turnOffAutoSend() {
  removeTriggers_();
  SpreadsheetApp.getActive().toast("Automatic sending is off.", "CUG CRM", 8);
}

function removeTriggers_() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === "sendNewRows") ScriptApp.deleteTrigger(t);
  });
}

function sheet_() {
  const book = SpreadsheetApp.getActive();
  const sheet = TAB_NAME ? book.getSheetByName(TAB_NAME) : book.getSheets()[0];
  if (!sheet) throw new Error("No tab named " + TAB_NAME);
  return sheet;
}

// Returns the column number of "CRM status", adding the column if needed.
function statusColumn_(sheet) {
  const lastCol = Math.max(sheet.getLastColumn(), 1);
  const headers = sheet.getRange(1, 1, 1, lastCol).getDisplayValues()[0];
  const at = headers.map(function (h) { return String(h).trim(); }).indexOf(STATUS_HEADER);
  if (at >= 0) return at + 1;
  sheet.getRange(1, lastCol + 1).setValue(STATUS_HEADER).setFontWeight("bold");
  return lastCol + 1;
}

function skipExistingRows() {
  const sheet = sheet_();
  const col = statusColumn_(sheet);
  const last = sheet.getLastRow();
  if (last < 2) return;
  const range = sheet.getRange(2, col, last - 1, 1);
  const marks = range.getDisplayValues().map(function (r) { return [r[0] ? r[0] : "– Was already in the sheet, not sent"]; });
  range.setValues(marks);
  SpreadsheetApp.getActive().toast("Existing rows are marked. Only new rows will be sent.", "CUG CRM", 8);
}

function sendNewRows() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;
  try {
    const sheet = sheet_();
    const col = statusColumn_(sheet);
    const lastRow = sheet.getLastRow();
    const lastCol = Math.max(sheet.getLastColumn(), col);
    if (lastRow < 2) return;
    const headers = sheet.getRange(1, 1, 1, lastCol).getDisplayValues()[0].map(function (h) { return String(h).trim(); });
    const values = sheet.getRange(2, 1, lastRow - 1, lastCol).getDisplayValues();
    const rows = [];
    for (let i = 0; i < values.length && rows.length < 100; i++) {
      const r = values[i];
      if (String(r[col - 1]).trim()) continue;
      const data = {};
      let filled = false;
      headers.forEach(function (h, c) {
        if (c === col - 1 || !h) return;
        data[h] = r[c];
        if (String(r[c]).trim()) filled = true;
      });
      if (filled) rows.push({ row: i + 2, data: data });
    }
    if (!rows.length) return;

    const res = UrlFetchApp.fetch(CRM_URL, {
      method: "post",
      contentType: "application/json",
      headers: { "X-CRM-Key": CRM_KEY },
      payload: JSON.stringify({ sheet: SpreadsheetApp.getActive().getName() + " › " + sheet.getName(), rows: rows }),
      muteHttpExceptions: true,
    });
    const code = res.getResponseCode();
    if (code !== 200) {
      let msg = "The CRM answered " + code;
      try { msg = JSON.parse(res.getContentText()).detail || msg; } catch (e) {}
      if (code === 401 || code === 403) throw new Error(msg);
      console.log(msg + ". Trying again next minute.");
      return;
    }
    const mark = { created: "✓ ", existing: "✓ ", returning: "✓ ", repeat: "– ", skipped: "– ", invalid: "✗ " };
    const when = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "d MMM, h:mm a");
    JSON.parse(res.getContentText()).results.forEach(function (x) {
      if (x.status === "waiting") return; // no phone number yet: try again later
      sheet.getRange(x.row, col).setValue((mark[x.status] || "") + x.message + " · " + when);
    });
  } finally {
    lock.releaseLock();
  }
}
`;
}
