// Global State
let fileTypeChartInstance = null;
let currentDrives = [];
window.appCategories = [];

// Helper: Safely call exposed Python methods
function callPython(method, ...args) {
    return new Promise((resolve, reject) => {
        if (window.pywebview && window.pywebview.api && window.pywebview.api[method]) {
            window.pywebview.api[method](...args)
                .then(resolve)
                .catch(reject);
        } else {
            console.warn(`Python method '${method}' not available yet.`);
            reject(`pywebview.api.${method} is not available.`);
        }
    });
}

// Toast Notification System
function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    
    let icon = 'ti-info-circle';
    if (type === 'success') icon = 'ti-circle-check';
    if (type === 'warning') icon = 'ti-alert-triangle';
    if (type === 'danger') icon = 'ti-circle-x-filled';
    
    toast.innerHTML = `<i class="ti ${icon}"></i><span>${message}</span>`;
    container.appendChild(toast);
    
    setTimeout(() => {
        toast.style.opacity = '0';
        setTimeout(() => toast.remove(), 300);
    }, 4000);
}

// Format bytes helper
function formatBytes(bytes, decimals = 2) {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const dm = decimals < 0 ? 0 : decimals;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
}

// Format drive name to remove last 4 characters (e.g., "(J:)")
function formatDriveName(name) {
    if (!name || name.length <= 4) return name;
    return name.slice(0, -4);
}

// Document Ready
document.addEventListener('DOMContentLoaded', () => {
    // Initial loading sequence
    window.addEventListener('pywebviewready', () => {
        console.log("pywebview API connected.");
        initApp();
    });

    setupNavigation();
});

// Setup Navigation items
function setupNavigation() {
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            document.querySelectorAll('.nav-item').forEach(i => i.classList.remove('active'));
            document.querySelectorAll('.tab-content').forEach(tc => tc.classList.remove('active'));
            
            item.classList.add('active');
            const tabId = item.getAttribute('data-tab');
            document.getElementById(tabId).classList.add('active');
            
            // Header updates
            const tabName = item.innerText.trim();
            document.getElementById('tab-title').innerText = tabName;
            
            let subtitle = 'Overall catalog stats and storage maps';
            if (tabId === 'explorer-tab') subtitle = 'Search, filter, and inspect files across cataloged storage';
            if (tabId === 'duplicates-tab') subtitle = 'Identify redundant files wasting physical disk storage';
            if (tabId === 'health-tab') subtitle = 'Inspect SMART diagnostics of local connected hardware drives';
            if (tabId === 'settings-tab') subtitle = 'Setup credentials.json, spreadsheet paths, and scheduled automated scanner';
            if (tabId === 'manage-tab') subtitle = 'Manage registered drive catalogs and remove data safely';
            document.getElementById('tab-subtitle').innerText = subtitle;

            // Load relevant data
            if (tabId === 'dashboard-tab') loadDashboardData();
            if (tabId === 'explorer-tab') {
                document.getElementById('header-scan-folder-btn').style.display = 'none';
                document.getElementById('explorer-search').value = '';
                document.getElementById('filter-drive').value = '';
                document.getElementById('filter-tag').value = '';
                document.getElementById('filter-type').value = '';
                document.getElementById('filter-min-size').value = '0';
                document.getElementById('filter-max-size').value = '';
                populateDrivesDropdown();
                loadExplorerData();
            } else {
                document.getElementById('header-scan-folder-btn').style.display = 'inline-flex';
            }
            if (tabId === 'duplicates-tab') loadDuplicatesData();
            if (tabId === 'health-tab') loadHealthData();
            if (tabId === 'settings-tab') loadSettingsData();
            if (tabId === 'manage-tab') loadManageData();
        });
    });
}

function initApp() {
    fetchCategories().then(() => {
        loadDashboardData();
        loadSettingsData();
        loadExplorerData();
        loadDuplicatesData();
        loadHealthData();
        loadManageData();
    });
}

// ----------------------------------------------------
// DASHBOARD VIEW
// ----------------------------------------------------
function loadDashboardData() {
    callPython('get_dashboard_data').then(data => {
        updateDashboardUI(data);
    }).catch(err => {
        console.error("Failed to load dashboard data:", err);
    });
}

