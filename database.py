import sqlite3
import os
import re
import hashlib
import csv

def get_db_path():
    appdata_dir = os.environ.get("APPDATA")
    if appdata_dir:
        db_dir = os.path.join(appdata_dir, "DriveCatalogManager")
    else:
        db_dir = os.path.abspath(".")
    os.makedirs(db_dir, exist_ok=True)
    return os.path.join(db_dir, "drive_catalog.db")

DB_PATH = get_db_path()

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Create categories table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        color TEXT NOT NULL
    )
    """)
    
    # Pre-populate default categories if empty
    cursor.execute("SELECT COUNT(*) FROM categories")
    if cursor.fetchone()[0] == 0:
        default_cats = [
            ('live', '#4caf50'),
            ('archive', '#2196f3'),
            ('backup', '#ff9800'),
            ('mirror', '#4caf50'),
            ('other', '#9e9e9e')
        ]
        cursor.executemany("INSERT INTO categories (name, color) VALUES (?, ?)", default_cats)
        conn.commit()

    # Create drives table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS drives (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        path TEXT UNIQUE,
        label TEXT NOT NULL,
        tag TEXT DEFAULT 'other',
        total_size INTEGER DEFAULT 0,
        used_size INTEGER DEFAULT 0,
        free_size INTEGER DEFAULT 0,
        last_scanned TEXT,
        health_status TEXT DEFAULT 'Unknown',
        volume_serial TEXT
    )
    """)
    
    # Run migration to add volume_serial column if it is an existing DB
    try:
        cursor.execute("ALTER TABLE drives ADD COLUMN volume_serial TEXT")
    except sqlite3.OperationalError:
        pass
    
    conn.commit()
    
    # Create files table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        drive_id INTEGER,
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        size INTEGER DEFAULT 0,
        type TEXT DEFAULT 'Other',
        modified_date TEXT,
        checksum TEXT,
        is_deleted INTEGER DEFAULT 0,
        FOREIGN KEY(drive_id) REFERENCES drives(id),
        UNIQUE(drive_id, path) ON CONFLICT REPLACE
    )
    """)
    
    conn.commit()
    conn.close()
    
    # import_sample_csv_if_empty()

def parse_size_to_bytes(size_str):
    if not size_str:
        return 0
    size_str = size_str.strip().upper()
    match = re.match(r"([\d\.,]+)\s*(TB|GB|MB|KB|B)?", size_str)
    if not match:
        return 0
    val_str, unit = match.groups()
    val = float(val_str.replace(",", ""))
    if not unit:
        unit = "B"
    units = {
        "TB": 1024**4,
        "GB": 1024**3,
        "MB": 1024**2,
        "KB": 1024,
        "B": 1
    }
    return int(val * units.get(unit, 1))

def clean_item_name(name):
    if not name:
        return ""
    name = name.strip()
    if name.lower().endswith(" folder"):
        name = name[:-7].strip()
    elif name.lower().endswith(" file"):
        name = name[:-5].strip()
    return name

def make_synthetic_hash(name, size):
    h = hashlib.md5()
    h.update(name.lower().encode('utf-8'))
    h.update(str(size).encode('utf-8'))
    return h.hexdigest()

def classify_extension(name):
    # Classify file types
    ext = os.path.splitext(name)[1].lower()
    videos = ('.mp4', '.mkv', '.avi', '.mov', '.flv', '.wmv', '.webm', '.m4v')
    audio = ('.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg', '.wma')
    images = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.svg', '.tiff', '.webp')
    docs = ('.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt', '.txt', '.csv', '.rtf', '.srt')
    archives = ('.zip', '.rar', '.7z', '.tar', '.gz', '.bz2')
    installers = ('.exe', '.msi', '.dmg', '.sh', '.bat', '.cmd')
    
    if ext in videos:
        return 'Video'
    elif ext in audio:
        return 'Audio'
    elif ext in images:
        return 'Image'
    elif ext in docs:
        return 'Document'
    elif ext in archives:
        return 'Archive'
    elif ext in installers:
        return 'Installer'
    else:
        return 'Other'

def get_resource_path(relative_path):
    import sys
    try:
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

def import_sample_csv_if_empty():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Check if there are already drives
    cursor.execute("SELECT COUNT(*) FROM drives")
    count = cursor.fetchone()[0]
    if count > 0:
        conn.close()
        return

    csv_path = get_resource_path("DISK OCCUPAITION - Organized_Drives.csv")
    if not os.path.exists(csv_path):
        conn.close()
        return

    print("Pre-populating database with organized drives from CSV...")
    drive_regex = re.compile(r"^(.*?)\s*\(([\d\.]+)\s*(TB|GB|MB|KB|B)\)$", re.IGNORECASE)
    
    drives = []
    current_category = "other"
    left_drive = None
    right_drive = None
    in_details = False

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            row = [c.strip() for c in row]
            while len(row) < 7:
                row.append("")
                
            row_str = "".join(row).strip()
            if not row_str:
                continue

            row_upper = row_str.upper()
            
            if "LIVE DRIVES" in row_upper:
                in_details = True
                current_category = "live"
                continue
            elif "ARC DRIVES" in row_upper:
                current_category = "archive"
                continue
            elif "BACKUP DRIVES" in row_upper:
                current_category = "backup"
                continue
            elif "MIRROR DRIVES" in row_upper:
                current_category = "mirror"
                continue
            elif "OTHER DRIVES" in row_upper:
                current_category = "other"
                continue
            
            if not in_details:
                continue

            def is_header(cell):
                c = cell.lower().strip()
                return c in ("contents", "space", "contents,space", "")

            # Check Left Drive Header
            left_cell = row[1]
            left_match = drive_regex.search(left_cell)
            left_is_header = False
            if left_match:
                left_is_header = True
                if left_drive:
                    drives.append(left_drive)
                label, cap_val, cap_unit = left_match.groups()
                left_drive = {
                    "label": label.strip(),
                    "tag": current_category,
                    "total_size": parse_size_to_bytes(f"{cap_val} {cap_unit}"),
                    "free_size": 0,
                    "used_size": 0,
                    "files": []
                }

            # Check Right Drive Header
            right_cell = row[5]
            right_match = drive_regex.search(right_cell)
            right_is_header = False
            if right_match:
                right_is_header = True
                if right_drive:
                    drives.append(right_drive)
                label, cap_val, cap_unit = right_match.groups()
                right_drive = {
                    "label": label.strip(),
                    "tag": current_category,
                    "total_size": parse_size_to_bytes(f"{cap_val} {cap_unit}"),
                    "free_size": 0,
                    "used_size": 0,
                    "files": []
                }

            # Left content
            if left_drive and not left_is_header and row[1]:
                if not is_header(row[1]):
                    item_name = row[1]
                    item_size_str = row[2]
                    
                    if "free" in item_name.lower():
                        left_drive["free_size"] = parse_size_to_bytes(item_size_str)
                        left_drive["used_size"] = left_drive["total_size"] - left_drive["free_size"]
                        drives.append(left_drive)
                        left_drive = None
                    else:
                        is_folder = "folder" in item_name.lower()
                        clean_name = clean_item_name(item_name)
                        size_bytes = parse_size_to_bytes(item_size_str)
                        left_drive["files"].append({
                            "name": clean_name,
                            "is_folder": is_folder,
                            "size": size_bytes
                        })

            # Right content
            if right_drive and not right_is_header and row[5]:
                if not is_header(row[5]):
                    item_name = row[5]
                    item_size_str = row[6]
                    
                    if "free" in item_name.lower():
                        right_drive["free_size"] = parse_size_to_bytes(item_size_str)
                        right_drive["used_size"] = right_drive["total_size"] - right_drive["free_size"]
                        drives.append(right_drive)
                        right_drive = None
                    else:
                        is_folder = "folder" in item_name.lower()
                        clean_name = clean_item_name(item_name)
                        size_bytes = parse_size_to_bytes(item_size_str)
                        right_drive["files"].append({
                            "name": clean_name,
                            "is_folder": is_folder,
                            "size": size_bytes
                        })

    if left_drive:
        drives.append(left_drive)
    if right_drive:
        drives.append(right_drive)

    import datetime
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Insert parsed data into DB
    for d in drives:
        # Create a unique path identifier for simulation
        fake_path = f"SIM_DRIVE:\\{d['label']}"
        cursor.execute("""
        INSERT OR REPLACE INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (fake_path, d["label"], d["tag"], d["total_size"], d["used_size"], d["free_size"], now_str, 'Healthy'))
        
        drive_id = cursor.lastrowid
        
        for f in d["files"]:
            file_type = 'Directory' if f["is_folder"] else classify_extension(f["name"])
            checksum = make_synthetic_hash(f["name"], f["size"])
            
            cursor.execute("""
            INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (drive_id, f["name"], f["name"], f["size"], file_type, now_str, checksum, 0))

    conn.commit()
    conn.close()
    print("Database initialization complete.")

def get_drives():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT d.*, COUNT(f.id) as file_count 
    FROM drives d 
    LEFT JOIN files f ON d.id = f.drive_id AND f.is_deleted = 0
    GROUP BY d.id
    """)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def get_drive(drive_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM drives WHERE id = ?", (drive_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def delete_drive(drive_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM files WHERE drive_id = ?", (drive_id,))
    cursor.execute("DELETE FROM drives WHERE id = ?", (drive_id,))
    conn.commit()
    conn.close()

