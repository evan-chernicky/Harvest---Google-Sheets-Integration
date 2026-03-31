# Harvest → Google Sheets Sync

Automatically pulls your Harvest time entries for a specific client and writes
them to a Google Sheet — one tab per month, grouped by project then date, with
an hourly-rate cost summary.

---

## File Structure

```
harvest_to_sheets/
├── harvest_sync.py       ← main script
├── config.json           ← your credentials & settings
├── service_account.json  ← Google service account key (you create this)
├── sync.log              ← auto-generated log file
└── README.md
```

---

## Setup (one-time, ~15 minutes)

### 1 — Install Python dependencies

```bash
pip install requests gspread google-auth
```

### 2 — Get your Harvest credentials

1. Log in to Harvest → go to **https://id.getharvest.com/developers**
2. Click **Create New Personal Access Token**
3. Copy the **Token** → paste into `config.json` as `harvest_token`
4. Copy the **Account ID** shown on the same page → `harvest_account_id`

**Find your Client ID:**
```bash
curl -H "Authorization: Bearer YOUR_TOKEN" \
     -H "Harvest-Account-Id: YOUR_ACCOUNT_ID" \
     -H "User-Agent: Setup" \
     "https://api.harvestapp.com/v2/clients"
```
Look for your client in the JSON output and copy its `id` → `harvest_client_id`.

### 3 — Create a Google Service Account

1. Go to **https://console.cloud.google.com**
2. Create a new project (or use an existing one)
3. Enable the **Google Sheets API** and **Google Drive API**
   - APIs & Services → Library → search and enable both
4. Go to **APIs & Services → Credentials → Create Credentials → Service Account**
5. Give it a name (e.g. `harvest-sync`), click through to finish
6. Click on the service account → **Keys** tab → **Add Key → JSON**
7. Download the JSON file and save it as `service_account.json` in this folder

### 4 — Create and share your Google Sheet

1. Create a new Google Sheet at **https://sheets.google.com**
2. Copy the spreadsheet ID from the URL:
   `https://docs.google.com/spreadsheets/d/`**`THIS_PART`**`/edit`
3. Paste it into `config.json` as `google_spreadsheet_id`
4. Open the `service_account.json` file and find the `client_email` field
5. In your Google Sheet → click **Share** → paste that email → give **Editor** access

### 5 — Update config.json

```json
{
  "harvest_token":               "your-token-here",
  "harvest_account_id":          "123456",
  "harvest_client_id":           "789012",
  "client_name":                 "Acme Corp",
  "hourly_rate":                 150.00,
  "google_service_account_json": "service_account.json",
  "google_spreadsheet_id":       "your-spreadsheet-id-here"
}
```

---

## Running the script

### Run manually (current month)

```bash
python harvest_sync.py
```

### Run for a specific month

```bash
python harvest_sync.py --year 2025 --month 3
```

### Backfill past months

```bash
python harvest_sync.py --year 2025 --month 1
python harvest_sync.py --year 2025 --month 2
# etc.
```

---

## Scheduling with cron (daily auto-sync)

Open crontab:
```bash
crontab -e
```

Add this line to sync every day at 6 AM:
```
0 6 * * * cd /path/to/harvest_to_sheets && python harvest_sync.py >> sync.log 2>&1
```

Replace `/path/to/harvest_to_sheets` with the actual folder path.

**Verify cron is working** by checking `sync.log` after the scheduled time.

---

## What the sheet looks like

Each monthly tab (e.g. **"March 2025"**) contains:

| Section | Description |
|---|---|
| **Column headers** | Date, Project, Task, Notes, Hours, Cost |
| **Project header row** | Bold blue banner for each project |
| **Entry rows** | One row per time entry, alternating shading |
| **Project subtotal** | Hours + cost subtotal per project |
| **Monthly summary** | Hourly rate, total hours, total cost |

Cost is calculated as `Hours × Hourly Rate` using live spreadsheet formulas,
so you can adjust the rate directly in the sheet if needed.

---

## Sharing with your client

Since each month is a separate tab, you can share the entire Google Sheet with
your client (View-only access) and they'll always see the latest data after
each sync.

Share via: **File → Share → Share with people and groups** → enter their email
→ set role to **Viewer**.

---

## Troubleshooting

| Error | Fix |
|---|---|
| `401 Unauthorized` from Harvest | Check `harvest_token` and `harvest_account_id` |
| `SpreadsheetNotFound` | Check `google_spreadsheet_id` and that the sheet is shared with the service account email |
| `No entries found` | Verify `harvest_client_id` is correct and entries exist for that month |
| Permission denied on `service_account.json` | Make sure the file is in the same folder as the script |