function updateDashboardUI(data) {
    // Metrics
    document.getElementById('stat-total-drives').innerText = data.total_drives;
    document.getElementById('stat-total-capacity').innerText = formatBytes(data.total_capacity);
    document.getElementById('stat-used-space').innerText = formatBytes(data.total_used);
    document.getElementById('stat-free-space').innerText = formatBytes(data.total_free);

    // Save current drives for filters
    currentDrives = data.drives || [];
    document.getElementById('drive-count-subtitle').innerText = `${currentDrives.length} drives registered`;
    
    // Automatically populate the drive dropdown filters
    populateDrivesDropdown();

    // Render Drive Map Card Grid
    const grid = document.getElementById('drive-grid-container');
    grid.innerHTML = '';
    currentDrives.forEach(d => {
        const pct = d.total_size > 0 ? (d.used_size / d.total_size) * 100 : 0;
        
        const catObj = (window.appCategories || []).find(c => c.name === d.tag);
        const catColor = catObj ? catObj.color : 'var(--accent)';

        const driveCard = document.createElement('div');
        driveCard.className = `drive-card ${d.tag}`;
        driveCard.setAttribute('onclick', `viewDriveExplorer(${d.id})`);
        
        driveCard.innerHTML = `
            <div class="drive-card-header">
                <span class="drive-name" title="${d.path}">${formatDriveName(d.label)}</span>
                <span class="drive-tag-badge" style="background-color: ${catColor}33; color: ${catColor}; border: 1px solid ${catColor}55;">${d.tag}</span>
            </div>
            <div class="drive-progress-track">
                <div class="drive-progress-fill" style="width: ${pct}%; background-color: ${catColor};"></div>
            </div>
            <div class="drive-card-footer">
                <span>${formatBytes(d.free_size)} of ${formatBytes(d.total_size)} free</span>
                <div class="drive-actions" onclick="event.stopPropagation()">
                    <button class="drive-action-btn btn-cyan" title="Rescan Drive" onclick="triggerRescan(${d.id})">
                        <i class="ti ti-refresh"></i>
                    </button>
                </div>
            </div>
        `;
        grid.appendChild(driveCard);
    });

    // Render Category Bars
    const catContainer = document.getElementById('category-bars-container');
    catContainer.innerHTML = '';
    const categories = window.appCategories || [];
    
    categories.forEach(catObj => {
        const cat = catObj.name;
        const color = catObj.color;
        const stats = data.category_stats && data.category_stats[cat] ? data.category_stats[cat] : { total: 0, used: 0, free: 0 };
        
        let percent = stats.total > 0 ? (stats.used / stats.total) * 100 : 0;
        // Round to nearest 5% increment
        percent = Math.round(percent / 5) * 5;
        
        const freeText = stats.total > 0 
            ? `${formatBytes(stats.free)} / ${formatBytes(stats.total)}`
            : `0 B / 0 B`;
        
        const row = document.createElement('div');
        row.className = 'category-bar-row';
        row.innerHTML = `
            <span class="category-label" style="text-transform: capitalize;">${cat}</span>
            <div class="category-track">
                <div class="category-fill" style="width: ${percent}%; background-color: ${color}"></div>
            </div>
            <span class="category-value">${freeText}</span>
        `;
        catContainer.appendChild(row);
    });

}

function viewDriveExplorer(driveId) {
    const explorerTab = document.querySelector('[data-tab="explorer-tab"]');
    explorerTab.click();
    
    // Set drive selector in filter
    setTimeout(() => {
        const driveSelect = document.getElementById('filter-drive');
        driveSelect.value = driveId;
        triggerSearch();
    }, 100);
}

// ----------------------------------------------------
// FILE EXPLORER VIEW
// ----------------------------------------------------

function populateDrivesDropdown() {
    const select = document.getElementById('filter-drive');
    const currentValue = select.value;
    select.innerHTML = '<option value="">All Drives</option>';
    currentDrives.forEach(d => {
        select.innerHTML += `<option value="${d.id}">${formatDriveName(d.label)} (${d.tag})</option>`;
    });
    select.value = currentValue;
}

let searchTimeout = null;
function triggerSearch() {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => {
        loadExplorerData();
    }, 250);
}