def update_drive_tag(drive_id, tag):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE drives SET tag = ? WHERE id = ?", (tag, drive_id))
    conn.commit()
    conn.close()

def get_duplicate_groups():
    conn = get_db_connection()
    cursor = conn.cursor()
    # Query files that have duplicates based on checksum (excluding Directory types and empty checksums)
    cursor.execute("""
    SELECT checksum, COUNT(*) as copies, SUM(size) as total_size, name
    FROM files 
    WHERE checksum IS NOT NULL AND checksum != '' AND type != 'Directory' AND is_deleted = 0
    GROUP BY checksum
    HAVING copies > 1
    ORDER BY total_size DESC
    """)
    groups = [dict(g) for g in cursor.fetchall()]
    
    # For each group, get file details
    for g in groups:
        cursor.execute("""
        SELECT f.*, d.label as drive_label, d.path as drive_path
        FROM files f
        JOIN drives d ON f.drive_id = d.id
        WHERE f.checksum = ? AND f.is_deleted = 0
        """, (g["checksum"],))
        g["files"] = [dict(f) for f in cursor.fetchall()]
        
    conn.close()
    return groups

def search_files(query_str="", drive_id=None, tag=None, file_type=None, min_size=None, max_size=None, limit=100):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Determine if we are actively searching or filtering files by type/size
    is_searching = False
    if query_str:
        is_searching = True
    if file_type:
        is_searching = True
    if min_size is not None and min_size > 0:
        is_searching = True
    if max_size is not None:
        is_searching = True

    sql = """
    SELECT f.*, d.label as drive_label, d.tag as drive_tag
    FROM files f
    JOIN drives d ON f.drive_id = d.id
    WHERE f.is_deleted = 0
    """
    if not is_searching:
        sql += "  AND f.path NOT LIKE '%/%'\n"
        
    params = []
    
    if query_str:
        sql += " AND f.name LIKE ?"
        params.append(f"%{query_str}%")
        
    if drive_id:
        sql += " AND f.drive_id = ?"
        params.append(drive_id)
        
    if tag:
        sql += " AND d.tag = ?"
        params.append(tag)
        
    if file_type:
        sql += " AND f.type = ?"
        params.append(file_type)
        
    if min_size is not None:
        sql += " AND f.size >= ?"
        params.append(min_size)
        
    if max_size is not None:
        sql += " AND f.size <= ?"
        params.append(max_size)
        
    sql += " ORDER BY f.size DESC LIMIT ?"
    params.append(limit)
    
    cursor.execute(sql, params)
    rows = [dict(r) for r in cursor.fetchall()]
    
    # Check if directories have sub-items scanned
    for r in rows:
        if r["type"] == "Directory":
            prefix = r["path"].replace("\\", "/").rstrip("/") + "/%"
            cursor.execute("SELECT 1 FROM files WHERE drive_id = ? AND path LIKE ? AND is_deleted = 0 LIMIT 1", (r["drive_id"], prefix))
            r["has_children"] = cursor.fetchone() is not None
        else:
            r["has_children"] = False
            
    conn.close()
    return rows

