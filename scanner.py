import os
import re
import hashlib
import shutil
import subprocess
import datetime
import time
import threading

def get_fast_hash(file_path):
    try:
        size = os.path.getsize(file_path)
        name = os.path.basename(file_path)
        
        # 10 MB threshold
        THRESHOLD = 10 * 1024 * 1024
        hasher = hashlib.md5()
        
        if size < THRESHOLD:
            # Full file hash
            with open(file_path, 'rb') as f:
                for chunk in iter(lambda: f.read(65536), b''):
                    hasher.update(chunk)
        else:
            # Fast hash scheme (name + size + first 1MB + last 1MB)
            hasher.update(name.lower().encode('utf-8'))
            hasher.update(str(size).encode('utf-8'))
            
            with open(file_path, 'rb') as f:
                first_mb = f.read(1024 * 1024)
                hasher.update(first_mb)
                
                if size > 1024 * 1024:
                    f.seek(size - 1024 * 1024)
                    last_mb = f.read(1024 * 1024)
                    hasher.update(last_mb)
                    
        return hasher.hexdigest()
    except Exception as e:
        print(f"Error hashing {file_path}: {e}")
        return ""

def classify_extension(name):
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

def get_disk_space_info(path):
    try:
        # Extract the drive letter or network share root (e.g. C: or \\server\share)
        drive, tail = os.path.splitdrive(os.path.abspath(path))
        if drive:
            drive_root = drive + "\\" if not drive.endswith("\\") else drive
            total, used, free = shutil.disk_usage(drive_root)
            return total, used, free
        else:
            total, used, free = shutil.disk_usage(os.path.abspath(path))
            return total, used, free
    except Exception as e:
        print(f"Error getting disk space info for {path}: {e}")
        return 0, 0, 0

def get_drive_health_status(path):
    drive_letter = None
    if path.startswith("\\\\"):
        return "N/A"
    
    match = re.match(r"^([a-zA-Z]):", path)
    if match:
        drive_letter = match.group(1).upper()
        
    if not drive_letter:
        return "Unknown"
        
    try:
        # Find Partition DiskNumber
        cmd = f"powershell -Command \"Get-Partition | Where-Object DriveLetter -eq '{drive_letter}' | Select-Object -ExpandProperty DiskNumber\""
        res = subprocess.run(cmd, capture_output=True, text=True, shell=True)
        disk_number_str = res.stdout.strip()
        if not disk_number_str:
            return "Unknown"
            
        disk_number = disk_number_str.split('\n')[0].strip()
        # Find physical disk status
        cmd_health = f"powershell -Command \"Get-PhysicalDisk -DeviceId {disk_number} | Select-Object -ExpandProperty HealthStatus\""
        res_health = subprocess.run(cmd_health, capture_output=True, text=True, shell=True)
        health = res_health.stdout.strip()
        return health if health else "Healthy"
    except Exception:
        return "Healthy"

def get_folder_size(folder_path, cancel_event=None):
    total_size = 0
    try:
        for root, dirs, files in os.walk(folder_path):
            if cancel_event and cancel_event.is_set():
                return 0
            for f in files:
                if cancel_event and cancel_event.is_set():
                    return 0
                fp = os.path.join(root, f)
                try:
                    total_size += os.path.getsize(fp)
                except Exception:
                    pass
    except Exception:
        pass
    return total_size

def scan_directory(scan_path, progress_callback=None, cancel_event=None):
    """
    Scans only the top-level files and folders of the scan_path.
    Subfolders are recursively sized but not added as separate database items.
    """
    results = []
    
    if not os.path.exists(scan_path):
        return results

    try:
        items = os.listdir(scan_path)
    except Exception as e:
        print(f"Error listing directory {scan_path}: {e}")
        return results

    total_items = len(items)
    if total_items == 0:
        total_items = 1
        
    scanned_count = 0
    
    for item in items:
        if cancel_event and cancel_event.is_set():
            return []
            
        full_path = os.path.join(scan_path, item)
        
        try:
            stat = os.stat(full_path)
            mtime = stat.st_mtime
            mod_date = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
            
            if os.path.isdir(full_path):
                # Calculate size recursively
                size = get_folder_size(full_path, cancel_event)
                file_type = "Directory"
                # Generate a hash for folder duplicate checking based on name and size
                h = hashlib.md5()
                h.update(item.lower().encode('utf-8'))
                h.update(str(size).encode('utf-8'))
                checksum = h.hexdigest()
            else:
                # Regular file
                size = stat.st_size
                file_type = classify_extension(item)
                checksum = get_fast_hash(full_path)
                
            results.append({
                "name": item,
                "path": item,
                "size": size,
                "type": file_type,
                "modified_date": mod_date,
                "checksum": checksum
            })
        except Exception as e:
            print(f"Error scanning {full_path}: {e}")
            
        scanned_count += 1
        if progress_callback:
            progress_callback(scanned_count, total_items, item)
            
    return results


class BackgroundScheduler:
    """
    Simple scheduler class to execute tasks at configured daily times or intervals.
    """
    def __init__(self, check_interval_seconds=10):
        self.check_interval = check_interval_seconds
        self.tasks = {} # drive_id: { 'path': ..., 'interval_hours': ..., 'last_run': ... }
        self.running = False
        self.thread = None
        
    def add_task(self, drive_id, path, interval_hours):
        self.tasks[drive_id] = {
            "path": path,
            "interval_hours": interval_hours,
            "last_run": time.time()
        }
        
    def remove_task(self, drive_id):
        if drive_id in self.tasks:
            del self.tasks[drive_id]
            
    def start(self, scan_callback):
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, args=(scan_callback,), daemon=True)
        self.thread.start()
        
    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1.0)
            
    def _run_loop(self, scan_callback):
        while self.running:
            now = time.time()
            for drive_id, task in list(self.tasks.items()):
                interval_secs = task["interval_hours"] * 3600
                if now - task["last_run"] >= interval_secs:
                    # Trigger rescan
                    print(f"Scheduled auto-scan triggered for drive ID {drive_id} ({task['path']})")
                    scan_callback(drive_id)
                    task["last_run"] = now
            time.sleep(self.check_interval)
