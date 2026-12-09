import json
import logging
import re
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from config import config
from src.services.todo_manager import UnifiedTodoManager

logger = logging.getLogger(__name__)

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Argus // Mission Control & Tasks</title>
  <style>
    :root {
      --bg: #090a0f;
      --bg-surface: #11141c;
      --bg-card: rgba(17, 20, 28, 0.75);
      --bg-card-hover: rgba(24, 29, 41, 0.95);
      --border: rgba(255, 255, 255, 0.08);
      --border-hover: rgba(255, 255, 255, 0.16);
      --text: #f3f4f6;
      --text-secondary: #9ca3af;
      --text-muted: #6b7280;
      --accent: #38bdf8;
      --accent-glow: rgba(56, 189, 248, 0.12);
      --p0: #f87171;
      --p0-bg: rgba(248, 113, 113, 0.12);
      --p0-border: rgba(248, 113, 113, 0.25);
      --p1: #fbbf24;
      --p1-bg: rgba(251, 191, 36, 0.12);
      --p1-border: rgba(251, 191, 36, 0.25);
      --p2: #60a5fa;
      --p2-bg: rgba(96, 165, 250, 0.12);
      --p2-border: rgba(96, 165, 250, 0.25);
      --done: #34d399;
      --done-bg: rgba(52, 211, 153, 0.12);
      --done-border: rgba(52, 211, 153, 0.25);
      --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background-color: var(--bg);
      color: var(--text);
      font-family: var(--font-sans);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }

    /* Top Navigation Header */
    header {
      background: rgba(9, 10, 15, 0.85);
      backdrop-filter: blur(16px);
      -webkit-backdrop-filter: blur(16px);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 50;
      padding: 12px 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .brand-mark {
      width: 26px;
      height: 26px;
      border-radius: 6px;
      background: linear-gradient(135deg, #38bdf8, #818cf8);
      color: #090a0f;
      font-weight: 800;
      font-size: 13px;
      display: flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 0 12px rgba(56, 189, 248, 0.35);
    }
    .brand-title {
      font-weight: 600;
      font-size: 14px;
      letter-spacing: -0.2px;
      color: var(--text);
    }
    .brand-subtitle {
      font-size: 12px;
      color: var(--text-muted);
      font-weight: 400;
      margin-left: 4px;
    }
    .header-status {
      display: flex;
      align-items: center;
      gap: 16px;
    }
    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 3px 10px;
      border-radius: 20px;
      background: rgba(52, 211, 153, 0.1);
      border: 1px solid rgba(52, 211, 153, 0.25);
      color: var(--done);
      font-size: 11px;
      font-weight: 500;
    }
    .status-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--done);
      box-shadow: 0 0 6px var(--done);
      animation: pulse 2s infinite;
    }
    @keyframes pulse {
      0% { opacity: 0.5; }
      50% { opacity: 1; }
      100% { opacity: 0.5; }
    }
    .header-clock {
      font-family: var(--font-mono);
      font-size: 11px;
      color: var(--text-muted);
    }

    /* Main Container */
    main {
      flex: 1;
      max-width: 1180px;
      width: 100%;
      margin: 0 auto;
      padding: 24px;
    }

    /* Metric Cards */
    .metrics-row {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 14px;
      margin-bottom: 24px;
    }
    .metric-card {
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 18px;
      backdrop-filter: blur(10px);
      transition: border-color 0.2s, transform 0.2s;
    }
    .metric-card:hover {
      border-color: var(--border-hover);
      transform: translateY(-1px);
    }
    .metric-card.clickable {
      cursor: pointer;
    }
    .metric-card.clickable:hover {
      border-color: rgba(52, 211, 153, 0.4);
      background: rgba(52, 211, 153, 0.05);
    }
    .metric-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 12px;
      color: var(--text-secondary);
      font-weight: 500;
    }
    .metric-pill {
      font-size: 10px;
      font-family: var(--font-mono);
      font-weight: 600;
      padding: 1px 6px;
      border-radius: 4px;
    }
    .metric-pill.p0 { color: var(--p0); background: var(--p0-bg); border: 1px solid var(--p0-border); }
    .metric-pill.p1 { color: var(--p1); background: var(--p1-bg); border: 1px solid var(--p1-border); }
    .metric-pill.p2 { color: var(--p2); background: var(--p2-bg); border: 1px solid var(--p2-border); }
    .metric-pill.done { color: var(--done); background: var(--done-bg); border: 1px solid var(--done-border); }
    .metric-value {
      font-size: 26px;
      font-weight: 700;
      color: var(--text);
      letter-spacing: -0.5px;
      margin-top: 8px;
      font-family: var(--font-mono);
    }
    .metric-sub {
      font-size: 11px;
      color: var(--text-muted);
      margin-top: 2px;
    }

    /* Controls Bar & Segmented Filters */
    .controls-bar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 20px;
      flex-wrap: wrap;
    }
    .filters-segmented {
      display: inline-flex;
      background: rgba(255, 255, 255, 0.04);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 3px;
      gap: 2px;
    }
    .filter-tab {
      background: transparent;
      border: none;
      color: var(--text-secondary);
      font-size: 12px;
      font-weight: 500;
      padding: 5px 12px;
      border-radius: 6px;
      cursor: pointer;
      transition: all 0.15s ease;
      font-family: var(--font-sans);
    }
    .filter-tab:hover {
      color: var(--text);
    }
    .filter-tab.active {
      background: rgba(255, 255, 255, 0.1);
      color: var(--text);
      font-weight: 600;
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.2);
    }
    .actions-group {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .search-wrapper {
      position: relative;
      display: flex;
      align-items: center;
    }
    .search-icon {
      position: absolute;
      left: 10px;
      width: 14px;
      height: 14px;
      color: var(--text-muted);
      pointer-events: none;
    }
    .search-input {
      background: rgba(0, 0, 0, 0.3);
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--text);
      font-size: 12px;
      font-family: var(--font-sans);
      padding: 6px 12px 6px 32px;
      outline: none;
      width: 220px;
      transition: border-color 0.15s, box-shadow 0.15s;
    }
    .search-input:focus {
      border-color: var(--accent);
      box-shadow: 0 0 0 3px var(--accent-glow);
    }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      font-size: 12px;
      font-weight: 500;
      font-family: var(--font-sans);
      padding: 6px 13px;
      border-radius: 7px;
      cursor: pointer;
      border: none;
      transition: all 0.15s;
    }
    .btn-secondary {
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid var(--border);
      color: var(--text-secondary);
    }
    .btn-secondary:hover {
      background: rgba(255, 255, 255, 0.09);
      color: var(--text);
      border-color: var(--border-hover);
    }
    .btn-primary {
      background: #0284c7;
      color: #ffffff;
      font-weight: 600;
    }
    .btn-primary:hover {
      background: #0369a1;
    }

    /* Tasks Stream & Cards */
    .tasks-stream {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .tier-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin: 22px 0 8px 0;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
    }
    .tier-title {
      font-size: 12px;
      font-weight: 600;
      color: var(--text-secondary);
      text-transform: uppercase;
      letter-spacing: 0.5px;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .tier-badge {
      font-size: 10px;
      font-family: var(--font-mono);
      font-weight: 600;
      padding: 1px 6px;
      border-radius: 4px;
    }
    .tier-badge.p0 { color: var(--p0); background: var(--p0-bg); border: 1px solid var(--p0-border); }
    .tier-badge.p1 { color: var(--p1); background: var(--p1-bg); border: 1px solid var(--p1-border); }
    .tier-badge.p2 { color: var(--p2); background: var(--p2-bg); border: 1px solid var(--p2-border); }
    .task-card {
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 12px 16px;
      display: flex;
      align-items: flex-start;
      gap: 12px;
      transition: all 0.15s ease;
    }
    .task-card:hover {
      background: var(--bg-card-hover);
      border-color: var(--border-hover);
    }
    .task-card.completed {
      opacity: 0.5;
    }
    .task-card.completed .task-title {
      text-decoration: line-through;
      color: var(--text-muted);
    }
    .check-btn {
      width: 18px;
      height: 18px;
      border-radius: 50%;
      border: 1.5px solid rgba(255, 255, 255, 0.25);
      background: transparent;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      color: transparent;
      margin-top: 2px;
      flex-shrink: 0;
      transition: all 0.15s;
    }
    .check-btn:hover {
      border-color: var(--accent);
      color: var(--accent);
      background: var(--accent-glow);
    }
    .check-btn svg {
      width: 10px;
      height: 10px;
      stroke-width: 2.5;
    }
    .task-card.completed .check-btn, .check-btn.completed {
      border-color: var(--done);
      background: var(--done-bg);
      color: var(--done);
    }
    .task-card.completed .check-btn:hover, .check-btn.completed:hover {
      border-color: var(--p0);
      background: var(--p0-bg);
      color: var(--p0);
    }
    .task-content {
      flex: 1;
      display: flex;
      flex-direction: column;
      gap: 3px;
      min-width: 0;
    }
    .task-meta-row {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 11px;
    }
    .source-badge {
      font-family: var(--font-mono);
      font-size: 9px;
      font-weight: 600;
      letter-spacing: 0.5px;
      padding: 1px 6px;
      border-radius: 4px;
      background: rgba(255, 255, 255, 0.05);
      color: var(--text-muted);
      border: 1px solid rgba(255, 255, 255, 0.08);
      text-transform: uppercase;
    }
    .context-label {
      color: var(--text-secondary);
      font-size: 11px;
      font-weight: 500;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .task-title {
      font-size: 13px;
      font-weight: 500;
      color: var(--text);
      line-height: 1.4;
    }
    .task-due-row {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 11px;
      color: var(--text-secondary);
      margin-top: 1px;
    }
    .due-time {
      font-family: var(--font-mono);
      font-size: 11px;
      color: var(--text-muted);
    }
    .countdown-tag {
      font-family: var(--font-mono);
      font-size: 10px;
      font-weight: 600;
      padding: 1px 6px;
      border-radius: 4px;
    }
    .countdown-tag.critical {
      color: var(--p0);
      background: var(--p0-bg);
      border: 1px solid var(--p0-border);
    }
    .countdown-tag.warning {
      color: var(--p1);
      background: var(--p1-bg);
      border: 1px solid var(--p1-border);
    }
    .countdown-tag.normal {
      color: var(--p2);
      background: var(--p2-bg);
      border: 1px solid var(--p2-border);
    }
    .task-notes {
      font-size: 11px;
      color: var(--text-secondary);
      background: rgba(0, 0, 0, 0.25);
      border: 1px solid rgba(255, 255, 255, 0.05);
      border-radius: 6px;
      padding: 6px 10px;
      margin-top: 6px;
      line-height: 1.4;
      white-space: pre-line;
      max-height: 80px;
      overflow-y: auto;
    }
    .task-link-btn {
      color: var(--text-muted);
      border: 1px solid var(--border);
      border-radius: 5px;
      padding: 3px 8px;
      font-size: 11px;
      font-weight: 500;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      transition: all 0.15s;
      flex-shrink: 0;
      align-self: center;
    }
    .task-link-btn:hover {
      color: var(--accent);
      border-color: var(--accent);
      background: var(--accent-glow);
    }

    /* Empty State */
    .empty-state {
      text-align: center;
      padding: 48px 20px;
      color: var(--text-muted);
      border: 1px dashed var(--border);
      border-radius: 10px;
    }
    .empty-title {
      font-size: 14px;
      font-weight: 600;
      color: var(--text-secondary);
      margin-bottom: 4px;
    }
    .empty-sub {
      font-size: 12px;
      color: var(--text-muted);
    }

    /* Dialog Modal */
    dialog {
      background: rgba(15, 18, 26, 0.98);
      backdrop-filter: blur(24px);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: 0 20px 48px rgba(0, 0, 0, 0.7);
      color: var(--text);
      max-width: 480px;
      width: 90%;
      margin: auto;
      padding: 0;
      outline: none;
    }
    dialog::backdrop {
      background: rgba(0, 0, 0, 0.65);
      backdrop-filter: blur(4px);
    }
    .modal-header {
      padding: 14px 18px;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 13px;
      font-weight: 600;
    }
    .modal-close {
      background: transparent;
      border: none;
      color: var(--text-muted);
      cursor: pointer;
      font-size: 18px;
      line-height: 1;
    }
    .modal-close:hover {
      color: var(--text);
    }
    .modal-body {
      padding: 18px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .form-group {
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    .form-label {
      font-size: 11px;
      font-weight: 500;
      color: var(--text-secondary);
    }
    .form-input, .form-select, .form-textarea {
      background: rgba(0, 0, 0, 0.3);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 7px 11px;
      color: var(--text);
      font-family: var(--font-sans);
      font-size: 12px;
      outline: none;
      transition: border-color 0.15s, box-shadow 0.15s;
    }
    .form-input:focus, .form-select:focus, .form-textarea:focus {
      border-color: var(--accent);
      box-shadow: 0 0 0 3px var(--accent-glow);
    }
    .modal-footer {
      padding: 12px 18px;
      border-top: 1px solid var(--border);
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }

    /* Toast */
    #toast {
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(17, 20, 28, 0.95);
      border: 1px solid var(--border);
      backdrop-filter: blur(12px);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5);
      padding: 7px 16px;
      border-radius: 24px;
      font-size: 12px;
      font-weight: 500;
      color: var(--text);
      display: none;
      align-items: center;
      gap: 8px;
      z-index: 100;
    }

    @media (max-width: 860px) {
      .metrics-row { grid-template-columns: repeat(2, 1fr); }
      .controls-bar { flex-direction: column; align-items: stretch; }
      .search-input { width: 100%; }
    }
  </style>
</head>
<body>

  <!-- Top Navigation Header -->
  <header>
    <div class="brand">
      <div class="brand-mark">A</div>
      <div>
        <span class="brand-title">Argus</span>
        <span class="brand-subtitle">// Mission Control</span>
      </div>
    </div>
    <div class="header-status">
      <div class="status-badge">
        <div class="status-dot"></div>
        <span>Operational</span>
      </div>
      <div class="header-clock" id="live-clock">--:--:--</div>
    </div>
  </header>

  <!-- Main Container -->
  <main>
    <!-- Metric Cards -->
    <div class="metrics-row">
      <div class="metric-card">
        <div class="metric-header">
          <span>Critical</span>
          <span class="metric-pill p0">P0</span>
        </div>
        <div class="metric-value" id="stat-p0">0</div>
        <div class="metric-sub">Due in &lt; 24 hours</div>
      </div>
      <div class="metric-card">
        <div class="metric-header">
          <span>High Priority</span>
          <span class="metric-pill p1">P1</span>
        </div>
        <div class="metric-value" id="stat-p1">0</div>
        <div class="metric-sub">Due in 48–72 hours</div>
      </div>
      <div class="metric-card">
        <div class="metric-header">
          <span>Upcoming</span>
          <span class="metric-pill p2">P2</span>
        </div>
        <div class="metric-value" id="stat-p2">0</div>
        <div class="metric-sub">Readings & milestones</div>
      </div>
      <div class="metric-card clickable" id="card-done-metric" title="Click to view &amp; undo completed tasks">
        <div class="metric-header">
          <span>Resolved</span>
          <span class="metric-pill done">Done</span>
        </div>
        <div class="metric-value" id="stat-done">0</div>
        <div class="metric-sub">Click to view &amp; undo</div>
      </div>
    </div>

    <!-- Controls Bar -->
    <div class="controls-bar">
      <div class="filters-segmented">
        <button class="filter-tab active" data-source="ALL">All Active</button>
        <button class="filter-tab" data-source="COURSEWORKS">CourseWorks</button>
        <button class="filter-tab" data-source="GMAIL">Gmail</button>
        <button class="filter-tab" data-source="MANUAL">Personal</button>
        <button class="filter-tab" data-source="COMPLETED">Completed</button>
      </div>

      <div class="actions-group">
        <div class="search-wrapper">
          <svg class="search-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2">
            <circle cx="7" cy="7" r="5" stroke-linecap="round"/>
            <path d="M11 11L14.5 14.5" stroke-linecap="round"/>
          </svg>
          <input type="text" id="search-input" class="search-input" placeholder="Search tasks or course..." />
        </div>
        <button class="btn btn-secondary" id="btn-sync" title="Sync from CourseWorks and Google Workspace">
          <span>Sync All</span>
        </button>
        <button class="btn btn-secondary" id="btn-clean-news" title="Mark newsletters as read">
          <span>Clean Newsletters</span>
        </button>
        <button class="btn btn-primary" id="btn-add-modal">
          <span>+ New Task</span>
        </button>
      </div>
    </div>

    <!-- Tasks Stream -->
    <div id="tasks-container" class="tasks-stream">
      <div class="empty-state">
        <div class="empty-title">Loading active items...</div>
      </div>
    </div>

    <!-- Argus Control Plane: Health Watchdog, Cron Triggers, Qdrant Inspector, Telemetry & Rules -->
    <section style="margin-top:32px; display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:16px;">
      <!-- 1. Health Watchdog & Cron Triggers -->
      <div class="metric-card" style="padding:18px;">
        <div class="metric-header" style="margin-bottom:12px;">
          <span style="font-weight:600; color:var(--text);">🛡️ Health &amp; Credential Watchdog</span>
          <button class="btn btn-secondary" id="btn-refresh-health" style="padding:4px 10px; font-size:11px;">Refresh</button>
        </div>
        <div id="health-list" style="display:flex; flex-direction:column; gap:8px; font-size:12px; color:var(--text-secondary);">Checking services...</div>
        <div style="margin-top:14px; padding-top:12px; border-top:1px solid var(--border); display:flex; flex-wrap:wrap; gap:8px;">
          <button class="btn btn-secondary cron-trigger" data-job="courseworks_sync" style="font-size:11px; padding:5px 10px;">Sync CourseWorks</button>
          <button class="btn btn-secondary cron-trigger" data-job="recruiting_sync" style="font-size:11px; padding:5px 10px;">Sync Recruiting Gmail</button>
          <button class="btn btn-secondary cron-trigger" data-job="study_blocks" style="font-size:11px; padding:5px 10px;">Propose Study Blocks</button>
          <button class="btn btn-secondary cron-trigger" data-job="reindex_qdrant" style="font-size:11px; padding:5px 10px;">Re-Index Qdrant</button>
        </div>
      </div>

      <!-- 2. Telemetry & Langfuse Feedback -->
      <div class="metric-card" style="padding:18px;">
        <div class="metric-header" style="margin-bottom:12px;">
          <span style="font-weight:600; color:var(--text);">📊 LLM Telemetry &amp; Feedback</span>
          <a href="http://localhost:3100" target="_blank" style="font-size:11px; color:var(--accent); text-decoration:none;">Open Langfuse ↗</a>
        </div>
        <div id="telemetry-box" style="font-size:12px; color:var(--text-secondary); line-height:1.6;">Loading telemetry...</div>
      </div>

      <!-- 3. Qdrant Document Inspector -->
      <div class="metric-card" style="padding:18px;">
        <div class="metric-header" style="margin-bottom:10px;">
          <span style="font-weight:600; color:var(--text);">🧠 Qdrant Course Index</span>
          <span id="qdrant-total-pill" class="metric-pill p2">0 files</span>
        </div>
        <input type="text" id="qdrant-filter" class="form-input" placeholder="Filter courses or PDFs..." style="margin-bottom:10px; font-size:12px; padding:6px 10px;" />
        <div id="qdrant-docs-list" style="max-height:190px; overflow-y:auto; font-size:12px; color:var(--text-secondary); display:flex; flex-direction:column; gap:6px;">Loading indexed files...</div>
      </div>

      <!-- 4. Operational Rules & Memory Editor -->
      <div class="metric-card" style="padding:18px;">
        <div class="metric-header" style="margin-bottom:10px;">
          <span style="font-weight:600; color:var(--text);">⚙️ Operational Rules (LEARNINGS)</span>
        </div>
        <div style="display:flex; gap:8px; margin-bottom:10px;">
          <input type="text" id="new-rule-input" class="form-input" placeholder="Teach Argus a new rule..." style="font-size:12px; padding:6px 10px;" />
          <button class="btn btn-primary" id="btn-add-rule" style="font-size:11px; padding:6px 12px; white-space:nowrap;">+ Add</button>
        </div>
        <div id="rules-list" style="max-height:170px; overflow-y:auto; font-size:12px; color:var(--text-secondary); display:flex; flex-direction:column; gap:6px;">Loading rules...</div>
      </div>
    </section>
  </main>

  <!-- Add Task Modal -->
  <dialog id="add-task-dialog">
    <div class="modal-header">
      <span>New Task</span>
      <button class="modal-close" id="modal-close-x">&times;</button>
    </div>
    <form id="add-task-form">
      <div class="modal-body">
        <div class="form-group">
          <label class="form-label" for="task-title">Task Title</label>
          <input class="form-input" type="text" id="task-title" required placeholder="e.g. Prepare presentation for Lab 2" />
        </div>
        <div class="form-group">
          <label class="form-label" for="task-context">Category / Context</label>
          <input class="form-input" type="text" id="task-context" placeholder="e.g. Personal, Subscriptions, Lab 2" />
        </div>
        <div class="form-group">
          <label class="form-label" for="task-due">Due Date & Time</label>
          <input class="form-input" type="datetime-local" id="task-due" />
        </div>
        <div class="form-group">
          <label class="form-label" for="task-priority">Priority Tier</label>
          <select class="form-select" id="task-priority">
            <option value="P0_CRITICAL">P0 Critical (&lt; 24h deadline)</option>
            <option value="P1_HIGH" selected>P1 High (48–72h / Deliverable)</option>
            <option value="P2_MEDIUM">P2 Upcoming (Within 7 days)</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label" for="task-notes">Notes</label>
          <textarea class="form-textarea" id="task-notes" rows="3" placeholder="Optional details or reference link..."></textarea>
        </div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" id="modal-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">Create Task</button>
      </div>
    </form>
  </dialog>

  <!-- Toast Notification -->
  <div id="toast">
    <span id="toast-msg">Action completed</span>
  </div>

  <script>
    let allTodos = [];
    let completedTodos = [];
    let currentSourceFilter = "ALL";
    let searchQuery = "";

    function updateClock() {
      const now = new Date();
      document.getElementById("live-clock").textContent = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }
    setInterval(updateClock, 1000);
    updateClock();

    function showToast(msg) {
      const toast = document.getElementById("toast");
      document.getElementById("toast-msg").textContent = msg;
      toast.style.display = "flex";
      setTimeout(() => { toast.style.display = "none"; }, 3000);
    }

    async function loadTodos() {
      try {
        const res = await fetch("/api/todos");
        const data = await res.json();
        if (data.status === "success") {
          allTodos = data.todos || [];
          completedTodos = data.completed_todos || [];
          updateStats(data.stats || {});
          renderTasks();
        }
      } catch (err) {
        console.error("Failed to load todos:", err);
      }
    }

    function updateStats(stats) {
      document.getElementById("stat-p0").textContent = stats.p0 || 0;
      document.getElementById("stat-p1").textContent = stats.p1 || 0;
      document.getElementById("stat-p2").textContent = stats.p2 || 0;
      document.getElementById("stat-done").textContent = stats.completed || 0;
    }

    function renderTasks() {
      const container = document.getElementById("tasks-container");

      if (currentSourceFilter === "COMPLETED") {
        let filtered = completedTodos;
        if (searchQuery) {
          const q = searchQuery.toLowerCase();
          filtered = filtered.filter(t =>
            (t.title && t.title.toLowerCase().includes(q)) ||
            (t.context && t.context.toLowerCase().includes(q)) ||
            (t.notes && t.notes.toLowerCase().includes(q))
          );
        }

        if (filtered.length === 0) {
          container.innerHTML = `
            <div class="empty-state">
              <div class="empty-title">No completed tasks</div>
              <div class="empty-sub">Completed items will appear here and can be marked undone.</div>
            </div>
          `;
          return;
        }

        container.innerHTML = `
          <div class="tier-header">
            <div class="tier-title"><span class="tier-badge done">Resolved</span> Completed Tasks (${filtered.length})</div>
            <span class="due-time">Click checkmark or 'Mark Undone' to reopen</span>
          </div>
        ` + filtered.map(t => renderCompletedTaskCard(t)).join("");
        bindCardEvents();
        return;
      }

      let filtered = allTodos;

      if (currentSourceFilter !== "ALL") {
        filtered = filtered.filter(t => (t.source || "").toUpperCase() === currentSourceFilter);
      }

      if (searchQuery) {
        const q = searchQuery.toLowerCase();
        filtered = filtered.filter(t =>
          (t.title && t.title.toLowerCase().includes(q)) ||
          (t.context && t.context.toLowerCase().includes(q)) ||
          (t.notes && t.notes.toLowerCase().includes(q))
        );
      }

      if (filtered.length === 0) {
        container.innerHTML = `
          <div class="empty-state">
            <div class="empty-title">No matching tasks</div>
            <div class="empty-sub">All clear in this view.</div>
          </div>
        `;
        return;
      }

      function getTaskHours(t) {
        if (t.due_at) {
          const dueMs = new Date(t.due_at).getTime();
          if (!isNaN(dueMs)) {
            return (dueMs - Date.now()) / (1000 * 60 * 60);
          }
        }
        return t.hours_remaining;
      }

      const overdueTasks = filtered.filter(t => {
        const h = getTaskHours(t);
        return h !== undefined && h !== null && h < 0;
      });
      const activeFiltered = filtered.filter(t => {
        const h = getTaskHours(t);
        return h === undefined || h === null || h >= 0;
      });

      const p0Tasks = activeFiltered.filter(t => t.priority === "P0_CRITICAL");
      const p1Tasks = activeFiltered.filter(t => t.priority === "P1_HIGH");
      const p2Tasks = activeFiltered.filter(t => t.priority !== "P0_CRITICAL" && t.priority !== "P1_HIGH");

      let html = "";
      if (overdueTasks.length > 0) {
        html += `<div class="tier-header"><div class="tier-title" style="color: #ef4444;"><span class="tier-badge p0" style="background: rgba(239, 68, 68, 0.2); border-color: #ef4444; color: #ef4444;">OVERDUE</span> Past Deadline</div><span class="due-time">${overdueTasks.length} task${overdueTasks.length > 1 ? 's' : ''}</span></div>`;
        html += overdueTasks.map(t => renderTaskCard(t)).join("");
      }
      if (p0Tasks.length > 0) {
        html += `<div class="tier-header"><div class="tier-title"><span class="tier-badge p0">P0</span> Immediate Critical (&lt; 24h)</div><span class="due-time">${p0Tasks.length} task${p0Tasks.length > 1 ? 's' : ''}</span></div>`;
        html += p0Tasks.map(t => renderTaskCard(t)).join("");
      }
      if (p1Tasks.length > 0) {
        html += `<div class="tier-header"><div class="tier-title"><span class="tier-badge p1">P1</span> High Priority (48–72h)</div><span class="due-time">${p1Tasks.length} task${p1Tasks.length > 1 ? 's' : ''}</span></div>`;
        html += p1Tasks.map(t => renderTaskCard(t)).join("");
      }
      if (p2Tasks.length > 0) {
        html += `<div class="tier-header"><div class="tier-title"><span class="tier-badge p2">P2</span> Upcoming Milestones</div><span class="due-time">${p2Tasks.length} task${p2Tasks.length > 1 ? 's' : ''}</span></div>`;
        html += p2Tasks.map(t => renderTaskCard(t)).join("");
      }

      container.innerHTML = html;
      bindCardEvents();
    }

    function renderTaskCard(t) {
      let hours = t.hours_remaining;
      if (t.due_at) {
        const dueMs = new Date(t.due_at).getTime();
        if (!isNaN(dueMs)) {
          hours = (dueMs - Date.now()) / (1000 * 60 * 60);
        }
      }

      function fmtDuration(h) {
        const total = Math.round(Math.abs(h));
        const d = Math.floor(total / 24);
        const hr = total % 24;
        if (d === 0) return hr + 'h';
        return hr === 0 ? d + 'd' : d + 'd ' + hr + 'h';
      }

      let countdownHtml = "";
      if (hours !== undefined && hours !== null) {
        if (hours < 0) {
          countdownHtml = '<span class="countdown-tag critical">OVERDUE by ' + fmtDuration(hours) + '</span>';
        } else if (Math.round(hours) === 0) {
          countdownHtml = '<span class="countdown-tag critical">DUE NOW</span>';
        } else {
          const cls = hours <= 24 ? 'critical' : (hours <= 72 ? 'warning' : 'normal');
          countdownHtml = '<span class="countdown-tag ' + cls + '">' + fmtDuration(hours) + ' left</span>';
        }
      }

      const linkHtml = t.url ? '<a href="' + t.url + '" target="_blank" class="task-link-btn">Open ↗</a>' : '';
      const cleanedNotes = cleanNotesText(t.notes);
      const notesHtml = cleanedNotes ? '<div class="task-notes">' + escapeHtml(cleanedNotes) + '</div>' : '';

      return `
        <div class="task-card" data-id="${t.id}">
          <button class="check-btn" data-id="${t.id}" title="Mark completed">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor">
              <path d="M3.5 8.5L6.5 11.5L12.5 4.5" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </button>
          <div class="task-content">
            <div class="task-meta-row">
              <span class="source-badge">${t.source || 'TASK'}</span>
              ${t.context ? '<span class="context-label">' + escapeHtml(t.context) + '</span>' : ''}
            </div>
            <div class="task-title">${escapeHtml(t.title)}</div>
            <div class="task-due-row">
              <span class="due-time">${t.due_human || "No deadline"}</span>
              ${countdownHtml}
            </div>
            ${notesHtml}
          </div>
          ${linkHtml}
        </div>
      `;
    }

    function renderCompletedTaskCard(t) {
      const cleanedNotes = cleanNotesText(t.notes);
      const notesHtml = cleanedNotes ? '<div class="task-notes">' + escapeHtml(cleanedNotes) + '</div>' : '';
      const linkHtml = t.url ? '<a href="' + t.url + '" target="_blank" class="task-link-btn">Open ↗</a>' : '';

      return `
        <div class="task-card completed" data-id="${t.id}">
          <button class="check-btn completed" data-id="${t.id}" title="Click to mark undone (reopen)">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor">
              <path d="M3.5 8.5L6.5 11.5L12.5 4.5" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </button>
          <div class="task-content">
            <div class="task-meta-row">
              <span class="source-badge">${t.source || 'TASK'}</span>
              ${t.context ? '<span class="context-label">' + escapeHtml(t.context) + '</span>' : ''}
            </div>
            <div class="task-title" style="text-decoration: line-through; color: var(--text-muted);">${escapeHtml(t.title)}</div>
            <div class="task-due-row">
              <span class="due-time">Status: Completed</span>
            </div>
            ${notesHtml}
          </div>
          <div style="display: flex; gap: 8px; align-items: center; flex-shrink: 0;">
            <button class="btn btn-secondary btn-undo" data-id="${t.id}" style="padding: 4px 10px; font-size: 11px;">Mark Undone</button>
            ${linkHtml}
          </div>
        </div>
      `;
    }

    function cleanNotesText(str) {
      if (!str) return "";
      try {
        var clean = str.replace(/<[^>]*>/g, " ");
        var doc = new DOMParser().parseFromString(clean, "text/html");
        return (doc.body.textContent || "").trim();
      } catch (e) {
        return str;
      }
    }

    function escapeHtml(str) {
      if (!str) return "";
      return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function bindCardEvents() {
      document.querySelectorAll(".check-btn:not(.completed)").forEach(btn => {
        btn.addEventListener("click", async () => {
          const id = btn.getAttribute("data-id");
          await completeTask(id);
        });
      });
      document.querySelectorAll(".check-btn.completed, .btn-undo").forEach(btn => {
        btn.addEventListener("click", async () => {
          const id = btn.getAttribute("data-id");
          await uncompleteTask(id);
        });
      });
    }

    async function completeTask(id) {
      try {
        const res = await fetch("/api/todos/complete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id }),
        });
        const data = await res.json();
        if (data.status === "success") {
          showToast("Task completed · View in Completed tab");
          await loadTodos();
        }
      } catch (err) {
        showToast("Error completing task");
      }
    }

    async function uncompleteTask(id) {
      try {
        const res = await fetch("/api/todos/uncomplete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id }),
        });
        const data = await res.json();
        if (data.status === "success") {
          showToast("Task marked undone · Reopened");
          await loadTodos();
        }
      } catch (err) {
        showToast("Error reopening task");
      }
    }

    // Filter controls
    document.querySelectorAll(".filter-tab").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".filter-tab").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        currentSourceFilter = btn.getAttribute("data-source");
        renderTasks();
      });
    });

    // Done metric card click -> switch to Completed filter
    const doneMetricCard = document.getElementById("card-done-metric");
    if (doneMetricCard) {
      doneMetricCard.addEventListener("click", () => {
        document.querySelectorAll(".filter-tab").forEach(b => b.classList.remove("active"));
        const completedTab = document.querySelector('.filter-tab[data-source="COMPLETED"]');
        if (completedTab) completedTab.classList.add("active");
        currentSourceFilter = "COMPLETED";
        renderTasks();
      });
    }

    // Search control
    document.getElementById("search-input").addEventListener("input", (e) => {
      searchQuery = e.target.value.trim();
      renderTasks();
    });

    // Sync button
    document.getElementById("btn-sync").addEventListener("click", async () => {
      const btn = document.getElementById("btn-sync");
      btn.style.opacity = "0.6";
      btn.querySelector("span").textContent = "Syncing...";
      try {
        const res = await fetch("/api/todos/sync", { method: "POST" });
        const data = await res.json();
        showToast("Sync complete · " + (data.total_active || 0) + " active tasks");
        await loadTodos();
      } catch (err) {
        showToast("Sync failed");
      } finally {
        btn.style.opacity = "1";
        btn.querySelector("span").textContent = "Sync All";
      }
    });

    // Clean Newsletters button
    document.getElementById("btn-clean-news").addEventListener("click", async () => {
      const btn = document.getElementById("btn-clean-news");
      btn.style.opacity = "0.6";
      try {
        const res = await fetch("/api/todos/mark-read", { method: "POST" });
        const data = await res.json();
        showToast(data.text || "Newsletters cleaned");
        await loadTodos();
      } catch (err) {
        showToast("Failed to clean newsletters");
      } finally {
        btn.style.opacity = "1";
      }
    });

    // Modal controls
    const dialog = document.getElementById("add-task-dialog");
    document.getElementById("btn-add-modal").addEventListener("click", () => dialog.showModal());
    document.getElementById("modal-close-x").addEventListener("click", () => dialog.close());
    document.getElementById("modal-cancel").addEventListener("click", () => dialog.close());

    // Close when clicking backdrop
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) dialog.close();
    });

    document.getElementById("add-task-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const title = document.getElementById("task-title").value.trim();
      const context = document.getElementById("task-context").value.trim() || "Personal";
      const due = document.getElementById("task-due").value;
      const priority = document.getElementById("task-priority").value;
      const notes = document.getElementById("task-notes").value;

      try {
        const res = await fetch("/api/todos/add", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title, context, due_at: due ? new Date(due).toISOString() : null, priority, notes }),
        });
        const data = await res.json();
        if (data.status === "success") {
          dialog.close();
          e.target.reset();
          showToast("Task created");
          await loadTodos();
        }
      } catch (err) {
        showToast("Failed to create task");
      }
    });

    // Control Plane Loaders (Health, Telemetry, Qdrant Inspector, Rules Editor)
    async function loadHealth() {
      const box = document.getElementById("health-list");
      try {
        const res = await fetch("/api/health-watchdog");
        const data = await res.json();
        box.innerHTML = (data.checks || []).map(c => {
          const dotColor = c.status === "ok" ? "var(--done)" : (c.status === "warn" ? "var(--p1)" : "var(--p0)");
          return `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <span style="color:var(--text);font-weight:500;"><span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${dotColor};margin-right:6px;"></span>${escapeHtml(c.service)}</span>
            <span style="font-size:11px;color:var(--text-muted);text-align:right;">${escapeHtml(c.detail)}</span>
          </div>`;
        }).join("");
      } catch (e) { box.textContent = "Health check failed."; }
    }

    async function loadTelemetry() {
      const box = document.getElementById("telemetry-box");
      try {
        const res = await fetch("/api/telemetry");
        const d = await res.json();
        const fb = d.feedback || {};
        const sat = fb.satisfaction_pct !== null && fb.satisfaction_pct !== undefined ? `${fb.satisfaction_pct}% (${fb.positive}👍 / ${fb.negative}👎)` : "No ratings yet";
        const models = Object.entries(d.models_breakdown || {}).map(([k,v]) => `${k}: ${v}`).join(" · ") || "None yet";
        box.innerHTML = `
          <div>• <b>Calls Tracked:</b> ${d.total_traces || 0} &nbsp;|&nbsp; <b>Success:</b> ${d.success_rate_pct || 100}%</div>
          <div>• <b>Avg Latency:</b> ${d.avg_latency_ms || 0} ms &nbsp;|&nbsp; <b>Failover Rate:</b> ${d.fallback_rate_pct || 0}%</div>
          <div>• <b>Slack Feedback:</b> ${sat}</div>
          <div style="margin-top:6px;font-size:11px;color:var(--text-muted);"><b>Models:</b> ${escapeHtml(models)}</div>
        `;
      } catch (e) { box.textContent = "Telemetry unavailable."; }
    }

    let qdrantDocsCache = [];
    async function loadQdrantDocs() {
      try {
        const res = await fetch("/api/qdrant/documents");
        const d = await res.json();
        qdrantDocsCache = d.courses || [];
        document.getElementById("qdrant-total-pill").textContent = `${d.total_files || 0} files`;
        renderQdrantDocs();
      } catch (e) {}
    }

    function renderQdrantDocs() {
      const q = (document.getElementById("qdrant-filter").value || "").toLowerCase();
      const box = document.getElementById("qdrant-docs-list");
      const rows = qdrantDocsCache.filter(c => !q || c.course.toLowerCase().includes(q) || c.sample_files.some(f => f.toLowerCase().includes(q)));
      if (!rows.length) { box.textContent = "No matching courses."; return; }
      box.innerHTML = rows.slice(0, 14).map(c => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:5px 8px;background:rgba(255,255,255,0.03);border-radius:6px;">
          <div>
            <div style="color:var(--text);font-weight:500;">${escapeHtml(c.course.slice(0, 44))}</div>
            <div style="font-size:11px;color:var(--text-muted);">${c.file_count} files · ${c.chunk_count} chunks</div>
          </div>
          <button class="btn btn-secondary" style="font-size:10px;padding:3px 8px;" onclick="reindexCourse('${escapeHtml(c.course).replace(/'/g, "\\'")}')">Re-Index</button>
        </div>
      `).join("");
    }

    async function reindexCourse(courseName) {
      showToast("Re-indexing " + courseName.slice(0, 28) + "...");
      try {
        const res = await fetch("/api/qdrant/reindex", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ course: courseName }),
        });
        const d = await res.json();
        showToast(d.message || "Re-index complete");
        await loadQdrantDocs();
      } catch (e) { showToast("Re-index failed"); }
    }

    async function loadRules() {
      const box = document.getElementById("rules-list");
      try {
        const res = await fetch("/api/learnings");
        const d = await res.json();
        const rules = d.rules || [];
        if (!rules.length) { box.textContent = "No operational rules saved."; return; }
        box.innerHTML = rules.map((r, i) => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 8px;background:rgba(255,255,255,0.03);border-radius:6px;">
            <span style="color:var(--text);">${i + 1}. ${escapeHtml(r.rule || r)}</span>
          </div>
        `).join("");
      } catch (e) { box.textContent = "Rules unavailable."; }
    }

    document.getElementById("btn-refresh-health").addEventListener("click", loadHealth);
    document.getElementById("qdrant-filter").addEventListener("input", renderQdrantDocs);
    document.getElementById("btn-add-rule").addEventListener("click", async () => {
      const inp = document.getElementById("new-rule-input");
      const rule = inp.value.trim();
      if (!rule) return;
      try {
        await fetch("/api/learnings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rule }),
        });
        inp.value = "";
        showToast("Rule saved to Argus memory");
        await loadRules();
      } catch (e) { showToast("Failed to save rule"); }
    });

    document.querySelectorAll(".cron-trigger").forEach(btn => {
      btn.addEventListener("click", async () => {
        const job = btn.dataset.job;
        showToast("Running " + job + "...");
        try {
          const res = await fetch("/api/cron/run", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ job }),
          });
          const d = await res.json();
          showToast(d.message || "Job finished");
          await loadTodos();
          await loadHealth();
        } catch (e) { showToast("Job trigger failed"); }
      });
    });

    // Initial Load & 15s Auto-polling
    loadTodos();
    loadHealth();
    loadTelemetry();
    loadQdrantDocs();
    loadRules();
    setInterval(loadTodos, 15000);
    setInterval(loadTelemetry, 30000);
  </script>