def get_folder_contents(drive_id, folder_path):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    prefix = folder_path.replace("\\", "/").rstrip("/") + "/"
    
    cursor.execute("""
    SELECT f.*, d.label as drive_label, d.tag as drive_tag
    FROM files f
    JOIN drives d ON f.drive_id = d.id
    WHERE f.drive_id = ? AND f.path LIKE ? AND f.is_deleted = 0
    """, (drive_id, f"{prefix}%"))
    
    all_subfiles = [dict(r) for r in cursor.fetchall()]
    
    direct_children = []
    prefix_len = len(prefix)
    for f in all_subfiles:
        rel = f["path"][prefix_len:]
        if "/" not in rel and "\\" not in rel:
            if f["type"] == "Directory":
                sub_prefix = f["path"].replace("\\", "/").rstrip("/") + "/%"
                cursor.execute("SELECT 1 FROM files WHERE drive_id = ? AND path LIKE ? AND is_deleted = 0 LIMIT 1", (drive_id, sub_prefix))
                f["has_children"] = cursor.fetchone() is not None
            else:
                f["has_children"] = False
            direct_children.append(f)
            
    conn.close()
    return direct_children

def get_dashboard_summary():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Totals
    cursor.execute("SELECT COUNT(*) FROM drives")
    total_drives = cursor.fetchone()[0]
    
    cursor.execute("SELECT SUM(total_size), SUM(used_size), SUM(free_size) FROM drives")
    totals = cursor.fetchone()
    total_capacity = totals[0] or 0
    total_used = totals[1] or 0
    total_free = totals[2] or 0
    
    # Category stats (Live, Archive, Backup, Mirror, Other)
    cursor.execute("""
    SELECT tag, SUM(total_size) as total, SUM(used_size) as used, SUM(free_size) as free
    FROM drives 
    GROUP BY tag
    """)
    category_rows = cursor.fetchall()
    category_stats = {}
    category_sizes = {}
    for r in category_rows:
        t = r["tag"]
        category_stats[t] = {
            "total": r["total"] or 0,
            "used": r["used"] or 0,
            "free": r["free"] or 0
        }
        category_sizes[t] = r["used"] or 0
        
    # Fetch all categories to ensure they are represented even if empty
    cursor.execute("SELECT name FROM categories")
    all_categories = [row["name"] for row in cursor.fetchall()]

    for tag in all_categories:
        if tag not in category_stats:
            category_stats[tag] = {"total": 0, "used": 0, "free": 0}
        if tag not in category_sizes:
            category_sizes[tag] = 0
            
    # File type breakdown
    cursor.execute("""
    SELECT type, SUM(size) as total_size, COUNT(*) as count
    FROM files
    WHERE is_deleted = 0 AND type != 'Directory'
    GROUP BY type
    """)
    file_type_rows = [dict(r) for r in cursor.fetchall()]
    
    # Duplicate stats
    cursor.execute("""
    SELECT COUNT(DISTINCT checksum) as unique_dups, COUNT(*) as total_dups, SUM(size) as wasted_size
    FROM files
    WHERE checksum IN (
        SELECT checksum FROM files 
        WHERE checksum IS NOT NULL AND checksum != '' AND type != 'Directory' AND is_deleted = 0
        GROUP BY checksum HAVING COUNT(*) > 1
    ) AND is_deleted = 0
    """)
    dup_row = cursor.fetchone()
    # Wasted space = total dups size - unique dups size (approximation)
    # Let's calculate exactly
    cursor.execute("""
    SELECT checksum, COUNT(*), SUM(size), MAX(size)
    FROM files
    WHERE checksum IS NOT NULL AND checksum != '' AND type != 'Directory' AND is_deleted = 0
    GROUP BY checksum
    HAVING COUNT(*) > 1
    """)
    dup_list = cursor.fetchall()
    wasted_space = sum(row[2] - row[3] for row in dup_list)
    duplicate_count = sum(row[1] for row in dup_list)
    
    conn.close()
    
    return {
        "total_drives": total_drives,
        "total_capacity": total_capacity,
        "total_used": total_used,
        "total_free": total_free,
        "category_sizes": category_sizes,
        "category_stats": category_stats,
        "file_type_sizes": file_type_rows,
        "duplicate_wasted_space": wasted_space,
        "duplicate_count": duplicate_count
    }

