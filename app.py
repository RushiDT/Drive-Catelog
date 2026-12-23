import os
import json
import threading
import datetime
import time
import webview
import database
import scanner
import sheets_sync
import win32api
import hashlib
import gspread

def get_settings_path():
    appdata_dir = os.environ.get("APPDATA")
    if appdata_dir:
        settings_dir = os.path.join(appdata_dir, "DriveCatalogManager")
    else:
        settings_dir = os.path.abspath(".")
    os.makedirs(settings_dir, exist_ok=True)
    return os.path.join(settings_dir, "settings.json")

SETTINGS_PATH = get_settings_path()

def load_settings():
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "credentials_path": "credentials.json",
        "spreadsheet_id": "",
        "auto_sync": False,
        "schedule_hours": "0"
    }

def save_settings_dict(settings):
    with open(SETTINGS_PATH, "w") as f:
        json.dump(settings, f, indent=4)

def get_volume_serial(path):
    try:
        path = os.path.normpath(path)
        drive_root, _ = os.path.splitdrive(os.path.abspath(path))
        if drive_root:
            drive_root = drive_root + "\\" if not drive_root.endswith("\\") else drive_root
            vol_info = win32api.GetVolumeInformation(drive_root)
            serial_num = vol_info[1]
            return f"{serial_num & 0xFFFFFFFF:08X}"
    except Exception as e:
        print(f"Error getting volume serial for path {path}: {e}")
    return None

def get_connected_drives_serials():
    drive_serials = {}
    try:
        drives_str = win32api.GetLogicalDriveStrings()
        drives = [d for d in drives_str.split('\x00') if d]
        for d in drives:
            try:
                vol_info = win32api.GetVolumeInformation(d)
                serial_num = vol_info[1]
                serial_hex = f"{serial_num & 0xFFFFFFFF:08X}"
                drive_serials[d.upper().rstrip('\\')] = serial_hex
            except Exception:
                pass
    except Exception as e:
        print("Error listing connected drives serials:", e)
    return drive_serials

def get_drive_label(path):
    path = os.path.normpath(path)
    is_root = len(path) <= 3 or (len(path) == 4 and path.endswith("\\"))
    label = ""
    if is_root:
        try:
            root_path = path + "\\" if not path.endswith("\\") else path
            vol_name = win32api.GetVolumeInformation(root_path)[0]
            if vol_name:
                label = f"{vol_name} ({path.rstrip('\\')})"
        except Exception:
            pass
    if not label:
        label = os.path.basename(path.rstrip("\\")) or path
    return label

def get_drive_relative_path(path):
    path = os.path.normpath(path)
    drive_root, rel = os.path.splitdrive(path)
    rel = rel.lstrip("\\/")
    return rel.replace("\\", "/").lower()