function loadExplorerData() {
    const query = document.getElementById('explorer-search').value;
    const driveId = document.getElementById('filter-drive').value;
    const tag = document.getElementById('filter-tag').value;
    const type = document.getElementById('filter-type').value;
    const minSize = parseInt(document.getElementById('filter-min-size').value) || 0;
    // An empty value means no upper size limit.  Do not use a fixed "Any"
    // value here: mapped folders can legitimately be larger than that value.
    const maxSizeValue = document.getElementById('filter-max-size').value;
    const maxSize = maxSizeValue === '' ? null : parseInt(maxSizeValue, 10);

    callPython('search_files', query, driveId, tag, type, minSize, maxSize).then(files => {
        const tbody = document.getElementById('explorer-table-body');
        tbody.innerHTML = '';
        
        document.getElementById('explorer-results-count').innerText = `${files.length} items found`;

        files.forEach(f => {
            const tr = document.createElement('tr');
            
            // Build name column content with expand caret if folder has children
            let caretHTML = '';
            if (f.type === 'Directory' && f.has_children) {
                caretHTML = `<i class="ti ti-chevron-right expand-btn" style="margin-right: 4px; cursor: pointer; color: var(--text-muted);" onclick="toggleFolder(event, ${f.drive_id}, '${f.path}', this)"></i>`;
            } else {
                caretHTML = `<span style="display:inline-block; width: 14px;"></span>`;
            }

            let actionHTML = '';
            if (f.type === 'Directory') {
                actionHTML = `<button class="btn btn-secondary" style="padding: 2px 6px; font-size: 11px; margin-left: 8px;" onclick="event.stopPropagation(); triggerScanSubfolderPath('${f.drive_id}', '${f.path.replace(/\\/g, '\\\\').replace(/'/g, "\\'")}')" title="Scan subfolder"><i class="ti ti-folder-plus"></i></button>`;
            }

            tr.innerHTML = `
                <td title="${f.path}">
                    ${caretHTML}
                    <i class="ti ${f.type === 'Directory' ? 'ti-folder text-success' : 'ti-file-description'}" style="margin-right: 6px; font-size:16px;"></i>
                    ${f.name}
                    ${actionHTML}
                </td>
                <td>${formatDriveName(f.drive_label)}</td>
                <td>${f.type === 'Directory' ? '--' : formatBytes(f.size)}</td>
                <td><span class="drive-tag-badge ${f.drive_tag || 'other'}">${f.type}</span></td>
                <td>${f.modified_date}</td>
                <td title="${f.path}" style="font-family: monospace; font-size: 11px;">${f.path}</td>
            `;
            tbody.appendChild(tr);
        });
    });
}

async function toggleFolder(event, driveId, folderPath, caretElement) {
    event.stopPropagation();
    const row = caretElement.closest('tr');
    
    // Check if collapsed or expanded
    if (caretElement.classList.contains('ti-chevron-down')) {
        // Collapse: remove all sub-rows belonging to this parent path
        caretElement.classList.remove('ti-chevron-down');
        caretElement.classList.add('ti-chevron-right');
        
        let next = row.nextElementSibling;
        while (next && next.classList.contains('sub-row') && next.getAttribute('data-parent') === folderPath) {
            const toRemove = next;
            next = next.nextElementSibling;
            toRemove.remove();
        }
        return;
    }
    
    // Expand
    caretElement.classList.remove('ti-chevron-right');
    caretElement.classList.add('ti-chevron-down');
    
    try {
        const children = await callPython('get_folder_contents', driveId, folderPath);
        if (!children || children.length === 0) {
            showToast("No additional scanned sub-items found inside this folder.", "info");
            return;
        }
        
        let lastRow = row;
        children.forEach(c => {
            const tr = document.createElement('tr');
            tr.className = 'sub-row';
            tr.setAttribute('data-parent', folderPath);
            
            // Build name column with indent
            let caretHTML = '';
            if (c.type === 'Directory' && c.has_children) {
                caretHTML = `<i class="ti ti-chevron-right expand-btn" style="margin-right: 4px; cursor: pointer; color: var(--text-muted);" onclick="toggleFolder(event, ${c.drive_id}, '${c.path}', this)"></i>`;
            } else {
                caretHTML = `<span style="display:inline-block; width: 14px;"></span>`;
            }

            let actionHTML = '';
            if (c.type === 'Directory') {
                actionHTML = `<button class="btn btn-secondary" style="padding: 2px 6px; font-size: 11px; margin-left: 8px;" onclick="event.stopPropagation(); triggerScanSubfolderPath('${c.drive_id}', '${c.path.replace(/\\/g, '\\\\').replace(/'/g, "\\'")}')" title="Scan subfolder"><i class="ti ti-folder-plus"></i></button>`;
            }

            tr.innerHTML = `
                <td title="${c.path}" style="padding-left: 32px;">
                    ${caretHTML}
                    <i class="ti ${c.type === 'Directory' ? 'ti-folder text-success' : 'ti-file-description'}" style="margin-right: 6px; font-size:16px;"></i>
                    ${c.name}
                    ${actionHTML}
                </td>
                <td>${formatDriveName(c.drive_label)}</td>
                <td>${c.type === 'Directory' ? '--' : formatBytes(c.size)}</td>
                <td><span class="drive-tag-badge ${c.drive_tag || 'other'}">${c.type}</span></td>
                <td>${c.modified_date}</td>
                <td title="${c.path}" style="font-family: monospace; font-size: 11px;">${c.path}</td>
            `;
            
            lastRow.after(tr);
            lastRow = tr;
        });
    } catch (err) {
        console.error("Error toggling folder expansion:", err);
    }
}