def generate_catalog_rows():
    # Helper to format file sizes
    def format_size(size_bytes):
        if size_bytes is None:
            return "0 B"
        if size_bytes >= 1024**4:
            return f"{round(size_bytes / (1024**4), 2)} TB"
        if size_bytes >= 1024**3:
            return f"{round(size_bytes / (1024**3), 2)} GB"
        if size_bytes >= 1024**2:
            return f"{round(size_bytes / (1024**2), 2)} MB"
        if size_bytes >= 1024:
            return f"{round(size_bytes / 1024, 2)} KB"
        return f"{size_bytes} B"

    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Fetch all drives
    cursor.execute("SELECT id, path, label, tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial FROM drives")
    drives = [dict(r) for r in cursor.fetchall()]
    
    rows = []
    rows.append(["DRIVES"])
    rows.append(["Drive Label", "Path", "Tag", "Total Size", "Used Size", "Free Size", "Last Scanned", "Health Status", "Volume Serial"])
    
    for d in drives:
        rows.append([
            d["label"],
            d["path"],
            d["tag"] or "other",
            format_size(d["total_size"]),
            format_size(d["used_size"]),
            format_size(d["free_size"]),
            d["last_scanned"] or "",
            d["health_status"] or "Healthy",
            d["volume_serial"] or ""
        ])
        
    rows.append([]) # empty separator line
    
    rows.append(["FILES"])
    rows.append(["Drive Label", "File Name", "File Path", "Size", "Type", "Modified Date", "Checksum"])
    
    for d in drives:
        cursor.execute("SELECT name, path, size, type, modified_date, checksum FROM files WHERE drive_id = ? AND is_deleted = 0", (d["id"],))
        files = cursor.fetchall()
        for f in files:
            rows.append([
                d["label"],
                f["name"],
                f["path"],
                format_size(f["size"]),
                f["type"],
                f["modified_date"] or "",
                f["checksum"] or ""
            ])
            
    conn.close()
    return rows

