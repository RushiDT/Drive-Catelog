import unittest
import os
import sqlite3
import database

class TestDatabaseOperations(unittest.TestCase):
    def setUp(self):
        # Override DB_PATH to use a test database
        database.DB_PATH = "test_drive_catalog.db"
        if os.path.exists(database.DB_PATH):
            os.remove(database.DB_PATH)
        database.init_db()

    def tearDown(self):
        if os.path.exists(database.DB_PATH):
            os.remove(database.DB_PATH)

    def test_database_init(self):
        self.assertTrue(os.path.exists(database.DB_PATH))
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [r[0] for r in cursor.fetchall()]
        conn.close()
        self.assertIn("drives", tables)
        self.assertIn("files", tables)

    def test_add_and_get_drives(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, ("T:\\", "Test Drive", "backup", 1000, 800, 200, "2026-07-13", "Healthy"))
        conn.commit()
        conn.close()

        drives = database.get_drives()
        self.assertGreaterEqual(len(drives), 1)
        test_drive = next(d for d in drives if d["path"] == "T:\\")
        self.assertEqual(test_drive["label"], "Test Drive")
        self.assertEqual(test_drive["tag"], "backup")
        self.assertEqual(test_drive["total_size"], 1000)

    def test_search_files(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, ("X:\\", "Search Drive", "live", 2000, 1000, 1000, "2026-07-13", "Healthy"))
        drive_id = cursor.lastrowid
        
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (drive_id, "hello.txt", "hello.txt", 500, "Document", "2026-07-13", "hash123"))
        
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (drive_id, "movie.mp4", "movie.mp4", 5000, "Video", "2026-07-13", "hash456"))
        
        conn.commit()
        conn.close()

        # Search by name
        results = database.search_files(query_str="hello")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "hello.txt")

        # Search by type
        results = database.search_files(file_type="Video")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "movie.mp4")

    def test_search_files_includes_entries_larger_than_10_tb_by_default(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, ("W:\\", "Large Drive", "archive", 12_000_000_000_000, 11_000_000_000_000, 1_000_000_000_000, "2026-07-14", "Healthy"))
        drive_id = cursor.lastrowid
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (drive_id, "Mapped Folder", "Mapped Folder", 11_000_000_000_000, "Directory", "2026-07-14", "large-folder"))
        conn.commit()
        conn.close()

        results = database.search_files()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "Mapped Folder")

    def test_duplicate_groups(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, ("Y:\\", "Drive 1", "archive", 2000, 1000, 1000, "2026-07-13", "Healthy"))
        d1_id = cursor.lastrowid
        
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, ("Z:\\", "Drive 2", "archive", 2000, 1000, 1000, "2026-07-13", "Healthy"))
        d2_id = cursor.lastrowid
        
        # Insert identical files in different drives (duplicate)
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (d1_id, "dup.zip", "dup.zip", 300, "Archive", "2026-07-13", "same_hash"))
        
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (d2_id, "dup.zip", "dup.zip", 300, "Archive", "2026-07-13", "same_hash"))
        
        # Insert unique file
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (d1_id, "unique.zip", "unique.zip", 200, "Archive", "2026-07-13", "diff_hash"))
        
        conn.commit()
        conn.close()

        dups = database.get_duplicate_groups()
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["checksum"], "same_hash")
        self.assertEqual(dups[0]["copies"], 2)

    def test_volume_serial_read_write(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ("Z:\\", "Serial Drive", "live", 2000, 1000, 1000, "2026-07-13", "Healthy", "ABCD1234"))
        conn.commit()
        conn.close()

        drives = database.get_drives()
        test_drive = next(d for d in drives if d["path"] == "Z:\\")
        self.assertEqual(test_drive.get("volume_serial"), "ABCD1234")

    def test_backup_and_restore_raw_csv(self):
        # 0. Clear DB first to isolate backup contents
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM files")
        cursor.execute("DELETE FROM drives")
        conn.commit()
        conn.close()

        # 1. Insert mock drives and files to back up
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO drives (path, label, tag, total_size, used_size, free_size, last_scanned, health_status, volume_serial)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ("X:\\", "Backup Drive 1", "live", 4 * 1024**3, 3 * 1024**3, 1 * 1024**3, "2026-07-14 12:00:00", "Healthy", "11223344"))
        d1_id = cursor.lastrowid
        
        cursor.execute("""
        INSERT INTO files (drive_id, name, path, size, type, modified_date, checksum, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (d1_id, "backup_test.txt", "backup_test.txt", 1024, "Document", "2026-07-14 12:00:00", "checksum_backup"))
        conn.commit()
        conn.close()

        # 2. Trigger Backup
        backup_path = database.create_database_backup_csv()
        self.assertIsNotNone(backup_path)
        self.assertTrue(os.path.exists(backup_path))

        # 3. Clear database to simulate restoration from scratch
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM files")
        cursor.execute("DELETE FROM drives")
        conn.commit()
        conn.close()

        # Verify database is indeed empty
        self.assertEqual(len(database.get_drives()), 0)

        # 4. Trigger restore
        count = database.import_raw_backup_csv(backup_path)
        self.assertEqual(count, 1)

        # 5. Verify restored data
        drives = database.get_drives()
        self.assertEqual(len(drives), 1)
        self.assertEqual(drives[0]["label"], "Backup Drive 1")
        self.assertEqual(drives[0]["path"], "X:\\")
        # Clean up the backup file
        if os.path.exists(backup_path):
            os.remove(backup_path)

    def test_import_csv_catalog(self):
        # 0. Clear DB first
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM files")
        cursor.execute("DELETE FROM drives")
        conn.commit()
        conn.close()

        # 1. Create a dummy catalog report CSV with unified format
        import tempfile
        import csv
        
        fd, temp_path = tempfile.mkstemp(suffix=".csv")
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["DRIVES"])
                writer.writerow(["Drive Label", "Path", "Tag", "Total Size", "Used Size", "Free Size", "Last Scanned", "Health Status", "Volume Serial"])
                writer.writerow(["Ext Drive (Red)", "SIM_DRIVE:\\Ext Drive (Red)", "live", "4 TB", "1.2 TB", "2.8 TB", "2026-07-14 12:00:00", "Healthy", ""])
                writer.writerow([])
                writer.writerow(["FILES"])
                writer.writerow(["Drive Label", "File Name", "File Path", "Size", "Type", "Modified Date", "Checksum"])
                writer.writerow(["Ext Drive (Red)", "Documents", "Documents", "1.2 TB", "Directory", "2026-07-14 12:00:00", "doc_checksum"])
                writer.writerow(["Ext Drive (Red)", "movie.mp4", "movie.mp4", "2 GB", "Video", "2026-07-14 12:00:00", "movie_checksum"])

            # 2. Import the CSV catalog
            count = database.import_csv_catalog(temp_path)
            self.assertEqual(count, 1)

            # 3. Verify database updates
            drives = database.get_drives()
            self.assertEqual(len(drives), 1)
            self.assertEqual(drives[0]["label"], "Ext Drive (Red)")
            
            # Verify files and folders were inserted
            conn = database.get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT name, type, size FROM files WHERE drive_id = ?", (drives[0]["id"],))
            files = [dict(r) for r in cursor.fetchall()]
            conn.close()
            
            self.assertEqual(len(files), 2)
            docs_folder = next(f for f in files if f["name"] == "Documents")
            self.assertEqual(docs_folder["type"], "Directory")
            self.assertEqual(docs_folder["size"], int(1.2 * 1024**4))
            
            movie_file = next(f for f in files if f["name"] == "movie.mp4")
            self.assertEqual(movie_file["type"], "Video")
            self.assertEqual(movie_file["size"], 2 * 1024**3)

        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_pull_from_sheets(self):
        import sheets_sync
        from unittest.mock import MagicMock
        
        # 0. Clear DB first
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM files")
        cursor.execute("DELETE FROM drives")
        conn.commit()
        conn.close()

        # 1. Mock gspread client and spreadsheet
        mock_client = MagicMock()
        mock_sh = MagicMock()
        mock_client.open_by_key.return_value = mock_sh
        mock_client.open.return_value = mock_sh
        mock_client.open_by_url.return_value = mock_sh
        
        mock_sheet = MagicMock()
        mock_sheet.get_all_values.return_value = [
            ["DRIVES"],
            ["Drive Label", "Path", "Tag", "Total Size", "Used Size", "Free Size", "Last Scanned", "Health Status", "Volume Serial"],
            ["Test Drive", "SIM_DRIVE:\\Test Drive", "live", "1000 GB", "600 GB", "400 GB", "2026-07-14 12:00:00", "Healthy", ""],
            [],
            ["FILES"],
            ["Drive Label", "File Name", "File Path", "Size", "Type", "Modified Date", "Checksum"],
            ["Test Drive", "doc.pdf", "doc.pdf", "1.5 MB", "Document", "2026-07-14 12:00:00", "pdf_checksum"],
            ["Test Drive", "My Folder", "My Folder", "100 MB", "Directory", "2026-07-14 12:00:00", "folder_checksum"]
        ]
        
        mock_sh.worksheet.return_value = mock_sheet
        
        # 2. Call pull_from_sheets
        count = sheets_sync.pull_from_sheets(mock_client, "dummy_spreadsheet_id")
        self.assertEqual(count, 1) # 1 drive updated
        
        # 3. Verify db contents
        drives = database.get_drives()
        self.assertEqual(len(drives), 1)
        self.assertEqual(drives[0]["label"], "Test Drive")
        self.assertEqual(drives[0]["path"], "SIM_DRIVE:\\Test Drive")
        self.assertEqual(drives[0]["total_size"], 1000 * 1024**3)
        self.assertEqual(drives[0]["used_size"], 600 * 1024**3)
        
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT name, type, size FROM files WHERE drive_id = ?", (drives[0]["id"],))
        files = [dict(r) for r in cursor.fetchall()]
        conn.close()
        
        self.assertEqual(len(files), 2)
        doc_file = next(f for f in files if f["name"] == "doc.pdf")
        self.assertEqual(doc_file["type"], "Document")
        self.assertEqual(doc_file["size"], int(1.5 * 1024**2))
        
        dir_file = next(f for f in files if f["name"] == "My Folder")
        self.assertEqual(dir_file["type"], "Directory")
        self.assertEqual(dir_file["size"], 100 * 1024**2)

    def test_backup_and_restore_legacy_flat_csv(self):
        # 0. Clear DB first
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM files")
        cursor.execute("DELETE FROM drives")
        conn.commit()
        conn.close()

        # 1. Create a dummy legacy flat backup CSV
        import tempfile
        import csv
        
        fd, temp_path = tempfile.mkstemp(suffix=".csv")
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Drive Label", "Drive Path", "Drive Tag", "Drive Total Size", "Drive Used Size",
                    "Drive Free Size", "Drive Last Scanned", "Drive Health Status", "Drive Volume Serial",
                    "File Name", "File Path", "File Size", "File Type", "Modified Date", "Checksum"
                ])
                writer.writerow([
                    "Legacy Drive", "L:\\", "live", "4000", "3000",
                    "1000", "2026-07-14 12:00:00", "Healthy", "ABCD1234",
                    "legacy_file.txt", "legacy_file.txt", "500", "Document", "2026-07-14 12:00:00", "legacy_hash"
                ])

            # 2. Call import_raw_backup_csv
            count = database.import_raw_backup_csv(temp_path)
            self.assertEqual(count, 1)

            # 3. Verify DB contents
            drives = database.get_drives()
            self.assertEqual(len(drives), 1)
            self.assertEqual(drives[0]["label"], "Legacy Drive")
            self.assertEqual(drives[0]["path"], "L:\\")
            self.assertEqual(drives[0]["volume_serial"], "ABCD1234")
            
            conn = database.get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT name, type, size, checksum FROM files WHERE drive_id = ?", (drives[0]["id"],))
            files = [dict(r) for r in cursor.fetchall()]
            conn.close()
            
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0]["name"], "legacy_file.txt")
            self.assertEqual(files[0]["checksum"], "legacy_hash")

        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

if __name__ == "__main__":
    unittest.main()