// ----------------------------------------------------
// DUPLICATES FINDER VIEW
// ----------------------------------------------------
function loadDuplicatesData() {
    callPython('get_duplicates').then(data => {
        // Group metrics
        let groupCount = data.length;
        let totalWasted = 0;
        
        const container = document.getElementById('duplicates-list-container');
        container.innerHTML = '';
        
        data.forEach(group => {
            totalWasted += group.total_size - (group.total_size / group.copies);
            
            const card = document.createElement('div');
            card.className = 'dup-group-card';
            
            let copiesHTML = '';
            group.files.forEach(f => {
                copiesHTML += `
                    <div class="dup-copy-row">
                        <span class="dup-copy-path" title="${f.path}">
                            <i class="ti ti-server-cog"></i> [${formatDriveName(f.drive_label)}] <b>${f.path}</b>
                        </span>
                        <span class="last-sync-text">${f.modified_date}</span>
                    </div>
                `;
            });
            
            card.innerHTML = `
                <div class="dup-group-header">
                    <span class="dup-file-name"><i class="ti ti-file-alert"></i> ${group.name}</span>
                    <span class="dup-group-meta">${group.copies} copies · ${formatBytes(group.total_size / group.copies)} each (${formatBytes(group.total_size)} total)</span>
                </div>
                <div class="dup-copies-list">
                    ${copiesHTML}
                </div>
            `;
            container.appendChild(card);
        });
        
        document.getElementById('dup-count-badge').innerText = `${groupCount} groups`;
        document.getElementById('dup-wasted-badge').innerText = formatBytes(totalWasted);
        
        if (groupCount === 0) {
            container.innerHTML = '<div class="last-sync-text" style="text-align:center; padding: 3rem;">No duplicate files found across drives.</div>';
        }
    });
}

// ----------------------------------------------------
// SMART HEALTH DIAGNOSTICS
// ----------------------------------------------------
function loadHealthData() {
    const container = document.getElementById('health-grid-container');
    container.innerHTML = '<div class="last-sync-text" style="grid-column: 1/-1; text-align: center; padding: 2rem;">Loading disk health telemetry...</div>';
    
    callPython('get_health_status').then(disks => {
        container.innerHTML = '';
        disks.forEach(d => {
            const hStatus = (d.HealthStatus || 'Healthy').toLowerCase();
            const badgeClass = hStatus === 'healthy' || hStatus === 'ok' ? 'healthy' : hStatus === 'warning' ? 'warning' : 'danger';
            
            const card = document.createElement('div');
            card.className = 'health-card';
            card.innerHTML = `
                <div class="health-card-header">
                    <span class="drive-name">${d.FriendlyName || 'Unknown Disk'}</span>
                    <span class="health-status-badge ${badgeClass}">${d.HealthStatus || 'Healthy'}</span>
                </div>
                <div class="health-card-body">
                    <div class="health-prop">
                        <span class="health-label">Device Index</span>
                        <span class="health-val">${d.DeviceId}</span>
                    </div>
                    <div class="health-prop">
                        <span class="health-label">Partition Map</span>
                        <span class="health-val">${d.DriveLetter || 'System reserved'}</span>
                    </div>
                    <div class="health-prop">
                        <span class="health-label">Status Check</span>
                        <span class="health-val">${d.OperationalStatus || 'OK'}</span>
                    </div>
                    <div class="health-prop">
                        <span class="health-label">Failure Predicted</span>
                        <span class="health-val text-${d.PredictFailure ? 'danger':'success'}">${d.PredictFailure ? 'YES' : 'NO'}</span>
                    </div>
                </div>
            `;
            container.appendChild(card);
        });
        
        if (disks.length === 0) {
            container.innerHTML = '<div class="last-sync-text" style="grid-column: 1/-1; text-align:center; padding: 3rem;">No local physical drives found supporting SMART diagnostics.</div>';
        }
    });
}