def parse_and_import_catalog_rows(rows):
    conn = get_db_connection()
    cursor = conn.cursor()
    import datetime
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    in_drives = False
    in_files = False
    
    drives_created = {} # label -> drive_id
    
    for row in rows:
        row = [c.strip() for c in row]
        if not row or all(c == "" for c in row):
            continue
            
        first_cell = row[0].upper()
        if "DRIVES" in first_cell and len(row) > 0:
            in_drives = True
            in_files = False
            continue
        elif "FILES" in first_cell and len(row) > 0:
            in_drives = False
            in_files = True
            continue
            
        if in_drives:
            # Check if this is the header row
            if row[0].lower() == "drive label":
                continue
                
            # Ensure we have enough columns
            while len(row) < 9:
                row.append("")
                
            d_label = row[0]
            d_path = row[1]
            d_tag = row[2] or "other"
            d_total = parse_size_to_bytes(row[3])
            d_used = parse_size_to_bytes(row[4])
            d_free = parse_size_to_bytes(row[5])
            d_scanned = row[6] or now_str
            d_health = row[7] or "Healthy"
            d_serial = row[8] or None
            
            if not d_label:
                continue
                
            # If path is not set, generate simulated path
            if not d_path:
                d_path = f"SIM_DRIVE:\\{d_label}"
                
            # Insert or update drive
            cursor.execute("SELECT id FROM drives WHERE label = ? OR path = ?", (d_label, d_path))
            existing = cursor.fetchone()
            if existing:
                drive_id = existing["id"]
                # Clear old files for this drive to overwrite
                cursor.execute("DELETE FROM files WHERE drive_id = ?", (drive_id,))
                cursor.execute("""
                UPDATE drives SET path = ?, tag = ?, total_size = ?, used_size = ?, free_size = ?, 
                                  last_scanned = ?, health_status = ?, volume_serial = ?
                WHERE id = ?
                """, (d_path, d_tag, d_total, d_used, d_free, d_scanned, d_health, d_serial, drive_id))
            else:
                cursor.execute("""
                INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (d_path, d_label, d_tag, d_total, d_used, d_free, d_scanned, d_health, d_serial))
                drive_id = cursor.lastrowid
                
            drives_created[d_label] = drive_id
            
        elif in_files:
            # Check if this is the header row
            if row[0].lower() == "drive label":
                continue
                
            # Ensure we have enough columns
            while len(row) < 7:
                row.append("")
                
            d_label = row[0]
            f_name = row[1]
            f_path = row[2]
            f_size = parse_size_to_bytes(row[3])
            f_type = row[4]
            f_modified = row[5] or now_str
            f_checksum = row[6]
            
            if not d_label or not f_name:
                continue
                
            drive_id = drives_created.get(d_label)
            if not drive_id:
                # If drive was not declared in DRIVES section, lookup in DB
                cursor.execute("SELECT id FROM drives WHERE label = ?", (d_label,))
                db_d = cursor.fetchone()
                if db_d:
                    drive_id = db_d["id"]
                    drives_created[d_label] = drive_id
                else:
                    # Create simulated drive if it doesn't exist
                    fake_path = f"SIM_DRIVE:\\{d_label}"
                    cursor.execute("""
                    INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (fake_path, d_label, "other", 0, 0, 0, now_str, "Healthy"))
                    drive_id = cursor.lastrowid
                    drives_created[d_label] = drive_id
                    
            if not f_path:
                f_path = f_name
                
            # Classify type if missing/Directory type
            if not f_type:
                f_type = classify_extension(f_name)
                
            # Synthesize checksum if missing
            if not f_checksum:
                f_checksum = make_synthetic_hash(f_name, f_size)
                
            cursor.execute("""
            INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0)
            """, (drive_id, f_name, f_path, f_size, f_type, f_modified, f_checksum))
            
    conn.commit()
    conn.close()
    return len(drives_created)

