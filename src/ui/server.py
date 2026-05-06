"""
Flask + SocketIO web server — Layer 5.
Serves the dark hacker diagnostic UI and REST/WebSocket API.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import logging
import time
import threading
from typing import Optional

import eventlet
eventlet.monkey_patch()

from flask import Flask, jsonify, request
from flask_socketio import SocketIO, emit

from src.diagnostics.oem_profiles import list_profiles, get_profile

log = logging.getLogger("drewlinq")

# ---------------------------------------------------------------------------
# HTML — embedded dark hacker UI
# ---------------------------------------------------------------------------

_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DrewLinq Mac Bridge</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@300;400;600;700&display=swap" rel="stylesheet">
<script src="https://cdn.socket.io/4.7.4/socket.io.min.js"></script>
<style>
  :root {
    --bg-primary:    #050505;
    --bg-secondary:  #0d0d0d;
    --bg-card:       #111111;
    --bg-card-hover: #161616;
    --accent-green:  #00ff41;
    --accent-cyan:   #00d4ff;
    --accent-amber:  #ffaa00;
    --accent-red:    #ff3333;
    --text-primary:  #c8ffc8;
    --text-dim:      #446644;
    --text-muted:    #334433;
    --border-color:  #1a2e1a;
    --border-active: #00ff41;
    --glow-green:    0 0 8px #00ff4166, 0 0 20px #00ff4122;
    --glow-cyan:     0 0 8px #00d4ff66, 0 0 20px #00d4ff22;
    --glow-amber:    0 0 8px #ffaa0066;
    --glow-red:      0 0 8px #ff333366;
    --font:          'JetBrains Mono', 'Courier New', Consolas, monospace;
  }
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    background: var(--bg-primary);
    color: var(--text-primary);
    font-family: var(--font);
    font-size: 13px;
    min-height: 100vh;
    overflow-x: hidden;
  }
  /* Scanline overlay */
  body::before {
    content: '';
    position: fixed; inset: 0;
    background: repeating-linear-gradient(
      0deg,
      transparent,
      transparent 2px,
      rgba(0,255,65,0.015) 2px,
      rgba(0,255,65,0.015) 4px
    );
    pointer-events: none;
    z-index: 9999;
  }

  /* ---- HEADER ---- */
  header {
    background: var(--bg-secondary);
    border-bottom: 1px solid var(--border-color);
    padding: 0 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 64px;
    position: sticky;
    top: 0;
    z-index: 100;
    box-shadow: 0 2px 20px rgba(0,255,65,0.05);
  }
  .header-left { display: flex; align-items: center; gap: 16px; }
  .logo-icon {
    width: 40px; height: 40px;
    border: 1px solid var(--accent-green);
    display: flex; align-items: center; justify-content: center;
    font-size: 18px;
    box-shadow: var(--glow-green);
  }
  .header-title {
    font-size: 18px;
    font-weight: 700;
    color: var(--accent-green);
    text-shadow: var(--glow-green);
    letter-spacing: 3px;
    text-transform: uppercase;
  }
  .header-sub {
    font-size: 10px;
    color: var(--text-dim);
    letter-spacing: 2px;
    text-transform: uppercase;
    margin-top: 2px;
  }
  .header-right { display: flex; align-items: center; gap: 20px; }
  .status-badge {
    display: flex; align-items: center; gap: 8px;
    padding: 6px 12px;
    border: 1px solid var(--border-color);
    font-size: 11px;
    letter-spacing: 1px;
  }
  .status-dot {
    width: 8px; height: 8px;
    border-radius: 50%;
    background: #333;
    transition: background 0.3s, box-shadow 0.3s;
  }
  .status-dot.connected    { background: var(--accent-green); box-shadow: var(--glow-green); }
  .status-dot.simulated    { background: var(--accent-amber); box-shadow: var(--glow-amber); }
  .status-dot.disconnected { background: var(--accent-red);   box-shadow: var(--glow-red); }
  .uptime-display { font-size: 11px; color: var(--text-dim); letter-spacing: 1px; }

  /* ---- NAV TABS ---- */
  nav {
    background: var(--bg-secondary);
    border-bottom: 1px solid var(--border-color);
    display: flex;
    padding: 0 24px;
  }
  .tab-btn {
    background: none;
    border: none;
    border-bottom: 2px solid transparent;
    color: var(--text-dim);
    cursor: pointer;
    font-family: var(--font);
    font-size: 11px;
    letter-spacing: 2px;
    padding: 14px 20px;
    text-transform: uppercase;
    transition: color 0.2s, border-color 0.2s;
  }
  .tab-btn:hover { color: var(--text-primary); }
  .tab-btn.active {
    color: var(--accent-green);
    border-bottom-color: var(--accent-green);
    text-shadow: var(--glow-green);
  }

  /* ---- MAIN CONTENT ---- */
  main { padding: 24px; max-width: 1400px; margin: 0 auto; }
  .tab-panel { display: none; }
  .tab-panel.active { display: block; }

  /* ---- CARDS ---- */
  .card {
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    padding: 20px;
    transition: border-color 0.3s, box-shadow 0.3s;
  }
  .card:hover { border-color: #1f3a1f; }
  .card.flash {
    border-color: var(--accent-green);
    box-shadow: var(--glow-green);
  }
  .card-label {
    color: var(--text-dim);
    font-size: 10px;
    letter-spacing: 2px;
    text-transform: uppercase;
    margin-bottom: 10px;
  }
  .card-value {
    font-size: 32px;
    font-weight: 700;
    color: var(--accent-green);
    line-height: 1;
    transition: color 0.3s;
  }
  .card-value.flash-val { color: #ffffff; text-shadow: var(--glow-green); }
  .card-unit { font-size: 13px; color: var(--text-dim); margin-left: 4px; }

  /* ---- GRID LAYOUTS ---- */
  .grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
  .grid-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
  .grid-8 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  @media (max-width: 1100px) { .grid-4 { grid-template-columns: repeat(2, 1fr); } .grid-8 { grid-template-columns: repeat(2, 1fr); } }
  @media (max-width: 700px)  { .grid-4, .grid-8, .grid-2, .grid-3 { grid-template-columns: 1fr; } }

  /* ---- SECTION HEADER ---- */
  .section-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 14px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border-color);
  }
  .section-title {
    font-size: 11px;
    letter-spacing: 3px;
    text-transform: uppercase;
    color: var(--accent-cyan);
  }
  .section-actions { display: flex; gap: 8px; }

  /* ---- BUTTONS ---- */
  .btn {
    background: transparent;
    border: 1px solid;
    cursor: pointer;
    font-family: var(--font);
    font-size: 11px;
    letter-spacing: 1.5px;
    padding: 8px 16px;
    text-transform: uppercase;
    transition: all 0.2s;
  }
  .btn-green  { border-color: var(--accent-green); color: var(--accent-green); }
  .btn-green:hover  { background: var(--accent-green); color: #000; box-shadow: var(--glow-green); }
  .btn-red    { border-color: var(--accent-red);   color: var(--accent-red); }
  .btn-red:hover    { background: var(--accent-red);   color: #000; box-shadow: var(--glow-red); }
  .btn-amber  { border-color: var(--accent-amber); color: var(--accent-amber); }
  .btn-amber:hover  { background: var(--accent-amber); color: #000; box-shadow: var(--glow-amber); }
  .btn-cyan   { border-color: var(--accent-cyan);  color: var(--accent-cyan); }
  .btn-cyan:hover   { background: var(--accent-cyan);  color: #000; box-shadow: var(--glow-cyan); }
  .btn:disabled { opacity: 0.3; cursor: not-allowed; }

  /* ---- STATUS CARDS (dashboard top row) ---- */
  .status-card {
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    padding: 16px;
    display: flex; flex-direction: column; gap: 6px;
  }
  .status-card .sc-label { font-size: 10px; color: var(--text-dim); letter-spacing: 2px; text-transform: uppercase; }
  .status-card .sc-value { font-size: 20px; font-weight: 600; }
  .sc-green  { color: var(--accent-green); }
  .sc-cyan   { color: var(--accent-cyan); }
  .sc-amber  { color: var(--accent-amber); }
  .sc-red    { color: var(--accent-red); }

  /* ---- LIVE DATA CARDS ---- */
  .live-card {
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    padding: 18px;
    position: relative;
    overflow: hidden;
    transition: border-color 0.3s, box-shadow 0.3s;
  }
  .live-card::before {
    content: '';
    position: absolute;
    left: 0; top: 0; bottom: 0;
    width: 2px;
    background: var(--accent-green);
    opacity: 0.3;
  }
  .live-card.updated::before { opacity: 1; box-shadow: var(--glow-green); }
  .live-card.updated { border-color: #1f3a1f; }
  .lc-label { font-size: 10px; color: var(--text-dim); letter-spacing: 2px; text-transform: uppercase; margin-bottom: 8px; }
  .lc-value { font-size: 28px; font-weight: 700; color: var(--accent-green); line-height: 1.1; display: flex; align-items: baseline; gap: 4px; }
  .lc-unit  { font-size: 12px; color: var(--text-dim); font-weight: 400; }
  .lc-age   { font-size: 9px; color: var(--text-muted); margin-top: 6px; }

  /* ---- DTC TABLE ---- */
  .dtc-section { margin-bottom: 32px; }
  .dtc-table { width: 100%; border-collapse: collapse; }
  .dtc-table th {
    background: #0a1a0a;
    border-bottom: 1px solid var(--border-color);
    color: var(--text-dim);
    font-size: 10px;
    letter-spacing: 2px;
    padding: 10px 14px;
    text-align: left;
    text-transform: uppercase;
  }
  .dtc-table td {
    border-bottom: 1px solid #0d1a0d;
    padding: 10px 14px;
    font-size: 12px;
    vertical-align: middle;
  }
  .dtc-table tr:hover td { background: #0d1a0d; }
  .dtc-empty {
    color: var(--accent-green);
    font-size: 13px;
    letter-spacing: 3px;
    padding: 40px;
    text-align: center;
    border: 1px dashed var(--border-color);
  }
  .lamp-badge {
    display: inline-block;
    font-size: 9px;
    letter-spacing: 1px;
    padding: 3px 8px;
    border: 1px solid;
    text-transform: uppercase;
  }
  .lamp-red_stop    { border-color: var(--accent-red);   color: var(--accent-red);   }
  .lamp-amber_warning { border-color: var(--accent-amber); color: var(--accent-amber); }
  .lamp-malfunction { border-color: var(--accent-cyan);  color: var(--accent-cyan);  }
  .lamp-protect     { border-color: var(--text-dim);     color: var(--text-dim);     }
  .lamp-none        { border-color: var(--text-muted);   color: var(--text-muted);   }

  /* ---- LIVE DATA TABLE ---- */
  .live-table { width: 100%; border-collapse: collapse; }
  .live-table th {
    background: #0a1a0a;
    border-bottom: 1px solid var(--border-color);
    color: var(--text-dim);
    font-size: 10px;
    letter-spacing: 2px;
    padding: 10px 14px;
    text-align: left;
    text-transform: uppercase;
  }
  .live-table td {
    border-bottom: 1px solid #0d1a0d;
    color: var(--text-primary);
    font-size: 12px;
    padding: 8px 14px;
  }
  .live-table tr:hover td { background: #0d1a0d; }
  .live-table .val-cell { color: var(--accent-green); font-weight: 600; }
  .live-table .unit-cell { color: var(--text-dim); font-size: 11px; }

  /* ---- SYSTEM TAB ---- */
  .sys-info-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 24px; }
  .sys-card {
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    padding: 16px;
  }
  .sys-card h3 { font-size: 10px; letter-spacing: 2px; color: var(--accent-cyan); text-transform: uppercase; margin-bottom: 12px; }
  .sys-row { display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid #0d1a0d; font-size: 12px; }
  .sys-row .sk { color: var(--text-dim); }
  .sys-row .sv { color: var(--accent-green); }

  .log-viewer {
    background: #030803;
    border: 1px solid var(--border-color);
    font-family: var(--font);
    font-size: 11px;
    height: 320px;
    overflow-y: auto;
    padding: 12px;
    scrollbar-width: thin;
    scrollbar-color: var(--accent-green) transparent;
  }
  .log-line { color: var(--text-primary); line-height: 1.6; white-space: pre-wrap; word-break: break-all; }
  .log-line.info  { color: #44aa44; }
  .log-line.warn  { color: var(--accent-amber); }
  .log-line.error { color: var(--accent-red); }

  /* ---- MODAL ---- */
  .modal-overlay {
    position: fixed; inset: 0;
    background: rgba(0,0,0,0.85);
    display: flex; align-items: center; justify-content: center;
    z-index: 1000;
    opacity: 0; pointer-events: none;
    transition: opacity 0.2s;
  }
  .modal-overlay.open { opacity: 1; pointer-events: all; }
  .modal {
    background: var(--bg-card);
    border: 1px solid var(--accent-amber);
    box-shadow: var(--glow-amber);
    padding: 32px;
    max-width: 400px;
    width: 90%;
  }
  .modal h2 { font-size: 14px; letter-spacing: 2px; text-transform: uppercase; margin-bottom: 12px; color: var(--accent-amber); }
  .modal p  { font-size: 12px; color: var(--text-dim); line-height: 1.6; margin-bottom: 24px; }
  .modal-actions { display: flex; gap: 12px; justify-content: flex-end; }

  /* ---- NOTIFICATION TOAST ---- */
  #toast {
    position: fixed; bottom: 24px; right: 24px;
    background: var(--bg-card);
    border: 1px solid var(--accent-green);
    color: var(--accent-green);
    font-size: 11px;
    letter-spacing: 1px;
    padding: 10px 18px;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.3s;
    z-index: 2000;
    max-width: 360px;
  }
  #toast.visible { opacity: 1; }

  /* ---- DIVIDER ---- */
  .divider { border: none; border-top: 1px solid var(--border-color); margin: 24px 0; }

  /* ---- SCROLLBAR ---- */
  ::-webkit-scrollbar { width: 6px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: #1a3a1a; border-radius: 3px; }
  ::-webkit-scrollbar-thumb:hover { background: var(--accent-green); }

  /* Blinking cursor effect */
  @keyframes blink { 0%,100% { opacity:1; } 50% { opacity:0; } }
  .cursor::after { content: '▮'; animation: blink 1s infinite; font-size: 0.8em; margin-left: 2px; }

  /* RPM bar */
  .rpm-bar-container { margin-top: 10px; height: 4px; background: #1a2a1a; border-radius: 2px; overflow: hidden; }
  .rpm-bar { height: 100%; background: var(--accent-green); width: 0%; transition: width 0.2s, box-shadow 0.2s; border-radius: 2px; }
  .rpm-bar.high { background: var(--accent-amber); box-shadow: var(--glow-amber); }
  .rpm-bar.redline { background: var(--accent-red); box-shadow: var(--glow-red); }
</style>
</head>
<body>

<!-- HEADER -->
<header>
  <div class="header-left">
    <div class="logo-icon">&#x26A1;</div>
    <div>
      <div class="header-title cursor">DREWLINQ MAC BRIDGE</div>
      <div class="header-sub">Digital Damage &mdash; Diesel Diagnostic Platform</div>
    </div>
  </div>
  <div class="header-right">
    <div class="status-badge">
      <div class="status-dot disconnected" id="hdr-dot"></div>
      <span id="hdr-status">OFFLINE</span>
    </div>
    <div class="uptime-display" id="hdr-uptime">00:00:00</div>
  </div>
</header>

<!-- NAV TABS -->
<nav>
  <button class="tab-btn active" data-tab="dashboard">DASHBOARD</button>
  <button class="tab-btn" data-tab="faultcodes">FAULT CODES</button>
  <button class="tab-btn" data-tab="livedata">LIVE DATA</button>
  <button class="tab-btn" data-tab="system">SYSTEM</button>
</nav>

<!-- MAIN -->
<main>

  <!-- ==================== DASHBOARD ==================== -->
  <div class="tab-panel active" id="tab-dashboard">

    <!-- Status row -->
    <div class="grid-4" style="margin-bottom:16px;">
      <div class="status-card">
        <div class="sc-label">Engine Status</div>
        <div class="sc-value sc-green" id="sc-engine-status">OFFLINE</div>
        <div style="font-size:10px;color:var(--text-dim);margin-top:4px;" id="sc-engine-sub">—</div>
      </div>
      <div class="status-card">
        <div class="sc-label">Connection</div>
        <div class="sc-value" id="sc-connection" style="color:var(--accent-red)">DISCONNECTED</div>
      </div>
      <div class="status-card">
        <div class="sc-label">Protocol</div>
        <div class="sc-value sc-cyan" id="sc-protocol">J1939</div>
      </div>
      <div class="status-card">
        <div class="sc-label">Data Mode</div>
        <div class="sc-value sc-amber" id="sc-data-mode">—</div>
      </div>
    </div>

    <!-- Live Data Cards -->
    <div class="section-header">
      <span class="section-title">Live Engine Data</span>
      <span style="font-size:10px;color:var(--text-dim)" id="dash-update-ts">—</span>
    </div>

    <div class="grid-8">
      <div class="live-card" id="lc-rpm">
        <div class="lc-label">Engine Speed</div>
        <div class="lc-value"><span id="v-rpm">—</span><span class="lc-unit">RPM</span></div>
        <div class="rpm-bar-container"><div class="rpm-bar" id="rpm-bar"></div></div>
        <div class="lc-age" id="age-rpm">—</div>
      </div>
      <div class="live-card" id="lc-coolant">
        <div class="lc-label">Coolant Temp</div>
        <div class="lc-value"><span id="v-coolant">—</span><span class="lc-unit">°C</span></div>
        <div class="lc-age" id="age-coolant">—</div>
      </div>
      <div class="live-card" id="lc-oilpres">
        <div class="lc-label">Oil Pressure</div>
        <div class="lc-value"><span id="v-oilpres">—</span><span class="lc-unit">kPa</span></div>
        <div class="lc-age" id="age-oilpres">—</div>
      </div>
      <div class="live-card" id="lc-speed">
        <div class="lc-label">Vehicle Speed</div>
        <div class="lc-value"><span id="v-speed">—</span><span class="lc-unit">km/h</span></div>
        <div class="lc-age" id="age-speed">—</div>
      </div>
      <div class="live-card" id="lc-fuelrate">
        <div class="lc-label">Fuel Rate</div>
        <div class="lc-value"><span id="v-fuelrate">—</span><span class="lc-unit">L/h</span></div>
        <div class="lc-age" id="age-fuelrate">—</div>
      </div>
      <div class="live-card" id="lc-battery">
        <div class="lc-label">Battery Voltage</div>
        <div class="lc-value"><span id="v-battery">—</span><span class="lc-unit">V</span></div>
        <div class="lc-age" id="age-battery">—</div>
      </div>
      <div class="live-card" id="lc-load">
        <div class="lc-label">Engine Load</div>
        <div class="lc-value"><span id="v-load">—</span><span class="lc-unit">%</span></div>
        <div class="lc-age" id="age-load">—</div>
      </div>
      <div class="live-card" id="lc-fuellvl">
        <div class="lc-label">Fuel Level</div>
        <div class="lc-value"><span id="v-fuellvl">—</span><span class="lc-unit">%</span></div>
        <div class="lc-age" id="age-fuellvl">—</div>
      </div>
    </div>
  </div>

  <!-- ==================== FAULT CODES ==================== -->
  <div class="tab-panel" id="tab-faultcodes">
    <div class="section-header">
      <span class="section-title">Active Fault Codes (DM1)</span>
      <div class="section-actions">
        <button class="btn btn-green" onclick="readDTCs()">READ DTCs</button>
        <button class="btn btn-red" onclick="confirmClear('active')">CLEAR ACTIVE</button>
      </div>
    </div>
    <div class="dtc-section" id="dm1-section">
      <div class="dtc-empty">NO ACTIVE FAULT CODES DETECTED</div>
    </div>

    <div class="section-header" style="margin-top:32px;">
      <span class="section-title">Previously Active Fault Codes (DM2)</span>
      <div class="section-actions">
        <button class="btn btn-amber" onclick="confirmClear('prev')">CLEAR PREV ACTIVE</button>
      </div>
    </div>
    <div class="dtc-section" id="dm2-section">
      <div class="dtc-empty">NO PREVIOUSLY ACTIVE FAULT CODES</div>
    </div>
  </div>

  <!-- ==================== LIVE DATA TABLE ==================== -->
  <div class="tab-panel" id="tab-livedata">
    <div class="section-header">
      <span class="section-title">All Live Parameters</span>
      <span style="font-size:10px;color:var(--text-dim)" id="live-table-ts">—</span>
    </div>
    <table class="live-table" id="live-table">
      <thead>
        <tr>
          <th>Parameter</th>
          <th>Value</th>
          <th>Unit</th>
          <th>Last Updated</th>
        </tr>
      </thead>
      <tbody id="live-table-body">
        <tr><td colspan="4" style="color:var(--text-dim);padding:40px;text-align:center;">AWAITING DATA...</td></tr>
      </tbody>
    </table>
  </div>

  <!-- ==================== SYSTEM ==================== -->
  <div class="tab-panel" id="tab-system">
    <div class="section-header">
      <span class="section-title">System Information</span>
      <div class="section-actions">
        <button class="btn btn-cyan" onclick="fetchStatus()">REFRESH STATUS</button>
      </div>
    </div>

    <div class="sys-info-grid">
      <div class="sys-card">
        <h3>Device</h3>
        <div class="sys-row"><span class="sk">Mode</span><span class="sv" id="sys-mode">—</span></div>
        <div class="sys-row"><span class="sk">Connected</span><span class="sv" id="sys-connected">—</span></div>
        <div class="sys-row"><span class="sk">Simulated</span><span class="sv" id="sys-simulated">—</span></div>
        <div class="sys-row"><span class="sk">Uptime</span><span class="sv" id="sys-uptime">—</span></div>
      </div>
      <div class="sys-card">
        <h3>Connection</h3>
        <div class="sys-row"><span class="sk">Protocol</span><span class="sv">J1939 CAN / J1708</span></div>
        <div class="sys-row"><span class="sk">CAN Bitrate</span><span class="sv">250 kbps</span></div>
        <div class="sys-row"><span class="sk">J1708 Baud</span><span class="sv">9600</span></div>
        <div class="sys-row"><span class="sk">Tool SA</span><span class="sv">0xF9</span></div>
      </div>
    </div>

    <div class="section-header">
      <span class="section-title">System Log</span>
      <button class="btn btn-green" style="font-size:9px;padding:4px 10px;" onclick="clearLog()">CLEAR</button>
    </div>
    <div class="log-viewer" id="log-viewer">
      <div class="log-line info">[ DREWLINQ MAC BRIDGE — Digital Damage ]</div>
      <div class="log-line info">[ Waiting for connection... ]</div>
    </div>
  </div>

</main>

<!-- CONFIRM MODAL -->
<div class="modal-overlay" id="modal-overlay">
  <div class="modal">
    <h2 id="modal-title">CONFIRM ACTION</h2>
    <p id="modal-body">Are you sure?</p>
    <div class="modal-actions">
      <button class="btn btn-green" onclick="closeModal()">CANCEL</button>
      <button class="btn btn-red" id="modal-confirm-btn">CONFIRM</button>
    </div>
  </div>
</div>

<!-- TOAST -->
<div id="toast"></div>

<script>
'use strict';

// ============================================================
// State
// ============================================================
const state = {
  connected: false,
  simulated: false,
  deviceMode: '—',
  uptime: 0,
  liveData: {},
  dtcActive: [],
  dtcPrev: [],
  serverStart: Date.now(),
  logLines: [],
  maxLogLines: 100,
};

// Live data metadata: key -> { label, unit, elId, ageId, cardId }
const LIVE_META = {
  rpm:             { label: 'Engine Speed',    unit: 'RPM',  elId: 'v-rpm',     ageId: 'age-rpm',     cardId: 'lc-rpm' },
  coolant_temp_c:  { label: 'Coolant Temp',    unit: '°C',   elId: 'v-coolant', ageId: 'age-coolant', cardId: 'lc-coolant' },
  oil_pressure_kpa:{ label: 'Oil Pressure',    unit: 'kPa',  elId: 'v-oilpres', ageId: 'age-oilpres', cardId: 'lc-oilpres' },
  speed_kph:       { label: 'Vehicle Speed',   unit: 'km/h', elId: 'v-speed',   ageId: 'age-speed',   cardId: 'lc-speed' },
  fuel_rate_l_h:   { label: 'Fuel Rate',       unit: 'L/h',  elId: 'v-fuelrate',ageId: 'age-fuelrate',cardId: 'lc-fuelrate' },
  battery_voltage: { label: 'Battery Voltage', unit: 'V',    elId: 'v-battery', ageId: 'age-battery', cardId: 'lc-battery' },
  load_pct:        { label: 'Engine Load',     unit: '%',    elId: 'v-load',    ageId: 'age-load',    cardId: 'lc-load' },
  fuel_level_pct:  { label: 'Fuel Level',      unit: '%',    elId: 'v-fuellvl', ageId: 'age-fuellvl', cardId: 'lc-fuellvl' },
};

// All parameters for the Live Data table
const ALL_PARAM_LABELS = {
  rpm:                  { label: 'Engine Speed (RPM)',          unit: 'rpm' },
  torque_pct:           { label: 'Actual Torque',               unit: '%' },
  driver_demand_pct:    { label: 'Driver Demand Torque',        unit: '%' },
  accel_pedal_pct:      { label: 'Accelerator Pedal Position',  unit: '%' },
  load_pct:             { label: 'Engine Load',                 unit: '%' },
  coolant_temp_c:       { label: 'Coolant Temperature',         unit: '°C' },
  oil_temp_c:           { label: 'Oil Temperature',             unit: '°C' },
  fuel_temp_c:          { label: 'Fuel Temperature',            unit: '°C' },
  oil_pressure_kpa:     { label: 'Oil Pressure',                unit: 'kPa' },
  coolant_pressure_kpa: { label: 'Coolant Pressure',            unit: 'kPa' },
  coolant_level_pct:    { label: 'Coolant Level',               unit: '%' },
  fuel_delivery_pressure_kpa: { label: 'Fuel Delivery Pressure', unit: 'kPa' },
  speed_kph:            { label: 'Vehicle Speed',               unit: 'km/h' },
  cruise_set_speed_kph: { label: 'Cruise Set Speed',            unit: 'km/h' },
  cruise_active:        { label: 'Cruise Control Active',       unit: '' },
  battery_voltage:      { label: 'Battery Voltage',             unit: 'V' },
  alternator_current_a: { label: 'Alternator Current',          unit: 'A' },
  fuel_rate_l_h:        { label: 'Fuel Rate',                   unit: 'L/h' },
  inst_fuel_economy_km_l:{ label: 'Inst. Fuel Economy',         unit: 'km/L' },
  fuel_level_pct:       { label: 'Fuel Level',                  unit: '%' },
  washer_fluid_low:     { label: 'Washer Fluid Low',            unit: '' },
};

// ============================================================
// Socket.IO
// ============================================================
const socket = io({ reconnectionDelay: 1000, reconnectionDelayMax: 5000 });

socket.on('connect', () => {
  state.connected = true;
  updateHeaderStatus();
  addLog('Socket connected.', 'info');
  fetchStatus();
});

socket.on('disconnect', () => {
  state.connected = false;
  updateHeaderStatus();
  addLog('Socket disconnected.', 'warn');
});

socket.on('live_data', (data) => {
  state.liveData = data;
  renderDashboardCards(data);
  renderLiveTable(data);
});

socket.on('dtc_update', (data) => {
  if (data.active)      state.dtcActive = data.active;
  if (data.prev_active) state.dtcPrev   = data.prev_active;
  renderDTCs();
  addLog(`DTC update: ${data.active ? data.active.length : 0} active, ${data.prev_active ? data.prev_active.length : 0} prev.`, 'warn');
});

// ============================================================
// Tab switching
// ============================================================
document.querySelectorAll('.tab-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const target = btn.dataset.tab;
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-' + target).classList.add('active');
  });
});

// ============================================================
// Header status
// ============================================================
function updateHeaderStatus() {
  const dot  = document.getElementById('hdr-dot');
  const lbl  = document.getElementById('hdr-status');
  const scConn = document.getElementById('sc-connection');
  const scMode = document.getElementById('sc-data-mode');

  dot.className = 'status-dot';
  if (!state.connected) {
    dot.classList.add('disconnected');
    lbl.textContent = 'OFFLINE';
    if (scConn) { scConn.textContent = 'DISCONNECTED'; scConn.style.color = 'var(--accent-red)'; }
  } else if (state.simulated) {
    dot.classList.add('simulated');
    lbl.textContent = 'SIMULATED';
    if (scConn) { scConn.textContent = 'SIMULATED'; scConn.style.color = 'var(--accent-amber)'; }
  } else {
    dot.classList.add('connected');
    lbl.textContent = 'ONLINE';
    if (scConn) { scConn.textContent = 'CONNECTED'; scConn.style.color = 'var(--accent-green)'; }
  }
  if (scMode) scMode.textContent = state.deviceMode.toUpperCase();
}

// Uptime clock
setInterval(() => {
  if (!state.connected) return;
  state.uptime = (Date.now() - state.serverStart) / 1000;
  const h = Math.floor(state.uptime / 3600);
  const m = Math.floor((state.uptime % 3600) / 60);
  const s = Math.floor(state.uptime % 60);
  const fmt = `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;
  const el1 = document.getElementById('hdr-uptime');
  const el2 = document.getElementById('sys-uptime');
  if (el1) el1.textContent = fmt;
  if (el2) el2.textContent = fmt;
}, 1000);

// ============================================================
// Status fetch
// ============================================================
async function fetchStatus() {
  try {
    const r = await fetch('/api/status');
    const d = await r.json();
    state.simulated  = d.simulated;
    state.deviceMode = d.device_mode;
    state.serverStart = Date.now() - (d.uptime * 1000);
    document.getElementById('sys-mode').textContent      = d.device_mode;
    document.getElementById('sys-connected').textContent = d.connected ? 'YES' : 'NO';
    document.getElementById('sys-simulated').textContent = d.simulated ? 'YES (simulation mode)' : 'NO';
    const engEl = document.getElementById('sc-engine-status');
    const engSub = document.getElementById('sc-engine-sub');
    if (d.connected) {
      engEl.textContent = 'ONLINE';
      engEl.style.color = d.simulated ? 'var(--accent-amber)' : 'var(--accent-green)';
      if (engSub) engSub.textContent = d.simulated ? 'SIMULATION MODE' : 'LIVE HARDWARE';
    }
    updateHeaderStatus();
  } catch(e) {
    addLog('Status fetch failed: ' + e.message, 'error');
  }
}

// ============================================================
// Dashboard cards
// ============================================================
function renderDashboardCards(data) {
  const now = new Date().toLocaleTimeString();
  const tsEl = document.getElementById('dash-update-ts');
  if (tsEl) tsEl.textContent = 'Updated ' + now;

  for (const [key, meta] of Object.entries(LIVE_META)) {
    const entry = data[key];
    if (!entry) continue;
    const val = entry.value;
    if (val === null || val === undefined) continue;

    const el = document.getElementById(meta.elId);
    const ageEl = document.getElementById(meta.ageId);
    const cardEl = document.getElementById(meta.cardId);

    const displayVal = typeof val === 'number' ? formatNum(val, key) : String(val);

    if (el) {
      const oldVal = el.textContent;
      el.textContent = displayVal;
      if (oldVal !== displayVal && oldVal !== '—') {
        el.classList.add('flash-val');
        setTimeout(() => el.classList.remove('flash-val'), 400);
        if (cardEl) {
          cardEl.classList.add('updated');
          setTimeout(() => cardEl.classList.remove('updated'), 600);
        }
      }
    }

    if (ageEl && entry.updated) {
      const ageMs = (Date.now() / 1000) - entry.updated;
      ageEl.textContent = ageMs < 2 ? 'just now' : Math.round(ageMs) + 's ago';
    }

    // RPM bar
    if (key === 'rpm' && typeof val === 'number') {
      const bar = document.getElementById('rpm-bar');
      if (bar) {
        const pct = Math.min(100, (val / 2200) * 100);
        bar.style.width = pct + '%';
        bar.className = 'rpm-bar';
        if (val > 1900) bar.classList.add('redline');
        else if (val > 1400) bar.classList.add('high');
      }
      const engEl = document.getElementById('sc-engine-status');
      const engSub = document.getElementById('sc-engine-sub');
      if (engEl && val > 400) {
        engEl.textContent = 'RUNNING';
        if (engSub) engSub.textContent = Math.round(val) + ' RPM';
      } else if (engEl && val <= 400) {
        engEl.textContent = 'STOPPED';
        if (engSub) engSub.textContent = '0 RPM';
      }
    }
  }
}

function formatNum(val, key) {
  if (key === 'battery_voltage') return val.toFixed(1);
  if (key === 'fuel_rate_l_h')   return val.toFixed(2);
  if (key === 'speed_kph')       return val.toFixed(1);
  if (key === 'coolant_temp_c')  return Math.round(val);
  if (key === 'rpm')             return Math.round(val);
  if (key === 'load_pct')        return Math.round(val);
  if (key === 'fuel_level_pct')  return val.toFixed(1);
  return typeof val === 'number' ? (Number.isInteger(val) ? val : val.toFixed(1)) : val;
}

// ============================================================
// Live Data Table
// ============================================================
function renderLiveTable(data) {
  const tbody = document.getElementById('live-table-body');
  if (!tbody) return;
  const rows = [];
  for (const [key, meta] of Object.entries(ALL_PARAM_LABELS)) {
    const entry = data[key];
    const val = entry ? entry.value : null;
    let displayVal = '—';
    if (val !== null && val !== undefined) {
      displayVal = typeof val === 'boolean'
        ? (val ? 'YES' : 'NO')
        : (typeof val === 'number' ? (Number.isInteger(val) ? val : val.toFixed(3)) : String(val));
    }
    let updStr = '—';
    if (entry && entry.updated) {
      const ageMs = (Date.now() / 1000) - entry.updated;
      updStr = ageMs < 2 ? 'just now' : Math.round(ageMs) + 's ago';
    }
    rows.push(`<tr>
      <td>${meta.label}</td>
      <td class="val-cell">${displayVal}</td>
      <td class="unit-cell">${meta.unit}</td>
      <td style="color:var(--text-dim);font-size:11px;">${updStr}</td>
    </tr>`);
  }
  const tsEl = document.getElementById('live-table-ts');
  if (tsEl) tsEl.textContent = 'Updated ' + new Date().toLocaleTimeString();
  tbody.innerHTML = rows.join('');
}

// ============================================================
// DTC functions
// ============================================================
async function readDTCs() {
  addLog('Reading DTCs from ECM...', 'info');
  showToast('Reading DTCs...');
  try {
    const r = await fetch('/api/dtcs');
    const d = await r.json();
    state.dtcActive = d.active || [];
    state.dtcPrev   = d.prev_active || [];
    renderDTCs();
    showToast(`DTCs read: ${state.dtcActive.length} active, ${state.dtcPrev.length} prev-active.`);
    addLog(`DTCs: ${state.dtcActive.length} active, ${state.dtcPrev.length} prev-active.`, 'info');
  } catch(e) {
    showToast('DTC read failed: ' + e.message);
    addLog('DTC read error: ' + e.message, 'error');
  }
}

function renderDTCs() {
  renderDTCSection('dm1-section', state.dtcActive,  'NO ACTIVE FAULT CODES DETECTED');
  renderDTCSection('dm2-section', state.dtcPrev,    'NO PREVIOUSLY ACTIVE FAULT CODES');
}

function renderDTCSection(containerId, dtcs, emptyMsg) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!dtcs || dtcs.length === 0) {
    el.innerHTML = `<div class="dtc-empty">${emptyMsg}</div>`;
    return;
  }
  const rows = dtcs.map(dtc => `
    <tr>
      <td style="color:var(--accent-cyan);font-weight:600;">${dtc.spn || '—'}</td>
      <td>${dtc.fmi !== undefined ? dtc.fmi : '—'}</td>
      <td>${dtc.oc || 0}</td>
      <td style="max-width:340px;">${escHtml(dtc.spn_description || '—')}</td>
      <td style="font-size:11px;color:var(--text-dim);">${escHtml(dtc.fmi_description || '—')}</td>
      <td><span class="lamp-badge lamp-${dtc.lamp || 'none'}">${(dtc.lamp || 'none').replace('_',' ')}</span></td>
    </tr>
  `).join('');
  el.innerHTML = `
    <table class="dtc-table">
      <thead>
        <tr>
          <th>SPN</th><th>FMI</th><th>OC</th><th>Description</th><th>Failure Mode</th><th>Lamp</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;
}

// ============================================================
// Confirm modal
// ============================================================
let _pendingAction = null;

function confirmClear(type) {
  _pendingAction = type;
  const title = document.getElementById('modal-title');
  const body  = document.getElementById('modal-body');
  const btn   = document.getElementById('modal-confirm-btn');
  if (type === 'active') {
    title.textContent = 'CLEAR ACTIVE DTCs';
    body.textContent  = 'This will send a DM11 broadcast to the ECM to erase all active diagnostic trouble codes. This operation cannot be undone. Proceed?';
    btn.className = 'btn btn-red';
  } else {
    title.textContent = 'CLEAR PREV-ACTIVE DTCs';
    body.textContent  = 'This will send a DM3 broadcast to erase all previously active diagnostic trouble codes. Proceed?';
    btn.className = 'btn btn-amber';
  }
  document.getElementById('modal-overlay').classList.add('open');
}

document.getElementById('modal-confirm-btn').addEventListener('click', async () => {
  closeModal();
  const type = _pendingAction;
  _pendingAction = null;
  if (!type) return;

  const url = type === 'active' ? '/api/dtcs/clear/active' : '/api/dtcs/clear/prev';
  try {
    const r = await fetch(url, { method: 'POST' });
    const d = await r.json();
    if (d.success) {
      showToast('DTCs cleared successfully.');
      addLog(`${type === 'active' ? 'Active' : 'Prev-active'} DTCs cleared.`, 'info');
      if (type === 'active') { state.dtcActive = []; }
      else                   { state.dtcPrev = []; }
      renderDTCs();
    } else {
      showToast('Clear operation failed.');
      addLog('DTC clear failed.', 'error');
    }
  } catch(e) {
    showToast('Error: ' + e.message);
    addLog('DTC clear error: ' + e.message, 'error');
  }
});

function closeModal() {
  document.getElementById('modal-overlay').classList.remove('open');
}
document.getElementById('modal-overlay').addEventListener('click', (e) => {
  if (e.target === document.getElementById('modal-overlay')) closeModal();
});

// ============================================================
// Toast
// ============================================================
let _toastTimer = null;
function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('visible');
  if (_toastTimer) clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.classList.remove('visible'), 3500);
}

// ============================================================
// Log
// ============================================================
function addLog(msg, level) {
  const ts = new Date().toLocaleTimeString();
  state.logLines.push({ ts, msg, level: level || 'info' });
  if (state.logLines.length > state.maxLogLines) state.logLines.shift();
  const viewer = document.getElementById('log-viewer');
  if (!viewer) return;
  const div = document.createElement('div');
  div.className = 'log-line ' + (level || 'info');
  div.textContent = `[${ts}] ${msg}`;
  viewer.appendChild(div);
  if (state.logLines.length > state.maxLogLines) {
    viewer.removeChild(viewer.firstChild);
  }
  viewer.scrollTop = viewer.scrollHeight;
}

function clearLog() {
  state.logLines = [];
  const viewer = document.getElementById('log-viewer');
  if (viewer) viewer.innerHTML = '';
}

// ============================================================
// Init
// ============================================================
window.addEventListener('load', () => {
  fetchStatus();
  // Load DTCs on startup (after a short delay for server readiness)
  setTimeout(readDTCs, 1200);
  addLog('DrewLinq Mac Bridge UI loaded.', 'info');
});

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# DiagnosticServer
# ---------------------------------------------------------------------------

class DiagnosticServer:
    """
    Flask + SocketIO diagnostic web server.
    Serves the dark UI and exposes REST + WebSocket APIs.
    """

    def __init__(
        self,
        config: dict,
        bridge,
        dtc_reader,
        live_stream,
        simulated: bool = False,
    ) -> None:
        self._config = config
        self._bridge = bridge
        self._dtc_reader = dtc_reader
        self._live_stream = live_stream
        self._simulated = simulated
        self._start_time = time.time()
        self._channel = None  # set by main.py after PassThruConnect

        self.app = Flask(__name__)
        self.app.config["SECRET_KEY"] = "drewlinq-mac-bridge-secret-2026"
        self.socketio = SocketIO(
            self.app,
            async_mode="eventlet",
            cors_allowed_origins="*",
            logger=False,
            engineio_logger=False,
        )

        self._register_routes()
        self._register_socket_events()
        self._start_push_thread()

    # -----------------------------------------------------------------------
    # Routes
    # -----------------------------------------------------------------------

    def _register_routes(self) -> None:
        app = self.app

        @app.route("/")
        def index():
            return _HTML, 200, {"Content-Type": "text/html; charset=utf-8"}

        @app.route("/api/status")
        def api_status():
            return jsonify({
                "connected": True,
                "simulated": self._simulated,
                "device_mode": self._bridge._usb.get_mode() if self._bridge else "unknown",
                "uptime": round(time.time() - self._start_time, 1),
            })

        @app.route("/api/dtcs")
        def api_dtcs():
            ch = self._channel
            active = self._dtc_reader.request_dm1(ch) if ch else []
            prev   = self._dtc_reader.request_dm2(ch) if ch else []
            return jsonify({"active": active, "prev_active": prev})

        @app.route("/api/dtcs/clear/active", methods=["POST"])
        def api_clear_active():
            ch = self._channel
            ok = self._dtc_reader.clear_active_dtcs(ch) if ch else self._simulated
            return jsonify({"success": bool(ok)})

        @app.route("/api/dtcs/clear/prev", methods=["POST"])
        def api_clear_prev():
            ch = self._channel
            ok = self._dtc_reader.clear_prev_active_dtcs(ch) if ch else self._simulated
            return jsonify({"success": bool(ok)})

        @app.route("/api/live")
        def api_live():
            return jsonify(self._live_stream.get_current_data())

        @app.route("/api/oem_profiles")
        def api_oem_profiles():
            profiles = []
            for key in list_profiles():
                p = get_profile(key)
                profiles.append({
                    "key": key,
                    "name": p.get("name", key),
                    "manufacturer": p.get("manufacturer", ""),
                    "engine_models": p.get("engine_models", []),
                    "can_bitrate": p.get("can_bitrate", 250000),
                    "protocols": p.get("supported_protocols", []),
                })
            return jsonify(profiles)

    # -----------------------------------------------------------------------
    # Socket events
    # -----------------------------------------------------------------------

    def _register_socket_events(self) -> None:
        sio = self.socketio

        @sio.on("connect")
        def on_connect():
            log.debug(f"SocketIO client connected: {request.sid}")

        @sio.on("disconnect")
        def on_disconnect():
            log.debug(f"SocketIO client disconnected: {request.sid}")

        @sio.on("request_dtcs")
        def on_request_dtcs():
            ch = self._channel
            active = self._dtc_reader.request_dm1(ch) if ch else []
            prev   = self._dtc_reader.request_dm2(ch) if ch else []
            emit("dtc_update", {"active": active, "prev_active": prev})

    # -----------------------------------------------------------------------
    # Live data push thread
    # -----------------------------------------------------------------------

    def _start_push_thread(self) -> None:
        """Start the background thread that pushes live_data events."""
        rate_ms = int(
            self._config.get("ui", {}).get("live_data_push_interval_ms", 100)
        )

        def push_loop():
            while True:
                try:
                    data = self._live_stream.get_current_data()
                    if data:
                        self.socketio.emit("live_data", data)
                except Exception as exc:
                    log.debug(f"live_data push error: {exc}")
                eventlet.sleep(rate_ms / 1000.0)

        self.socketio.start_background_task(push_loop)

    # -----------------------------------------------------------------------
    # Run
    # -----------------------------------------------------------------------

    def set_channel(self, channel) -> None:
        """Set the J2534 channel used for DTC requests."""
        self._channel = channel

    def run(
        self,
        host: str = "127.0.0.1",
        port: int = 5000,
        auto_open: bool = True,
    ) -> None:
        """
        Start the Flask + SocketIO server.

        Args:
            host:      Bind host.
            port:      Bind port.
            auto_open: Not used here (main.py handles browser open via Timer).
        """
        log.info(
            f"Starting DiagnosticServer at http://{host}:{port}/ "
            f"(simulated={self._simulated})"
        )
        self.socketio.run(
            self.app,
            host=host,
            port=port,
            debug=False,
            use_reloader=False,
        )