def remap_connected_drives_in_db():
    try:
        connected_serials = get_connected_drives_serials()
        if not connected_serials:
            return
            
        conn = database.get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute("SELECT id, path, label, volume_serial FROM drives")
        db_drives = [dict(r) for r in cursor.fetchall()]
        
        for d in db_drives:
            drive_id = d["id"]
            stored_path = d["path"]
            volume_serial = d["volume_serial"]
            
            # Skip simulated drives
            if stored_path.startswith("SIM_DRIVE:\\"):
                continue
                
            # If the drive doesn't have a volume_serial, try to retrieve it if currently accessible
            if not volume_serial:
                if os.path.exists(stored_path):
                    serial = get_volume_serial(stored_path)
                    if serial:
                        cursor.execute("UPDATE drives SET volume_serial = ? WHERE id = ?", (serial, drive_id))
                        volume_serial = serial
                else:
                    # Fallback: Drive is offline and has no volume_serial in DB.
                    # Try to match it by volume label!
                    clean_label = d["label"]
                    import re
                    match_label = re.search(r"\s*\([a-zA-Z]:\\?\)$", clean_label)
                    if match_label:
                        clean_label = clean_label[:match_label.start()].strip()
                    
                    generic_names = {"local disk", "new volume", "removable disk", ""}
                    if clean_label.lower() not in generic_names:
                        matched_drive_letter = None
                        matched_serial = None
                        try:
                            drives_str = win32api.GetLogicalDriveStrings()
                            drives = [drv for drv in drives_str.split('\x00') if drv]
                            for drv in drives:
                                try:
                                    vol_info = win32api.GetVolumeInformation(drv)
                                    vol_name = vol_info[0]
                                    if vol_name.lower().strip() == clean_label.lower():
                                        matched_drive_letter = drv.upper().rstrip('\\')
                                        matched_serial = f"{vol_info[1] & 0xFFFFFFFF:08X}"
                                        break
                                except Exception:
                                    pass
                        except Exception as e:
                            print("Error during label fallback scan:", e)
                            
                        if matched_drive_letter and matched_serial:
                            import re
                            stored_match = re.match(r"^([a-zA-Z]):", stored_path)
                            if stored_match:
                                new_path = matched_drive_letter + stored_path[2:]
                                print(f"Fallback label match found drive {drive_id} ('{clean_label}'): '{stored_path}' -> '{new_path}'")
                                
                                cursor.execute("SELECT id, path FROM drives WHERE path = ? AND id != ?", (new_path, drive_id))
                                conflicting = cursor.fetchone()
                                if conflicting:
                                    import datetime
                                    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                                    new_conflicting_path = f"OFFLINE_{timestamp}_{conflicting['path']}"
                                    cursor.execute("UPDATE drives SET path = ? WHERE id = ?", (new_conflicting_path, conflicting["id"]))
                                
                                new_label = get_drive_label(new_path)
                                cursor.execute("UPDATE drives SET path = ?, label = ?, volume_serial = ? WHERE id = ?", (new_path, new_label, matched_serial, drive_id))
                                volume_serial = matched_serial
                                stored_path = new_path
                            else:
                                continue
                        else:
                            continue
                    else:
                        continue
            
            # If we have a volume_serial, verify drive letter mapping
            if volume_serial:
                import re
                
                # Extract original path if it was previously marked offline
                original_path = stored_path
                if stored_path.startswith("OFFLINE_"):
                    match_offline = re.search(r"([a-zA-Z]:.*)$", stored_path)
                    if match_offline:
                        original_path = match_offline.group(1)
                        
                match = re.match(r"^([a-zA-Z]):", original_path)
                if not match:
                    continue
                    
                stored_letter = match.group(1).upper() + ":"
                
                # Find connected drive with matching volume serial
                new_letter = None
                for drive_letter, serial in connected_serials.items():
                    if serial == volume_serial:
                        new_letter = drive_letter
                        break
                        
                if new_letter and (new_letter != stored_letter or stored_path.startswith("OFFLINE_")):
                    # Construct the remapped path
                    new_path = new_letter + original_path[2:]
                    print(f"Remapping drive {drive_id}: '{stored_path}' -> '{new_path}'")
                    
                    # Check for UNIQUE constraint conflict in DB
                    cursor.execute("SELECT id, path FROM drives WHERE path = ? AND id != ?", (new_path, drive_id))
                    conflicting = cursor.fetchone()
                    if conflicting:
                        import datetime
                        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                        new_conflicting_path = f"OFFLINE_{timestamp}_{conflicting['path']}"
                        cursor.execute("UPDATE drives SET path = ? WHERE id = ?", (new_conflicting_path, conflicting["id"]))
                    
                    # Derive new label
                    new_label = get_drive_label(new_path)
                    
                    # Update DB
                    cursor.execute("UPDATE drives SET path = ?, label = ? WHERE id = ?", (new_path, new_label, drive_id))
                    
        conn.commit()
        conn.close()
    except Exception as e:
        print("Error during drive remapping:", e)



