#!/usr/bin/env python3
"""
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
Diesel Diagnostic Platform for Drew Technologies DrewLinq J2534 PassThru
"""

import os
import sys
import threading
import webbrowser

import click
import yaml

# Ensure the project root is on the path so src.* imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.utils.logger import setup_logger
from src.utils.device_scanner import print_scan_results
from src.usb_interface import DrewLinqUSB
from src.j2534_bridge import J2534Bridge, J1939
from src.protocols.j1939 import J1939Parser
from src.protocols.j1708 import J1708Parser
from src.diagnostics.dtc_reader import DTCReader
from src.diagnostics.live_data import LiveDataStream
from src.ui.server import DiagnosticServer

# ---------------------------------------------------------------------------
# Version
# ---------------------------------------------------------------------------
__version__ = "1.0.0"
__author__ = "D. Wesley Middleton"

# ---------------------------------------------------------------------------
# ASCII Art Banner
# ---------------------------------------------------------------------------
BANNER = r"""
  ____  ____  _______        ___    ___ _   _  ___
 |  _ \|  _ \| ____\ \      / / |  |_ _| \ | |/ _ \
 | | | | |_) |  _|  \ \ /\ / /| |   | ||  \| | | | |
 | |_| |  _ <| |___  \ V  V / | |___| || |\  | |_| |
 |____/|_| \_\_____|  \_/\_/  |_____|___|_| \_|\__\_\

  MAC BRIDGE  |  Digital Damage  |  D. Wesley Middleton
  Diesel Diagnostic Platform  |  v{version}  |  MIT © 2026
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_config(config_path: str) -> dict:
    """Load YAML config file."""
    with open(config_path, "r") as f:
        return yaml.safe_load(f) or {}


def _print_banner(version: str) -> None:
    """Print ASCII art banner."""
    try:
        from rich.console import Console
        console = Console()
        console.print(
            BANNER.format(version=version),
            style="bold green",
            highlight=False,
        )
    except ImportError:
        print(BANNER.format(version=version))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

@click.command()
@click.option("--port",        default=None,  type=int,  help="Web UI port (default: config value / 5000)")
@click.option("--host",        default=None,              help="Web UI host (default: 127.0.0.1)")
@click.option("--no-browser",  is_flag=True,              help="Don't auto-open the browser")
@click.option("--serial",      default=None,              help="Force serial port (e.g. /dev/tty.usbserial-0001)")
@click.option("--debug",       is_flag=True,              help="Enable DEBUG logging")
@click.option("--scan-only",   is_flag=True,              help="Scan for devices and exit")
@click.option("--simulate",    is_flag=True,              help="Force simulation mode (no hardware required)")
@click.option("--config",      default=None,              help="Path to settings YAML (default: config/settings.yaml)")
def main(port, host, no_browser, serial, debug, scan_only, simulate, config):
    """DrewLinq Mac Bridge — Diesel Diagnostic Platform."""

    # ------------------------------------------------------------------
    # 1. Load config
    # ------------------------------------------------------------------
    config_path = config or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "config", "settings.yaml"
    )
    try:
        cfg = _load_config(config_path)
    except FileNotFoundError:
        click.echo(f"[WARN] Config not found at {config_path}, using defaults.", err=True)
        cfg = {}

    device_cfg  = cfg.get("device", {})
    logging_cfg = cfg.get("logging", {})
    ui_cfg      = cfg.get("ui", {})
    diag_cfg    = cfg.get("diagnostics", {})
    proto_cfg   = cfg.get("protocols", {})

    # ------------------------------------------------------------------
    # 2. Setup logger
    # ------------------------------------------------------------------
    log_level = "DEBUG" if debug else logging_cfg.get("level", "INFO")
    log_dir   = logging_cfg.get("log_dir", "logs")
    raw_pkts  = logging_cfg.get("raw_packets", False)

    # Make log_dir relative to project root
    if not os.path.isabs(log_dir):
        log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), log_dir)

    log = setup_logger(level=log_level, raw_packets=raw_pkts, log_dir=log_dir)

    # ------------------------------------------------------------------
    # 3. Scan-only mode
    # ------------------------------------------------------------------
    if scan_only:
        print_scan_results()
        sys.exit(0)

    # ------------------------------------------------------------------
    # 4. Print banner
    # ------------------------------------------------------------------
    _print_banner(__version__)

    # ------------------------------------------------------------------
    # 5. Initialize USB interface
    # ------------------------------------------------------------------
    if serial:
        # Override with user-supplied serial port
        device_cfg = dict(device_cfg)
        device_cfg["serial_port"] = serial

    if simulate:
        # Pre-force simulate flag (will also happen automatically if no HW)
        log.warning(
            "[yellow]--simulate flag set: forcing SIMULATION MODE[/yellow]",
            extra={"markup": True},
        )
        # Patch the config so DrewLinqUSB skips real hardware attempts
        device_cfg = dict(device_cfg)
        device_cfg["_force_simulate"] = True

    usb = DrewLinqUSB(device_cfg)

    # If simulate flag was passed, skip hardware tries by pre-setting state
    if simulate:
        usb._simulated = True
        usb._connected = True
        usb._mode = "simulated"
        connected = True
    else:
        connected = usb.connect()

    if usb.get_mode() == "simulated":
        try:
            from rich.console import Console
            Console().print(
                "\n  [bold yellow]⚠  SIMULATION MODE[/bold yellow] — "
                "No hardware detected. Using synthetic data.\n",
                highlight=False,
            )
        except ImportError:
            print("\n  WARNING: SIMULATION MODE — No hardware detected. Using synthetic data.\n")
    else:
        log.info(f"DrewLinq device connected in [bold green]{usb.get_mode()}[/bold green] mode.",
                 extra={"markup": True})

    # ------------------------------------------------------------------
    # 6. Initialize J2534 Bridge
    # ------------------------------------------------------------------
    bridge = J2534Bridge(usb)
    device_id = bridge.PassThruOpen()

    can_bitrate = int(proto_cfg.get("can_bitrate", 250000))
    j1939_channel = bridge.PassThruConnect(
        device_id=device_id,
        protocol_id=J1939,
        flags=0,
        baud_rate=can_bitrate,
    )

    log.info(f"J1939 channel open: {j1939_channel}")

    # ------------------------------------------------------------------
    # 7. Initialize parsers
    # ------------------------------------------------------------------
    j1939_parser = J1939Parser()
    j1708_parser = J1708Parser()

    # ------------------------------------------------------------------
    # 8. Initialize diagnostics
    # ------------------------------------------------------------------
    dtc_reader  = DTCReader(bridge=bridge, parser=j1939_parser)
    live_stream = LiveDataStream(
        bridge=bridge,
        parser=j1939_parser,
        config=diag_cfg,
    )

    # ------------------------------------------------------------------
    # 9. Start live data stream
    # ------------------------------------------------------------------
    live_stream.start(j1939_channel)
    log.info("LiveDataStream started.")

    # ------------------------------------------------------------------
    # 10. Initialize web server
    # ------------------------------------------------------------------
    ui_port = port or ui_cfg.get("port", 5000)
    ui_host = host or ui_cfg.get("host", "127.0.0.1")
    auto_browser = (not no_browser) and ui_cfg.get("auto_open_browser", True)

    server = DiagnosticServer(
        config=cfg,
        bridge=bridge,
        dtc_reader=dtc_reader,
        live_stream=live_stream,
        simulated=usb.get_mode() == "simulated",
    )
    server.set_channel(j1939_channel)

    # ------------------------------------------------------------------
    # 11. Auto-open browser
    # ------------------------------------------------------------------
    if auto_browser:
        url = f"http://{ui_host}:{ui_port}/"
        log.info(f"Opening browser at {url} in 1.5s...")
        timer = threading.Timer(1.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()

    # ------------------------------------------------------------------
    # 12. Run Flask app (blocks until Ctrl+C)
    # ------------------------------------------------------------------
    log.info(
        f"[bold green]DrewLinq Mac Bridge[/bold green] running at "
        f"http://{ui_host}:{ui_port}/  (Ctrl+C to quit)",
        extra={"markup": True},
    )
    try:
        server.run(host=ui_host, port=ui_port, auto_open=auto_browser)
    except KeyboardInterrupt:
        log.info("Shutting down...")
    finally:
        live_stream.stop()
        bridge.PassThruClose(device_id)
        usb.disconnect()
        log.info("DrewLinq Mac Bridge shut down. Goodbye.")


if __name__ == "__main__":
    main()
