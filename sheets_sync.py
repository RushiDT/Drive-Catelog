import os
import gspread
from google.oauth2.service_account import Credentials

def get_gspread_client(credentials_path):
    if not os.path.exists(credentials_path):
        raise FileNotFoundError(f"Credentials file not found at: {credentials_path}")
        
    scopes = [
        'https://www.googleapis.com/auth/spreadsheets',
        'https://www.googleapis.com/auth/drive'
    ]
    creds = Credentials.from_service_account_file(credentials_path, scopes=scopes)
    return gspread.authorize(creds)

def open_spreadsheet(client, spreadsheet_id):
    try:
        spreadsheet_id = spreadsheet_id.strip()
        if spreadsheet_id.startswith("http://") or spreadsheet_id.startswith("https://"):
            return client.open_by_url(spreadsheet_id)
        else:
            try:
                return client.open_by_key(spreadsheet_id)
            except Exception:
                return client.open(spreadsheet_id)
    except gspread.exceptions.SpreadsheetNotFound:
        raise Exception(
            "Spreadsheet not found. Please ensure that:\n"
            "1. The Google Sheet URL/ID in settings is correct.\n"
            "2. You shared your Google Sheet with the service account email (found in your credentials.json) as an 'Editor'."
        )
    except Exception as e:
        raise Exception(
            f"Google Sheet access error: {str(e)}. "
            "Please check your internet connection, credentials.json validity, and spreadsheet permissions."
        )

def sync_organized_drives_to_sheets(client, spreadsheet_id):
    """
    Builds the custom unified DRIVE and FILE layout,
    and updates the 'Organized_Drives' worksheet in the Google Sheet.
    """
    import database
    sh = open_spreadsheet(client, spreadsheet_id)
    try:
        worksheet = sh.worksheet("Organized_Drives")
    except gspread.exceptions.WorksheetNotFound:
        worksheet = sh.add_worksheet(title="Organized_Drives", rows="1000", cols="9")
        
    worksheet.clear()
    rows = database.generate_catalog_rows()
    if rows:
        req_rows = max(len(rows), 100)
        worksheet.resize(rows=req_rows, cols=9)
        worksheet.update(f'A1:I{len(rows)}', rows)

    # Sync Categories
    try:
        cat_ws = sh.worksheet("Categories")
    except gspread.exceptions.WorksheetNotFound:
        cat_ws = sh.add_worksheet(title="Categories", rows="100", cols="2")
    cat_ws.clear()
    cats = database.get_categories()
    if cats:
        cat_rows = [["Name", "Color"]] + [[c["name"], c["color"]] for c in cats]
        cat_ws.resize(rows=max(len(cat_rows), 10), cols=2)
        cat_ws.update(f'A1:B{len(cat_rows)}', cat_rows)

def pull_from_sheets(client, spreadsheet_id):
    """
    Reads the 'Organized_Drives' worksheet in Google Sheets and reconstructs
    the SQLite database using the unified catalog format.
    """
    import database
    sh = open_spreadsheet(client, spreadsheet_id)
    try:
        worksheet = sh.worksheet("Organized_Drives")
        rows = worksheet.get_all_values()
    except Exception as e:
        raise Exception(f"Failed to read 'Organized_Drives' worksheet: {e}")
        
    try:
        cat_ws = sh.worksheet("Categories")
        cat_rows = cat_ws.get_all_values()
        if len(cat_rows) > 1:
            cats = [{"name": r[0], "color": r[1]} for r in cat_rows[1:] if r[0] and r[1]]
            database.set_categories(cats)
    except Exception:
        pass # Optional, ignore if Categories sheet doesn't exist
        
    return database.parse_and_import_catalog_rows(rows)