class JSAPI:
    def __init__(self):
        self._cancel_event = threading.Event()
        self._is_scanning = False
        self._settings = load_settings()
        self._scheduler = scanner.BackgroundScheduler()
        
        # Start background scheduler if enabled
        self.init_scheduler()

    def _set_window(self, window):
        self._window = window

    def init_scheduler(self):
        self._scheduler.stop()
        remap_connected_drives_in_db()
        hours = int(self._settings.get("schedule_hours", 0))
        if hours > 0:
            # Query all drives in DB and register tasks
            drives = database.get_drives()
            for d in drives:
                # Only register real local drives (not simulated or offline ones)
                if not d["path"].startswith("SIM_DRIVE:\\") and not d["path"].startswith("OFFLINE_"):
                    self._scheduler.add_task(d["id"], d["path"], hours)
            
            # Start scheduler thread
            self._scheduler.start(self._trigger_scheduled_scan)

    def _trigger_scheduled_scan(self, drive_id):
        # Background scanner runner
        threading.Thread(target=self.run_rescan_background, args=(drive_id, True), daemon=True).start()

    def get_dashboard_data(self):
        try:
            remap_connected_drives_in_db()
            summary = database.get_dashboard_summary()
            summary["drives"] = database.get_drives()
            return summary
        except Exception as e:
            print("Error getting dashboard data:", e)
            return {}

    def search_files(self, query_str="", drive_id=None, tag=None, file_type=None, min_size=0, max_size=None):
        try:
            # Normalize inputs
            drive_id = int(drive_id) if drive_id else None
            tag = tag if tag else None
            file_type = file_type if file_type else None
            return database.search_files(query_str, drive_id, tag, file_type, min_size, max_size)
        except Exception as e:
            print("Error searching files:", e)
            return []

    def get_folder_contents(self, drive_id, folder_path):
        try:
            drive_id = int(drive_id)
            return database.get_folder_contents(drive_id, folder_path)
        except Exception as e:
            print("Error getting folder contents:", e)
            return []

    def get_duplicates(self):
        try:
            return database.get_duplicate_groups()
        except Exception as e:
            print("Error getting duplicates:", e)
            return []

    def open_url(self, url):
        try:
            import webbrowser
            webbrowser.open(url)
            return True
        except Exception as e:
            print("Error opening URL:", e)
            return False

    def browse_directory(self):
        try:
            result = self._window.create_file_dialog(webview.FOLDER_DIALOG)
            if result and len(result) > 0:
                return result[0]
            return ""
        except Exception as e:
            print("Error browsing directory:", e)
            return ""

    def browse_file(self, file_types="JSON files (*.json);;All files (*.*)"):
        try:
            types_list = [t.strip() for t in file_types.split(";;") if t.strip()]
            result = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=tuple(types_list))
            if result and len(result) > 0:
                return result[0]
            return ""
        except Exception as e:
            print("Error browsing file:", e)
            return ""

    def get_health_status(self):
        try:
            import subprocess
            import json
            
            # Query disks using Get-Disk which works without administrator privileges
            res_disks = subprocess.run("powershell -Command \"Get-Disk | Select-Object Number, FriendlyName, OperationalStatus, HealthStatus, Size | ConvertTo-Json\"", capture_output=True, text=True, shell=True)
            disks_data = res_disks.stdout.strip()
            
            # Query partitions to resolve drive letters
            res_parts = subprocess.run("powershell -Command \"Get-Partition | Select-Object DiskNumber, DriveLetter | ConvertTo-Json\"", capture_output=True, text=True, shell=True)
            parts_data = res_parts.stdout.strip()
            
            # Parse disks
            disks = []
            if disks_data:
                try:
                    parsed = json.loads(disks_data)
                    disks = parsed if isinstance(parsed, list) else [parsed]
                except Exception as e:
                    print("Error parsing Get-Disk output:", e)
                    
            # Parse partitions
            partitions = []
            if parts_data:
                try:
                    parsed = json.loads(parts_data)
                    partitions = parsed if isinstance(parsed, list) else [parsed]
                except Exception as e:
                    print("Error parsing Get-Partition output:", e)
                    
            # Group partition letters by disk number
            disk_to_letters = {}
            for p in partitions:
                disk_num = p.get("DiskNumber")
                letter = p.get("DriveLetter")
                if disk_num is not None and letter:
                    letter_str = f"{letter}:"
                    if disk_num not in disk_to_letters:
                        disk_to_letters[disk_num] = []
                    if letter_str not in disk_to_letters[disk_num]:
                        disk_to_letters[disk_num].append(letter_str)
                        
            physical_disks = []
            for d in disks:
                disk_num = d.get("Number")
                letters_list = disk_to_letters.get(disk_num, [])
                letters_str = ", ".join(letters_list) if letters_list else "None"
                
                health = d.get("HealthStatus", "Healthy")
                op_status = d.get("OperationalStatus", "OK")
                
                physical_disks.append({
                    "DeviceId": disk_num,
                    "FriendlyName": d.get("FriendlyName", "Unknown Physical Disk"),
                    "DriveLetter": letters_str,
                    "OperationalStatus": op_status,
                    "HealthStatus": health,
                    "PredictFailure": health.lower() != "healthy"
                })
                
            # Add simulated drives for consistency with CSV import
            drives = database.get_drives()
            for d in drives:
                if d["path"].startswith("SIM_DRIVE:\\"):
                    label = d["label"]
                    physical_disks.append({
                        "DeviceId": f"SIM-{d['id']}",
                        "FriendlyName": f"Simulated Disk ({label})",
                        "DriveLetter": "Simulated",
                        "OperationalStatus": "OK",
                        "HealthStatus": "Healthy",
                        "PredictFailure": False
                    })
                    
            return physical_disks
        except Exception as e:
            print("Error getting health status:", e)
            return []

    def get_settings(self):
        return self._settings

    def save_settings(self, creds_path, sheet_id, auto_sync, schedule_hours):
        self._settings["credentials_path"] = creds_path
        self._settings["spreadsheet_id"] = sheet_id
        self._settings["auto_sync"] = auto_sync
        self._settings["schedule_hours"] = schedule_hours
        save_settings_dict(self._settings)
        
        # Re-initialize scheduler with new settings
        self.init_scheduler()
        return True

    def cancel_scan(self):
        if self._is_scanning:
            self._cancel_event.set()
        return True

    def remove_drive(self, drive_id):
        database.delete_drive(drive_id)
        # Refresh scheduler tasks
        self.init_scheduler()
        return True

    def start_scan(self, path, tag):
        if self._is_scanning:
            raise Exception("A scan is already in progress.")
            
        self._is_scanning = True
        self._cancel_event.clear()
        
        try:
            # Normalize path
            path = os.path.normpath(path)
            
            # Remap drives in the database to align with current connected drive letters
            remap_connected_drives_in_db()
            
            # 1. Gather disk metrics
            total_size, used_size, free_size = scanner.get_disk_space_info(path)
            health = scanner.get_drive_health_status(path)
            
            # Retrieve volume serial number and label
            volume_serial = get_volume_serial(path)
            label = get_drive_label(path)
                
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            conn = database.get_db_connection()
            cursor = conn.cursor()
            
            # If a new drive is being scanned on a letter previously occupied by a different drive,
            # rename the old drive's path to avoid UNIQUE constraint clashes and allow a new card to be created.
            if volume_serial:
                cursor.execute("SELECT id, path, volume_serial FROM drives WHERE path = ?", (path,))
                existing_path_drive = cursor.fetchone()
                if existing_path_drive and existing_path_drive["volume_serial"] and existing_path_drive["volume_serial"] != volume_serial:
                    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    offline_path = f"OFFLINE_{timestamp}_{existing_path_drive['path']}"
                    cursor.execute("UPDATE drives SET path = ? WHERE id = ?", (offline_path, existing_path_drive["id"]))
                    conn.commit()
            
            # Find if there is an existing parent drive already registered
            parent_drive = None
            cursor.execute("SELECT id, path, label, volume_serial FROM drives")
            all_drives = cursor.fetchall()
            path_abs = os.path.abspath(path).replace("\\", "/").lower().rstrip("/") + "/"
            for d in all_drives:
                d_path = d["path"]
                if d_path.startswith("SIM_DRIVE:\\") or d_path.startswith("OFFLINE_"):
                    continue
                d_abs = os.path.abspath(d_path).replace("\\", "/").lower().rstrip("/") + "/"
                if path_abs.startswith(d_abs):
                    # Verify volume serial matches (if both have serials registered)
                    if volume_serial and d["volume_serial"] and d["volume_serial"] != volume_serial:
                        continue # Different physical drive sharing same letter!
                    if parent_drive is None or len(d_path) > len(parent_drive["path"]):
                        parent_drive = d
                        
            if parent_drive:
                drive_id = parent_drive["id"]
                # Update parent drive space metrics, scanned time, and volume_serial
                cursor.execute("""
                UPDATE drives 
                SET total_size = ?, used_size = ?, free_size = ?, last_scanned = ?, health_status = ?, volume_serial = ?
                WHERE id = ?
                """, (total_size, used_size, free_size, now_str, health, volume_serial or parent_drive["volume_serial"], drive_id))
                
                rel_prefix = os.path.relpath(path, parent_drive["path"])
                if rel_prefix == ".":
                    rel_prefix = ""
            else:
                # Insert new drive card
                cursor.execute("""
                INSERT OR REPLACE INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (path, label, tag, total_size, used_size, free_size, now_str, health, volume_serial))
                drive_id = cursor.lastrowid
                rel_prefix = ""
                
            conn.commit()
            
            # Time-based throttled progress callback (max once per 150ms) to prevent UI thread lag
            last_update = [0.0]
            def progress(current, total, filename):
                now = time.time()
                if now - last_update[0] >= 0.15 or current == total:
                    last_update[0] = now
                    self._window.evaluate_js(f"updateScanProgress({current}, {total}, {json.dumps(filename)})")

            # 2. Run tree walk (immediate children scan)
            files_data = scanner.scan_directory(path, progress_callback=progress, cancel_event=self._cancel_event)
            
            if self._cancel_event.is_set():
                raise Exception("Scan cancelled by user.")
                
            # If we are scanning a subfolder of an existing drive, we register all intermediate parent folders
            # as directory items in the parent drive file tree so it can be navigated/expanded.
            if rel_prefix:
                parts = rel_prefix.replace("\\", "/").split("/")
                for i in range(len(parts)):
                    parent_rel_path = "/".join(parts[:i+1])
                    folder_name = parts[i]
                    h = hashlib.md5()
                    h.update(folder_name.lower().encode('utf-8'))
                    h.update(str(total_size).encode('utf-8'))
                    folder_checksum = h.hexdigest()
                    cursor.execute("""
                    INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
                    VALUES (?, ?, ?, ?, 'Directory', ?, ?, 0)
                    """, (drive_id, folder_name, parent_rel_path, total_size, now_str, folder_checksum))
                
            # 3. Write files to SQLite cache
            for f in files_data:
                full_rel_path = os.path.join(rel_prefix, f["path"]).replace("\\", "/") if rel_prefix else f["path"]
                cursor.execute("""
                INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """, (drive_id, f["name"], full_rel_path, f["size"], f["type"], f["modified_date"], f["checksum"]))
            
            conn.commit()
            conn.close()
            
            # Trigger automatic CSV backup and report a non-fatal backup failure.
            backup_path = database.create_database_backup_csv()
            
            # 4. Trigger auto sheets sync if enabled
            if self._settings.get("auto_sync") and self._settings.get("spreadsheet_id"):
                threading.Thread(target=self.sync_drive_to_sheets_background, args=(drive_id, files_data), daemon=True).start()
                
            # Re-initialize scheduler tasks to include this drive
            self.init_scheduler()
            
            return {
                "drive_id": drive_id,
                "files_count": len(files_data),
                "backup_warning": None if backup_path else "Scan completed, but the catalog backup could not be created. Check the AppData folder permissions."
            }
            
        finally:
            self._is_scanning = False

    def start_scan_subfolder(self, path):
        if self._is_scanning:
            raise Exception("A scan is already in progress.")
            
        self._is_scanning = True
        self._cancel_event.clear()
        
        try:
            path = os.path.normpath(path)
            # Find the registered drive corresponding to this volume serial, or fallback to drive letter match
            volume_serial = get_volume_serial(path)
            conn = database.get_db_connection()
            cursor = conn.cursor()
            
            drive = None
            if volume_serial:
                cursor.execute("SELECT id, path, label FROM drives WHERE volume_serial = ?", (volume_serial,))
                drive = cursor.fetchone()
                
            if not drive:
                # Fallback: Match by drive letter prefix!
                current_letter = os.path.splitdrive(path)[0].upper()
                if current_letter:
                    cursor.execute("SELECT id, path, label FROM drives")
                    all_db_drives = cursor.fetchall()
                    for d in all_db_drives:
                        d_path = d["path"]
                        if d_path.startswith("SIM_DRIVE:\\") or d_path.startswith("OFFLINE_"):
                            continue
                        d_letter = os.path.splitdrive(d_path)[0].upper()
                        if d_letter == current_letter:
                            drive = d
                            break
                            
            if not drive:
                conn.close()
                raise Exception("This folder belongs to a drive that is not registered yet. Please register the drive first by scanning it on the dashboard.")
                
            drive_id = drive["id"]
            parent_drive_path = drive["path"]
            
            # Adjust parent path to the current connected drive letter to handle dynamic remapping
            current_letter = os.path.splitdrive(path)[0]
            parent_letter = os.path.splitdrive(parent_drive_path)[0]
            adjusted_parent_path = parent_drive_path
            if current_letter and parent_letter and current_letter.lower() != parent_letter.lower():
                adjusted_parent_path = current_letter + parent_drive_path[len(parent_letter):]
            
            # Verify the scanned path is indeed a subfolder/child of the parent drive path
            path_abs = os.path.abspath(path).replace("\\", "/").lower().rstrip("/") + "/"
            parent_abs = os.path.abspath(adjusted_parent_path).replace("\\", "/").lower().rstrip("/") + "/"
            if not path_abs.startswith(parent_abs):
                conn.close()
                raise Exception(f"Folder path '{path}' does not belong to the registered drive path '{parent_drive_path}' (Letter: {parent_drive_path[:2]}).")
                
            # Get disk space metrics of the subfolder
            total_size, used_size, free_size = scanner.get_disk_space_info(path)
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            # Calculate the relative path of the subfolder from the parent drive root
            rel_prefix = os.path.relpath(path, adjusted_parent_path)
            if rel_prefix == ".":
                rel_prefix = ""
                
            # Insert the intermediate directory tree structure into the database
            if rel_prefix:
                parts = rel_prefix.replace("\\", "/").split("/")
                for i in range(len(parts)):
                    parent_rel_path = "/".join(parts[:i+1])
                    folder_name = parts[i]
                    h = hashlib.md5()
                    h.update(folder_name.lower().encode('utf-8'))
                    h.update(str(total_size).encode('utf-8'))
                    folder_checksum = h.hexdigest()
                    cursor.execute("""
                    INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
                    VALUES (?, ?, ?, ?, 'Directory', ?, ?, 0)
                    """, (drive_id, folder_name, parent_rel_path, total_size, now_str, folder_checksum))
                    
            conn.commit()
            
            # Run scan_directory on the subfolder
            last_update = [0.0]
            def progress(current, total, filename):
                now = time.time()
                if now - last_update[0] >= 0.15 or current == total:
                    last_update[0] = now
                    self._window.evaluate_js(f"updateScanProgress({current}, {total}, {json.dumps(filename)})")
                    
            files_data = scanner.scan_directory(path, progress_callback=progress, cancel_event=self._cancel_event)
            
            if self._cancel_event.is_set():
                raise Exception("Scan cancelled by user.")
                
            # Write files to database cache
            for f in files_data:
                full_rel_path = os.path.join(rel_prefix, f["path"]).replace("\\", "/") if rel_prefix else f["path"]
                cursor.execute("""
                INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """, (drive_id, f["name"], full_rel_path, f["size"], f["type"], f["modified_date"], f["checksum"]))
                
            conn.commit()
            conn.close()
            
            # Trigger CSV backup and report a non-fatal backup failure.
            backup_path = database.create_database_backup_csv()
            
            return {
                "drive_id": drive_id,
                "files_count": len(files_data),
                "backup_warning": None if backup_path else "Subfolder scan completed, but the catalog backup could not be created. Check the AppData folder permissions."
            }
            
        finally:
            self._is_scanning = False

    def start_scan_subfolder_by_id(self, drive_id, rel_path):
        try:
            drive_id = int(drive_id)
            drive = database.get_drive(drive_id)
            if not drive:
                raise Exception("Drive not found.")
            
            # Reconstruct absolute path
            base_path = drive["path"]
            # Handle possible remap or offline status
            if base_path.startswith("OFFLINE_"):
                raise Exception("Drive is currently offline.")
                
            abs_path = os.path.join(base_path, rel_path)
            abs_path = os.path.normpath(abs_path)
            
            return self.start_scan_subfolder(abs_path)
        except Exception as e:
            raise e

    def run_rescan(self, drive_id):
        # Wrapper for JS to wait for synchronous response
        return self.run_rescan_background(drive_id, is_scheduled=False)

    def run_rescan_background(self, drive_id, is_scheduled=False):
        if self._is_scanning:
            print("Scan skip: another scan in progress.")
            return {"added_count": 0}
            
        self._is_scanning = True
        self._cancel_event.clear()
        
        try:
            # Remap drives in the database to align with current connected drive letters
            remap_connected_drives_in_db()
            
            drive = database.get_drive(drive_id)
            if not drive:
                raise Exception("Drive not found in cache.")
                
            path = drive["path"]
            volume_serial = drive.get("volume_serial")
            
            # If volume_serial is not set, try to retrieve it if currently accessible
            if not volume_serial and os.path.exists(path):
                volume_serial = get_volume_serial(path)
                if volume_serial:
                    conn = database.get_db_connection()
                    cursor = conn.cursor()
                    cursor.execute("UPDATE drives SET volume_serial = ? WHERE id = ?", (volume_serial, drive_id))
                    conn.commit()
                    conn.close()
                    # Refresh drive dict
                    drive = database.get_drive(drive_id)
            
            if not os.path.exists(path):
                raise Exception(f"Drive or folder path is not connected or accessible: '{path}'")
                
            # If the database drive has a volume serial, verify it matches the currently connected drive serial
            if volume_serial:
                current_serial = get_volume_serial(path)
                if current_serial and current_serial != volume_serial:
                    raise Exception(f"Drive serial mismatch! Expected drive '{drive.get('label')}' (Serial: {volume_serial}) but found drive with Serial: {current_serial} at letter {path[:2]}. Please reconnect the correct drive or re-register it.")
                
            tag = drive["tag"]
            label = drive["label"]
            
            total_size, used_size, free_size = scanner.get_disk_space_info(path)
            health = scanner.get_drive_health_status(path)
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            # Connect and pull existing file catalog for diffing
            conn = database.get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT path, checksum, modified_date, size FROM files WHERE drive_id = ? AND is_deleted = 0", (drive_id,))
            db_files = {r["path"]: {"checksum": r["checksum"], "modified_date": r["modified_date"], "size": r["size"]} for r in cursor.fetchall()}
            
            # Define throttled progress callback to prevent UI thread lag
            last_update = [0.0]
            def progress(current, total, filename):
                if is_scheduled:
                    return
                now = time.time()
                if now - last_update[0] >= 0.15 or current == total:
                    last_update[0] = now
                    self._window.evaluate_js(f"updateScanProgress({current}, {total}, {json.dumps(filename)})")

            # Determine which subfolders were previously scanned
            scanned_subfolders = set()
            for path_in_db in db_files:
                if "/" in path_in_db:
                    scanned_subfolders.add(path_in_db.rsplit("/", 1)[0])

            # Scan root files on disk
            disk_files = scanner.scan_directory(path, progress_callback=progress, cancel_event=self._cancel_event)
            
            # Scan subfolders on disk
            for sub in scanned_subfolders:
                if self._cancel_event.is_set():
                    break
                sub_abs = os.path.join(path, sub.replace("/", "\\"))
                if os.path.exists(sub_abs):
                    sub_files = scanner.scan_directory(sub_abs, progress_callback=progress, cancel_event=self._cancel_event)
                    for sf in sub_files:
                        sf["path"] = f"{sub}/{sf['path']}"
                    disk_files.extend(sub_files)

            if self._cancel_event.is_set():
                raise Exception("Rescan cancelled.")
                
            added_changed_files = []
            scanned_paths = set()
            
            # Perform diffing
            for f in disk_files:
                rel_path = f["path"]
                scanned_paths.add(rel_path)
                
                # Check if it exists in cache and hasn't changed
                if rel_path in db_files:
                    cached = db_files[rel_path]
                    # Compare size and modified date first
                    if cached["size"] == f["size"] and cached["modified_date"] == f["modified_date"]:
                        continue # file unchanged
                
                # File is new or changed - save to DB
                cursor.execute("""
                INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """, (drive_id, f["name"], rel_path, f["size"], f["type"], f["modified_date"], f["checksum"]))
                
                added_changed_files.append(f)
                
            # Find deleted files (existed in DB but not on disk)
            deleted_count = 0
            for path_in_db in db_files:
                # To properly handle deletions in subfolders as well, 
                # we should only skip deletion if the parent directory wasn't scanned.
                # However, since we now rescan all previously scanned subfolders, 
                # any path_in_db (whether root child or nested) that is not in scanned_paths
                # should be marked as deleted!
                if path_in_db not in scanned_paths:
                    cursor.execute("UPDATE files SET is_deleted = 1 WHERE drive_id = ? AND path = ?", (drive_id, path_in_db))
                    deleted_count += 1
                    # Also append deleted flag to sync list
                    added_changed_files.append({
                        "name": os.path.basename(path_in_db),
                        "path": path_in_db,
                        "size": 0,
                        "type": "Deleted",
                        "modified_date": now_str,
                        "checksum": "",
                        "is_deleted": 1
                    })
                    
            # Update drive metadata
            cursor.execute("""
            UPDATE drives 
            SET total_size = ?, used_size = ?, free_size = ?, last_scanned = ?, health_status = ?
            WHERE id = ?
            """, (total_size, used_size, free_size, now_str, health, drive_id))
            
            conn.commit()
            conn.close()
            
            # Trigger automatic CSV backup and report a non-fatal backup failure.
            backup_path = database.create_database_backup_csv()
            
            # Sync diffs to Sheets if enabled
            if added_changed_files and self._settings.get("auto_sync") and self._settings.get("spreadsheet_id"):
                threading.Thread(target=self.sync_drive_to_sheets_background, args=(drive_id, added_changed_files), daemon=True).start()
                
            if is_scheduled:
                # Trigger a frontend message about completed background scan
                msg = f"Background scan finished for drive: {label}. Found {len(added_changed_files)} changes."
                self._window.evaluate_js(f"showToast({json.dumps(msg)}, 'success')")
                self._window.evaluate_js("initApp()")
                
            return {
                "added_count": len(added_changed_files),
                "deleted_count": deleted_count,
                "backup_warning": None if backup_path else "Rescan completed, but the catalog backup could not be created. Check the AppData folder permissions."
            }
        finally:
            self._is_scanning = False

    def sync_drive_to_sheets_background(self, drive_id, files_list):
        try:
            creds = self._settings.get("credentials_path")
            sheet_id = self._settings.get("spreadsheet_id")
            if not creds or not sheet_id:
                return
                
            client = sheets_sync.get_gspread_client(creds)
            
            # Sync organized side-by-side catalog format
            sheets_sync.sync_organized_drives_to_sheets(client, sheet_id)
            
            print("Auto-sheets synchronization completed successfully.")
        except Exception as e:
            print("Auto-sync error:", e)

    def trigger_sync(self):
        # Manual sync of all drives & files to Google Sheets
        creds = self._settings.get("credentials_path")
        sheet_id = self._settings.get("spreadsheet_id")
        if not creds or not sheet_id:
            raise Exception("Please configure Google Sheets API credentials and Spreadsheet ID in Settings.")
            
        try:
            client = sheets_sync.get_gspread_client(creds)
            sheets_sync.sync_organized_drives_to_sheets(client, sheet_id)
            return True
        except Exception as e:
            print("Manual Sheets Sync Error:", e)
            raise e

    def pull_sync_from_sheets(self):
        creds = self._settings.get("credentials_path")
        sheet_id = self._settings.get("spreadsheet_id")
        if not creds or not sheet_id:
            raise Exception("Please configure Google Sheets API credentials and Spreadsheet ID in Settings.")
            
        try:
            client = sheets_sync.get_gspread_client(creds)
            count = sheets_sync.pull_from_sheets(client, sheet_id)
            backup_path = database.create_database_backup_csv()
            return {"success": True, "count": count, "backup_warning": None if backup_path else "Sync completed, but the catalog backup could not be created."}
        except Exception as e:
            print("Sync from Sheets Error:", e)
            raise e

    def import_csv_catalog_dialog(self):
        try:
            csv_path = self.browse_file("CSV files (*.csv);;All files (*.*)")
            if not csv_path:
                return {"success": False, "msg": "No file selected."}
                
            count = database.import_csv_catalog(csv_path)
            backup_path = database.create_database_backup_csv()
            return {"success": True, "count": count, "backup_warning": None if backup_path else "Import completed, but the catalog backup could not be created."}
        except Exception as e:
            print("Import CSV error:", e)
            raise e

    def export_catalog_report(self, export_format):
        try:
            import csv
            
            # Build default filename and open Save Dialog
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            default_filename = f"drive_catalog_report_{timestamp}.csv"
            
            save_path = self._window.create_file_dialog(
                webview.SAVE_DIALOG,
                file_types=["CSV files (*.csv)"],
                save_filename=default_filename
            )
            if not save_path:
                return None # User cancelled the dialog
                
            # pywebview returns a sequence of selected paths on some backends
            # (including a tuple on Windows).  Extract the selected filename
            # before passing it to open(), which accepts a path, not a tuple.
            filename = save_path[0] if isinstance(save_path, (list, tuple)) else os.fspath(save_path)
            
            rows = database.generate_catalog_rows()
            with open(filename, "w", newline="", encoding="utf-8") as csvfile:
                writer = csv.writer(csvfile)
                writer.writerows(rows)
                
            return os.path.abspath(filename)
            
        except Exception as e:
            print("Failed to export report:", e)
            raise e

    def open_backups_folder(self):
        try:
            appdata_dir = os.environ.get("APPDATA")
            if appdata_dir:
                backup_dir = os.path.join(appdata_dir, "DriveCatalogManager")
            else:
                backup_dir = os.path.abspath(".")
            os.startfile(backup_dir)
            return True
        except Exception as e:
            print("Failed to open backups folder:", e)
            return False

    def import_raw_backup_dialog(self):
        try:
            csv_path = self.browse_file("CSV backup files (*.csv);;All files (*.*)")
            if not csv_path:
                return {"success": False, "msg": "No file selected."}
                
            count = database.import_raw_backup_csv(csv_path)
            # Update backup CSV to include imported items
            backup_path = database.create_database_backup_csv()
            return {"success": True, "count": count, "backup_warning": None if backup_path else "Restore completed, but the catalog backup could not be created."}
        except Exception as e:
            print("Import backup error:", e)
            raise e

    def get_categories(self):
        return database.get_categories()

    def add_category(self, name, color):
        return database.add_category(name, color)

    def delete_category(self, name):
        return database.delete_category(name)

    def update_drive_tag(self, drive_id, tag):
        return database.update_drive_tag(drive_id, tag)

def get_resource_path(relative_path):
    import sys
    try:
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

def start_app():
    # Initialize SQLite and pre-populate
    database.init_db()
    
    js_api = JSAPI()
    
    web_path = get_resource_path("web/index.html")
    
    # Create webview window
    window = webview.create_window(
        title="Drive Catalog Dashboard",
        url=web_path,
        js_api=js_api,
        width=1000,
        height=720,
        min_size=(900, 600),
        background_color="#0b0c10"
    )
    
    js_api._set_window(window)
    webview.start(debug=False)

if __name__ == "__main__":
    start_app()