// ----------------------------------------------------
// SETTINGS AND SYNC CONFIGS
// ----------------------------------------------------
function loadSettingsData() {
    callPython('get_settings').then(settings => {
        document.getElementById('setting-creds-path').value = settings.credentials_path || 'credentials.json';
        document.getElementById('setting-sheet-id').value = settings.spreadsheet_id || '';
        document.getElementById('setting-autosync').checked = settings.auto_sync || false;
        document.getElementById('setting-schedule-hours').value = settings.schedule_hours || '0';
    });
}

function saveSettings() {
    const credsPath = document.getElementById('setting-creds-path').value;
    const sheetId = document.getElementById('setting-sheet-id').value;
    const autoSync = document.getElementById('setting-autosync').checked;
    const scheduleHours = document.getElementById('setting-schedule-hours').value;
    
    callPython('save_settings', credsPath, sheetId, autoSync, scheduleHours).then(() => {
        showToast("Settings saved successfully.", "success");
    }).catch(err => {
        showToast("Failed to save settings: " + err, "danger");
    });
}

function browseCredentialsFile() {
    callPython('browse_file', 'JSON files (*.json);;All files (*.*)').then(path => {
        if (path) {
            document.getElementById('setting-creds-path').value = path;
        }
    });
}

function exportReport(format) {
    callPython('export_catalog_report', format).then(filePath => {
        if (filePath) {
            showToast(`Report exported to ${filePath}`, "success");
        }
    }).catch(err => {
        showToast("Failed to export report: " + err, "danger");
    });
}

// ----------------------------------------------------
// SCAN FOLDER / ACTIONS
// ----------------------------------------------------
function triggerScanFolder() {
    document.getElementById('scan-confirm-modal').classList.add('active');
}

function closeScanConfirmModal() {
    document.getElementById('scan-confirm-modal').classList.remove('active');
}

function proceedScanFolder() {
    document.getElementById('scan-confirm-modal').classList.remove('active');
    document.getElementById('add-drive-modal').classList.add('active');
}

function triggerScanSubfolder() {
    callPython('browse_directory').then(path => {
        if (!path) return;
        
        document.getElementById('scan-progress-modal').classList.add('active');
        
        callPython('start_scan_subfolder', path).then(res => {
            document.getElementById('scan-progress-modal').classList.remove('active');
            showToast(`Subfolder scan complete: ${res.files_count} items indexed.`, "success");
            if (res.backup_warning) showToast(res.backup_warning, "warning");
            initApp();
        }).catch(err => {
            document.getElementById('scan-progress-modal').classList.remove('active');
            showToast("Subfolder scan failed: " + err, "danger");
        });
    });
}

function triggerScanSubfolderPath(driveId, relPath) {
    document.getElementById('scan-progress-modal').classList.add('active');
    
    callPython('start_scan_subfolder_by_id', driveId, relPath).then(res => {
        document.getElementById('scan-progress-modal').classList.remove('active');
        showToast(`Subfolder scan complete: ${res.files_count} items indexed.`, "success");
        if (res.backup_warning) showToast(res.backup_warning, "warning");
        initApp();
    }).catch(err => {
        document.getElementById('scan-progress-modal').classList.remove('active');
        showToast("Subfolder scan failed: " + err, "danger");
    });
}

function closeAddDriveModal() {
    document.getElementById('add-drive-modal').classList.remove('active');
}

function browseFolder() {
    callPython('browse_directory').then(path => {
        if (path) {
            document.getElementById('add-drive-path').value = path;
        }
    });
}

function confirmAddDrive() {
    const path = document.getElementById('add-drive-path').value;
    const tag = document.getElementById('add-drive-tag').value;
    
    if (!path) {
        showToast("Please pick a folder path first.", "warning");
        return;
    }
    
    closeAddDriveModal();
    document.getElementById('scan-progress-modal').classList.add('active');
    
    callPython('start_scan', path, tag).then(res => {
        document.getElementById('scan-progress-modal').classList.remove('active');
        showToast(`Scan complete: ${res.files_count} items indexed on drive.`, "success");
        if (res.backup_warning) showToast(res.backup_warning, "warning");
        initApp();
    }).catch(err => {
        document.getElementById('scan-progress-modal').classList.remove('active');
        showToast("Scan failed or was cancelled: " + err, "danger");
    });
}