</body>
</html>
"""


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """Multi-threaded REST and Static Web Dashboard handler for Argus."""

    todo_manager: Optional[UnifiedTodoManager] = None
    chief_of_staff: Optional[Any] = None

    def log_message(self, format, *args):
        # Silence routine static request logging to avoid clutter
        pass

    def _send_json(self, data: Dict[str, Any], status: int = 200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str, status: int = 200):
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path in ["", "/dashboard", "/todos"]:
            self._send_html(DASHBOARD_HTML)
            return

        # Serve interactive HTML mock quizzes (/quizzes/<filename>) and solution/cheat-sheet exports (/exports/<filename>)
        if path.startswith("/quizzes/") or path.startswith("/exports/"):
            subdir = "quizzes" if path.startswith("/quizzes/") else "exports"
            fname = Path(path.split(f"/{subdir}/", 1)[-1]).name
            target_file = (config.DATA_DIR / subdir / fname).resolve()
            base_dir = (config.DATA_DIR / subdir).resolve()
            if str(target_file).startswith(str(base_dir)) and target_file.is_file():
                ext = target_file.suffix.lower()
                ctype = (
                    "text/html; charset=utf-8" if ext == ".html"
                    else "application/pdf" if ext == ".pdf"
                    else "text/markdown; charset=utf-8" if ext == ".md"
                    else "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if ext == ".docx"
                    else "text/tab-separated-values; charset=utf-8" if ext == ".tsv"
                    else "application/octet-stream"
                )
                data_bytes = target_file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data_bytes)))
                self.end_headers()
                self.wfile.write(data_bytes)
                return
            self._send_json({"error": "File not found"}, status=404)
            return

        if path == "/api/todos":
            tm = self._get_todo_manager()
            active = tm.get_active_todos()
            completed = tm.get_completed_todos(limit=100)
            p0 = [t for t in active if t.get("priority") == UnifiedTodoManager.PRIORITY_P0]
            p1 = [t for t in active if t.get("priority") == UnifiedTodoManager.PRIORITY_P1]
            p2 = [t for t in active if t.get("priority") in [UnifiedTodoManager.PRIORITY_P2, UnifiedTodoManager.PRIORITY_P3]]

            self._send_json({
                "status": "success",
                "todos": active,
                "completed_todos": completed,
                "stats": {
                    "total_active": len(active),
                    "p0": len(p0),
                    "p1": len(p1),
                    "p2": len(p2),
                    "completed": len(completed),
                },
            })
            return

        if path == "/api/stats":
            tm = self._get_todo_manager()
            self._send_json({
                "status": "success",
                "active_tasks": len(tm.get_active_todos()),
                "total_recorded": len(tm._tasks),
            })
            return

        if path == "/api/health-watchdog":
            from src.services.health_watchdog import HealthWatchdog
            cos = self._get_chief_of_staff()
            rep = HealthWatchdog(orchestrator=cos).check_all()
            self._send_json(rep)
            return

        if path == "/api/telemetry":
            from src.services.observability import telemetry
            self._send_json(telemetry.get_summary(limit=50))
            return

        if path == "/api/qdrant/documents":
            cos = self._get_chief_of_staff()
            files_map = getattr(cos.academic_agent.ingestor, "_state", {}).get("files", {})
            grouped: Dict[str, Dict[str, Any]] = {}
            for fp, meta in files_map.items():
                cname = meta.get("course", "General Coursework")
                g = grouped.setdefault(cname, {"course": cname, "file_count": 0, "chunk_count": 0, "sample_files": []})
                g["file_count"] += 1
                g["chunk_count"] += int(meta.get("chunk_count", 0))
                if len(g["sample_files"]) < 8:
                    g["sample_files"].append(meta.get("filename", Path(fp).name))
            courses_list = sorted(grouped.values(), key=lambda x: x["file_count"], reverse=True)
            self._send_json({"status": "success", "total_files": len(files_map), "courses": courses_list})
            return

        if path == "/api/learnings":
            cos = self._get_chief_of_staff()
            rules = [r for r in getattr(cos.learnings, "rules", []) if r.get("active", True)]
            self._send_json({"status": "success", "rules": rules})
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        content_len = int(self.headers.get("Content-Length", 0))
        post_body = self.rfile.read(content_len).decode("utf-8") if content_len > 0 else "{}"
        try:
            payload = json.loads(post_body) if post_body.strip() else {}
        except Exception:
            payload = {}

        tm = self._get_todo_manager()

        if path == "/api/todos/complete":
            task_id = payload.get("id")
            if not task_id:
                self._send_json({"status": "error", "message": "Missing 'id'"}, status=400)
                return
            task = tm.complete_task(task_id, auto_mark_email_read=True)
            if task:
                cos = self._get_chief_of_staff()
                if hasattr(cos, 'trigger_slack_home_refresh'):
                    cos.trigger_slack_home_refresh()
                self._send_json({"status": "success", "task": task})
            else:
                self._send_json({"status": "error", "message": f"Task '{task_id}' not found"}, status=404)
            return

        if path == "/api/todos/uncomplete":
            task_id = payload.get("id")
            if not task_id:
                self._send_json({"status": "error", "message": "Missing 'id'"}, status=400)
                return
            task = tm.uncomplete_task(task_id)
            if task:
                cos = self._get_chief_of_staff()
                if hasattr(cos, 'trigger_slack_home_refresh'):
                    cos.trigger_slack_home_refresh()
                self._send_json({"status": "success", "task": task})
            else:
                self._send_json({"status": "error", "message": f"Task '{task_id}' not found"}, status=404)
            return

        if path == "/api/todos/add":
            title = payload.get("title")
            if not title:
                self._send_json({"status": "error", "message": "Missing 'title'"}, status=400)
                return
            task = tm.add_manual_task(
                title=title,
                due_at=payload.get("due_at"),
                priority=payload.get("priority", UnifiedTodoManager.PRIORITY_P1),
                notes=payload.get("notes", ""),
                context=payload.get("context", "Personal"),
            )
            cos = self._get_chief_of_staff()
            if hasattr(cos, 'trigger_slack_home_refresh'):
                cos.trigger_slack_home_refresh()
            self._send_json({"status": "success", "task": task})
            return

        if path == "/api/todos/sync":
            sync_res = tm.sync_all()
            cos = self._get_chief_of_staff()
            if hasattr(cos, 'trigger_slack_home_refresh'):
                cos.trigger_slack_home_refresh()
            self._send_json(sync_res)
            return

        if path == "/api/todos/mark-read":
            cos = self._get_chief_of_staff()
            res = cos.comms_agent.mark_processed_emails_as_read()
            if hasattr(cos, 'trigger_slack_home_refresh'):
                cos.trigger_slack_home_refresh()
            self._send_json(res)
            return

        if path == "/api/qdrant/reindex":
            cos = self._get_chief_of_staff()
            target_course = (payload.get("course") or "").strip().lower()
            ing = cos.academic_agent.ingestor
            removed = 0
            if target_course:
                for k in list(ing._state.get("files", {}).keys()):
                    c_val = str(ing._state["files"][k].get("course", "")).lower()
                    if target_course in c_val or target_course in k.lower():
                        old_ids = ing._state["files"][k].get("doc_ids", [])
                        if old_ids:
                            ing.vector_store.delete_documents(old_ids)
                        del ing._state["files"][k]
                        removed += 1
            res = ing.scan_and_ingest()
            self._send_json({
                "status": "success",
                "message": f"Re-indexed {res.get('new_chunks_indexed', 0)} chunks ({removed} course files refreshed).",
                "details": res,
            })
            return

        if path == "/api/learnings":
            cos = self._get_chief_of_staff()
            rule_txt = (payload.get("rule") or "").strip()
            if not rule_txt:
                self._send_json({"status": "error", "message": "Missing 'rule'"}, status=400)
                return
            cos.learnings.add_rule(rule_txt, author="MissionControl")
            self._send_json({"status": "success", "rule": rule_txt})
            return

        if path == "/api/cron/run":
            cos = self._get_chief_of_staff()
            job = (payload.get("job") or "").strip()
            if job == "courseworks_sync":
                cal = cos.academic_agent.sync_deadlines_to_calendar()
                mat = cos.academic_agent.sync_courseworks_materials()
                msg = f"CourseWorks synced: {cal['sync_details'].get('events_created', 0)} cal events, {mat['ingest'].get('new_chunks_indexed', 0)} new chunks."
                self._send_json({"status": "success", "message": msg})
                return
            if job == "recruiting_sync":
                rec = cos.career_agent.sync_recruiting_emails_to_tracker()
                self._send_json({"status": "success", "message": f"Scanned {len(rec.get('updates', []))} recruiting threads."})
                return
            if job == "study_blocks":
                prop = cos.comms_agent.propose_study_timeblocks()
                self._send_json({"status": "success", "message": f"Proposed {len(prop.get('proposals', []))} study blocks.", "proposals": prop.get("proposals", [])})
                return
            if job == "reindex_qdrant":
                res = cos.academic_agent.ingestor.scan_and_ingest()
                self._send_json({"status": "success", "message": f"Indexed {res.get('new_chunks_indexed', 0)} new chunks."})
                return
            self._send_json({"status": "error", "message": f"Unknown job '{job}'"}, status=400)
            return

        self._send_json({"error": "Not found"}, status=404)

    def _get_todo_manager(self) -> UnifiedTodoManager:
        if DashboardRequestHandler.todo_manager:
            return DashboardRequestHandler.todo_manager
        if DashboardRequestHandler.chief_of_staff:
            return DashboardRequestHandler.chief_of_staff.todo_manager
        DashboardRequestHandler.todo_manager = UnifiedTodoManager()
        return DashboardRequestHandler.todo_manager

    def _get_chief_of_staff(self) -> Any:
        if DashboardRequestHandler.chief_of_staff:
            return DashboardRequestHandler.chief_of_staff
        from src.orchestrator.chief_of_staff import ChiefOfStaff
        DashboardRequestHandler.chief_of_staff = ChiefOfStaff()
        return DashboardRequestHandler.chief_of_staff


class ArgusWebDashboard:
    """Spins up a lightweight, multi-threaded mission control dashboard server."""

    def __init__(
        self,
        port: int = 8000,
        host: str = "0.0.0.0",
        todo_manager: Optional[UnifiedTodoManager] = None,
        chief_of_staff: Optional[Any] = None,
    ):
        self.port = port
        self.host = host
        DashboardRequestHandler.todo_manager = todo_manager
        DashboardRequestHandler.chief_of_staff = chief_of_staff
        self.server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self, block: bool = False):
        try:
            self.server = ThreadingHTTPServer((self.host, self.port), DashboardRequestHandler)
            logger.info(f"🌐 Argus Mission Control Dashboard listening at http://localhost:{self.port}")
            if block:
                self.server.serve_forever()
            else:
                self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
                self._thread.start()
        except Exception as e:
            logger.warning(f"Could not start Argus Web Dashboard on port {self.port}: {e}")

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            logger.info("Argus Mission Control Dashboard stopped.")


def start_dashboard_in_background(chief_of_staff: Optional[Any] = None, port: int = 8000) -> ArgusWebDashboard:
    dashboard = ArgusWebDashboard(port=port, chief_of_staff=chief_of_staff)
    dashboard.start(block=False)
    return dashboard