def import_csv_catalog(csv_path):
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        return parse_and_import_catalog_rows(reader)

def create_database_backup_csv():
    conn = None
    try:
        appdata_dir = os.environ.get("APPDATA")
        if appdata_dir:
            backup_dir = os.path.join(appdata_dir, "DriveCatalogManager")
        else:
            backup_dir = os.path.abspath(".")
        os.makedirs(backup_dir, exist_ok=True)
        backup_path = os.path.join(backup_dir, "drive_catalog_backup.csv")
        
        rows = generate_catalog_rows()
        with open(backup_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerows(rows)
            
        print(f"Automatic CSV catalog backup created at: {backup_path}")
        return backup_path
    except Exception as e:
        print("Failed to create database CSV backup:", e)
        return None

def import_raw_backup_csv(csv_path):
    try:
        # Inspect header
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            try:
                first_row = next(reader)
            except StopIteration:
                first_row = []
                
        # If header contains "Drive Label", "Drive Path", "Drive Tag", etc.
        # it is the legacy flat format
        if first_row and "Drive Label" in first_row and "Drive Path" in first_row:
            # Parse legacy flat format
            conn = get_db_connection()
            cursor = conn.cursor()
            
            import datetime
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            with open(csv_path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                drive_map = {}
                
                for row in reader:
                    d_label = row.get("Drive Label", "")
                    d_path = row.get("Drive Path", "")
                    d_tag = row.get("Drive Tag", "other") or "other"
                    f_name = row.get("File Name", "")
                    f_path = row.get("File Path", "")
                    f_size = row.get("File Size", "0")
                    f_type = row.get("File Type", "Other")
                    f_modified = row.get("Modified Date", "")
                    f_checksum = row.get("Checksum", "")
                    if not d_label or not d_path:
                        continue

                    def backup_int(column):
                        try:
                            return int(row.get(column, 0) or 0)
                        except (TypeError, ValueError):
                            return 0

                    total_size = backup_int("Drive Total Size")
                    used_size = backup_int("Drive Used Size")
                    free_size = backup_int("Drive Free Size")
                    last_scanned = row.get("Drive Last Scanned", "") or now_str
                    health_status = row.get("Drive Health Status", "") or "Healthy"
                    volume_serial = row.get("Drive Volume Serial", "") or None
                    
                    drive_key = (d_label, d_path)
                    if drive_key not in drive_map:
                        cursor.execute("SELECT id FROM drives WHERE label = ? AND path = ?", (d_label, d_path))
                        existing = cursor.fetchone()
                        if existing:
                            drive_id = existing["id"]
                            cursor.execute("""
                            UPDATE drives SET tag = ?, total_size = ?, used_size = ?, free_size = ?,
                                last_scanned = ?, health_status = ?, volume_serial = ? WHERE id = ?
                            """, (d_tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial, drive_id))
                        else:
                            cursor.execute("""
                            INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """, (d_path, d_label, d_tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial))
                            drive_id = cursor.lastrowid
                        drive_map[drive_key] = drive_id
                        
                    drive_id = drive_map[drive_key]
                    
                    if f_path:
                        cursor.execute("""
                        INSERT OR REPLACE INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                        """, (drive_id, f_name, f_path, int(f_size or 0), f_type, f_modified, f_checksum))
                        
            conn.commit()
            conn.close()
            return len(drive_map)
        else:
            # Fallback to standard side-by-side format
            return import_csv_catalog(csv_path)
    except Exception as e:
        print("Error importing raw backup CSV:", e)
        raise

def get_categories():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT name, color FROM categories ORDER BY name")
    rows = cursor.fetchall()
    conn.close()
    return [{"name": r["name"], "color": r["color"]} for r in rows]

def set_categories(cats_list):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        for cat in cats_list:
            cursor.execute("""
            INSERT INTO categories (name, color) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET color=excluded.color
            """, (cat["name"].strip().lower(), cat["color"]))
        conn.commit()
    except Exception as e:
        print("Error setting categories:", e)
    finally:
        conn.close()

def add_category(name, color):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO categories (name, color) VALUES (?, ?)", (name.strip().lower(), color))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    finally:
        conn.close()
    return success

def delete_category(name):
    conn = get_db_connection()
    cursor = conn.cursor()
    name = name.strip().lower()
    if name == 'other':
        conn.close()
        return False  # Prevent deleting 'other'
    
    # Update drives using this category to 'other'
    cursor.execute("UPDATE drives SET tag = 'other' WHERE tag = ?", (name,))
    
    # Delete the category
    cursor.execute("DELETE FROM categories WHERE name = ?", (name,))
    conn.commit()
    conn.close()
    return True

def update_drive_tag(drive_id, tag):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("UPDATE drives SET tag = ? WHERE id = ?", (tag, drive_id))
        conn.commit()
        return True
    except Exception as e:
        print("Error updating drive tag:", e)
        return False
    finally:
        conn.close()