let pendingRescanDriveId = null;

function triggerRescan(driveId) {
    pendingRescanDriveId = driveId;
    document.getElementById('rescan-confirm-modal').classList.add('active');
}

function closeRescanConfirmModal() {
    pendingRescanDriveId = null;
    document.getElementById('rescan-confirm-modal').classList.remove('active');
}

document.getElementById('confirm-rescan-btn').addEventListener('click', () => {
    if (pendingRescanDriveId !== null) {
        document.getElementById('rescan-confirm-modal').classList.remove('active');
        document.getElementById('scan-progress-modal').classList.add('active');
        callPython('run_rescan', pendingRescanDriveId).then(res => {
            document.getElementById('scan-progress-modal').classList.remove('active');
            showToast(`Rescan complete. Indexed ${res.added_count} new/changed items.`, "success");
            if (res.backup_warning) showToast(res.backup_warning, "warning");
            initApp();
        }).catch(err => {
            document.getElementById('scan-progress-modal').classList.remove('active');
            showToast("Rescan failed: " + err, "danger");
        });
        pendingRescanDriveId = null;
    }
});

function confirmDeleteDrive(driveId, label) {
    if (confirm(`Are you absolutely sure you want to delete the drive "${label}" and all its scanned file records from the catalog?\nThis action cannot be undone.`)) {
        callPython('remove_drive', driveId).then(() => {
            showToast(`Drive "${label}" successfully deleted from catalog.`, "success");
            loadManageData();
        }).catch(err => {
            showToast("Failed to delete drive: " + err, "danger");
        });
    }
}

function loadManageData() {
    const tbody = document.getElementById('manage-table-body');
    tbody.innerHTML = '<tr><td colspan="7" class="last-sync-text" style="text-align:center; padding: 2rem;">Loading registered drive catalog list...</td></tr>';
    
    callPython('get_dashboard_data').then(data => {
        tbody.innerHTML = '';
        const drives = data.drives || [];
        
        drives.forEach(d => {
            const tr = document.createElement('tr');
                let optionsHtml = '';
                if (window.appCategories) {
                    window.appCategories.forEach(cat => {
                        optionsHtml += `<option value="${cat.name}" style="background: #111; color: white;" ${cat.name === d.tag ? 'selected' : ''}>${cat.name}</option>`;
                    });
                }
                
                tr.innerHTML = `
                    <td>${d.id}</td>
                    <td><b>${formatDriveName(d.label)}</b></td>
                    <td><code>${d.path}</code></td>
                    <td>
                        <select onchange="updateDriveTag(${d.id}, this.value)" style="padding: 4px; border-radius: 4px; background: var(--surface-glass); border: 1px solid var(--border-glass); color: white; text-transform: capitalize;">
                            ${optionsHtml}
                        </select>
                    </td>
                <td>${d.file_count || 0}</td>
                <td>${d.last_scanned || 'Never'}</td>
                <td>
                    <button class="btn btn-secondary btn-danger" style="padding: 6px 12px; background: rgba(225, 64, 55, 0.15); color: #e14037; border: 1px solid rgba(225, 64, 55, 0.3);" onclick="confirmDeleteDrive(${d.id}, '${d.label}')">
                        <i class="ti ti-trash"></i> Delete
                    </button>
                </td>
            `;
            tbody.appendChild(tr);
        });
        
        if (drives.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="last-sync-text" style="text-align:center; padding: 2rem;">No drives registered in database.</td></tr>';
        }
    }).catch(err => {
        tbody.innerHTML = `<tr><td colspan="7" class="last-sync-text text-danger" style="text-align:center; padding: 2rem;">Failed to load drives: ${err}</td></tr>`;
    });
}

function updateDriveTag(driveId, tag) {
    callPython('update_drive_tag', driveId, tag).then(success => {
        if (success) {
            showToast("Drive tag updated successfully.", "success");
            loadDashboardData();
        } else {
            showToast("Failed to update drive tag.", "error");
        }
    });
}


function openBackupsFolder() {
    callPython('open_backups_folder').then(success => {
        if (success) {
            showToast("Opened AppData backups directory.", "success");
        } else {
            showToast("Failed to open backups folder.", "danger");
        }
    });
}

function restoreBackupCsv() {
    showToast("Select a CSV catalog backup file to restore...", "info");
    callPython('import_raw_backup_dialog').then(res => {
        if (res && res.success) {
            showToast(`Catalog successfully restored from backup! Registered ${res.count} drives.`, "success");
            if (res.backup_warning) showToast(res.backup_warning, "warning");
            initApp();
        } else if (res && res.msg) {
            showToast(res.msg, "warning");
        }
    }).catch(err => {
        showToast("Restore failed: " + err, "danger");
    });
}

function cancelScan() {
    callPython('cancel_scan').then(() => {
        showToast("Cancelling scanning thread...", "info");
    });
}

function triggerGoogleSync() {
    showToast("Initiating Google Sheets synchronization in background...", "info");
    document.getElementById('system-status').innerText = 'Syncing...';
    
    callPython('trigger_sync').then(res => {
        showToast("Google Sheets sync completed successfully!", "success");
        document.getElementById('system-status').innerText = 'System Live';
        document.getElementById('last-sync-time').innerText = 'Last synced: Just now';
    }).catch(err => {
        showToast("Sheets Sync Failed: " + err, "danger");
        document.getElementById('system-status').innerText = 'Sync Failed';
    });
}

// ----------------------------------------------------
// EVALUATED FROM PYTHON BACKEND
// ----------------------------------------------------
function updateScanProgress(current, total, file) {
    const fill = document.getElementById('scan-progress-fill');
    const percentage = document.getElementById('scan-progress-percentage');
    const count = document.getElementById('scan-progress-count');
    const currentText = document.getElementById('scan-current-file');
    
    const pct = total > 0 ? (current / total) * 100 : 0;
    
    fill.style.width = `${pct}%`;
    percentage.innerText = `${pct.toFixed(0)}%`;
    count.innerText = `${current}/${total} files`;
    currentText.innerText = file;
}

// ----------------------------------------------------
// MOCK DATA FALLBACK FOR BROWSER PREVIEWS
// ----------------------------------------------------
function initMockData() {
    const mockDashboard = {
        total_drives: 4,
        total_capacity: 7.5 * 1024**4,
        total_used: 5.66 * 1024**4,
        total_free: 1.84 * 1024**4,
        drives: [
            { id: 1, label: '013_LIVE', tag: 'live', total_size: 3.63*1024**4, used_size: 2.26*1024**4, free_size: 1.37*1024**4, path: 'E:\\', health_status: 'Healthy' },
            { id: 2, label: '007_Arc', tag: 'archive', total_size: 11*1024**4, used_size: 9.67*1024**4, free_size: 1.33*1024**4, path: 'F:\\', health_status: 'Healthy' },
            { id: 3, label: '016_Backup My_Book', tag: 'backup', total_size: 11*1024**4, used_size: 9.37*1024**4, free_size: 1.63*1024**4, path: 'G:\\', health_status: 'Healthy' },
            { id: 4, label: '014_1_MIR', tag: 'mirror', total_size: 4*1024**4, used_size: 3.31*1024**4, free_size: 0.69*1024**4, path: 'H:\\', health_status: 'Healthy' }
        ],
        category_sizes: {
            live: 2.26 * 1024**4,
            archive: 9.67 * 1024**4,
            backup: 9.37 * 1024**4,
            mirror: 3.31 * 1024**4,
            other: 120 * 1024**3
        },
        file_type_sizes: [
            { type: 'Video', total_size: 3.8 * 1024**4, count: 48 },
            { type: 'Audio', total_size: 420 * 1024**3, count: 212 },
            { type: 'Document', total_size: 120 * 1024**3, count: 410 },
            { type: 'Image', total_size: 80 * 1024**3, count: 184 },
            { type: 'Archive', total_size: 940 * 1024**3, count: 12 },
            { type: 'Other', total_size: 50 * 1024**3, count: 70 }
        ]
    };
    updateDashboardUI(mockDashboard);
}

function openSyncInfoModal() {
    document.getElementById('sync-info-modal').classList.add('active');
}

function closeSyncInfoModal() {
    document.getElementById('sync-info-modal').classList.remove('active');
}

function openExternalUrl(url) {
    callPython('open_url', url);
}

function pullSyncFromSheets() {
    showToast("Connecting to Google Sheets and downloading catalog...", "info");
    callPython('pull_sync_from_sheets').then(res => {
        if (res && res.success) {
            showToast(`Synchronized database from online sheet successfully. Updated ${res.count} drives.`, "success");
            if (res.backup_warning) showToast(res.backup_warning, "warning");
            initApp();
        }
    }).catch(err => {
        showToast(`Failed to pull from Google Sheets: ${err}`, "error");
    });
}

function importCsvCatalog() {
    showToast("Select a formatted CSV catalog file to import...", "info");
    callPython('import_csv_catalog_dialog').then(res => {
        if (res && res.success) {
            showToast(`Imported catalog successfully! Loaded ${res.count} drives.`, "success");
            if (res.backup_warning) showToast(res.backup_warning, "warning");
            initApp();
        } else if (res && res.msg) {
            showToast(res.msg, "warning");
        }
    }).catch(err => {
        showToast(`Import CSV failed: ${err}`, "error");
    });
}

// ----------------------------------------------------
// CATEGORY MANAGEMENT
// ----------------------------------------------------
function fetchCategories() {
    return callPython('get_categories').then(cats => {
        window.appCategories = cats;
        updateCategorySelects();
        renderManageCategories();
    });
}

function updateCategorySelects() {
    const selects = ['filter-tag', 'add-drive-tag', 'manage-drive-tag-filter'];
    selects.forEach(id => {
        const select = document.getElementById(id);
        if (!select) return;
        const currentVal = select.value;
        select.innerHTML = id === 'add-drive-tag' ? '' : '<option value="" style="background: #111; color: white;">All Tags</option>';
        window.appCategories.forEach(cat => {
            select.innerHTML += `<option value="${cat.name}" style="background: #111; color: white;">${cat.name}</option>`;
        });
        select.value = currentVal;
    });
}

function renderManageCategories() {
    const list = document.getElementById('manage-categories-list');
    if (!list) return;
    list.innerHTML = '';
    window.appCategories.forEach(cat => {
        const div = document.createElement('div');
        div.style.display = 'flex';
        div.style.alignItems = 'center';
        div.style.background = 'var(--surface-glass)';
        div.style.border = `1px solid ${cat.color}`;
        div.style.borderRadius = '4px';
        div.style.padding = '4px 8px';
        div.style.gap = '8px';
        
        div.innerHTML = `
            <div style="width: 12px; height: 12px; border-radius: 50%; background-color: ${cat.color};"></div>
            <span style="text-transform: capitalize;">${cat.name}</span>
            ${cat.name !== 'other' ? `<i class="ti ti-x" style="cursor: pointer; color: var(--text-muted);" onclick="deleteCategory('${cat.name}')"></i>` : ''}
        `;
        list.appendChild(div);
    });
}

function addCategory() {
    const nameInput = document.getElementById('new-category-name');
    const colorInput = document.getElementById('new-category-color');
    const name = nameInput.value.trim();
    const color = colorInput.value;
    
    if (!name) {
        showToast("Category name cannot be empty.", "warning");
        return;
    }
    
    callPython('add_category', name, color).then(success => {
        if (success) {
            nameInput.value = '';
            fetchCategories().then(() => {
                loadDashboardData();
                showToast("Category added successfully.", "success");
            });
        } else {
            showToast("Category already exists or error occurred.", "error");
        }
    });
}

function deleteCategory(name) {
    if (confirm(`Are you sure you want to delete the category '${name}'? All drives with this tag will be moved to 'other'.`)) {
        callPython('delete_category', name).then(success => {
            if (success) {
                fetchCategories().then(() => {
                    loadDashboardData();
                    loadManageData();
                    showToast("Category deleted.", "success");
                });
            } else {
                showToast("Could not delete category.", "error");
            }
        });
    }
}

// ----------------------------------------------------
// MANAGE CATALOG FILTER
// ----------------------------------------------------
function filterManageDrives() {
    const query = document.getElementById('manage-drive-search').value.toLowerCase();
    const tag = document.getElementById('manage-drive-tag-filter').value;
    
    const tbody = document.getElementById('manage-table-body');
    if (!tbody) return;
    const rows = tbody.querySelectorAll('tr');
    
    rows.forEach(row => {
        const label = row.cells[1].innerText.toLowerCase();
        const path = row.cells[2].innerText.toLowerCase();
        
        const selectEl = row.cells[3].querySelector('select');
        const rowTag = selectEl ? selectEl.value : row.cells[3].innerText.trim();
        
        const matchesQuery = label.includes(query) || path.includes(query);
        const matchesTag = tag === "" || rowTag === tag;
        
        if (matchesQuery && matchesTag) {
            row.style.display = '';
        } else {
            row.style.display = 'none';
        }
    });
}
