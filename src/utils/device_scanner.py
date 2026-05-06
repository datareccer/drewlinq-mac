"""
USB and serial port device scanner for DrewLinq hardware detection.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import sys
from typing import Optional

try:
    import usb.core
    import usb.util
    _USB_AVAILABLE = True
except ImportError:
    _USB_AVAILABLE = False

try:
    import serial.tools.list_ports
    _SERIAL_AVAILABLE = True
except ImportError:
    _SERIAL_AVAILABLE = False

from rich.console import Console
from rich.table import Table
from rich.text import Text

# Known Vendor IDs associated with DrewLinq / compatible J2534 adapters
# Drew Technologies, SiLabs CP210x, CH340/CH341, Prolific PL2303, FTDI
DREWLINQ_VIDS = [0x0815, 0x10C4, 0x1A86, 0x067B, 0x0403]

_VID_NAMES = {
    0x0815: "Drew Technologies",
    0x10C4: "Silicon Labs (CP210x)",
    0x1A86: "QinHeng Electronics (CH340/341)",
    0x067B: "Prolific Technology (PL2303)",
    0x0403: "FTDI",
}

_console = Console()


def _safe_str(val) -> str:
    """Return string representation of a USB descriptor, or empty string on error."""
    try:
        if val is None:
            return ""
        return str(val)
    except Exception:
        return ""


def scan_usb_devices() -> list:
    """
    Scan all connected USB devices.

    Returns:
        List of dicts with keys: vid, pid, manufacturer, product, serial,
        vid_hex, pid_hex, likely_drewlinq.
    """
    results = []
    if not _USB_AVAILABLE:
        return results

    try:
        devices = usb.core.find(find_all=True)
        if devices is None:
            return results

        for dev in devices:
            try:
                vid = dev.idVendor
                pid = dev.idProduct

                manufacturer = ""
                product = ""
                serial = ""

                try:
                    if dev.iManufacturer:
                        manufacturer = usb.util.get_string(dev, dev.iManufacturer)
                except Exception:
                    pass

                try:
                    if dev.iProduct:
                        product = usb.util.get_string(dev, dev.iProduct)
                except Exception:
                    pass

                try:
                    if dev.iSerialNumber:
                        serial = usb.util.get_string(dev, dev.iSerialNumber)
                except Exception:
                    pass

                entry = {
                    "vid": vid,
                    "pid": pid,
                    "vid_hex": f"0x{vid:04X}",
                    "pid_hex": f"0x{pid:04X}",
                    "manufacturer": manufacturer or _safe_str(getattr(dev, "manufacturer", "")),
                    "product": product or _safe_str(getattr(dev, "product", "")),
                    "serial": serial or _safe_str(getattr(dev, "serial_number", "")),
                    "likely_drewlinq": is_likely_drewlinq(dev),
                }
                results.append(entry)
            except Exception:
                pass

    except Exception as exc:
        _console.print(f"[yellow]USB scan warning:[/yellow] {exc}")

    return results


def is_likely_drewlinq(device) -> bool:
    """
    Return True if the USB device's VID is in the known DrewLinq/J2534 VID list.

    Args:
        device: usb.core.Device or dict with 'vid' key.
    """
    if isinstance(device, dict):
        vid = device.get("vid", 0)
    else:
        try:
            vid = device.idVendor
        except Exception:
            return False
    return vid in DREWLINQ_VIDS


def scan_serial_ports() -> list:
    """
    Scan all available serial/COM ports.

    Returns:
        List of dicts with keys: port, description, hwid.
    """
    results = []
    if not _SERIAL_AVAILABLE:
        return results

    try:
        for port_info in serial.tools.list_ports.comports():
            results.append({
                "port": port_info.device,
                "description": port_info.description or "",
                "hwid": port_info.hwid or "",
                "vid": port_info.vid,
                "pid": port_info.pid,
                "manufacturer": port_info.manufacturer or "",
                "product": port_info.product or "",
                "serial_number": port_info.serial_number or "",
            })
    except Exception as exc:
        _console.print(f"[yellow]Serial scan warning:[/yellow] {exc}")

    return results


def print_scan_results() -> None:
    """
    Print a Rich-formatted table of all USB and serial devices,
    highlighting likely DrewLinq entries.
    """
    _console.print()
    _console.print(
        "[bold green]DrewLinq Mac Bridge — Device Scanner[/bold green]",
        justify="center",
    )
    _console.print("[dim]Scanning USB and serial ports...[/dim]")
    _console.print()

    # --- USB devices table ---
    usb_devices = scan_usb_devices()

    usb_table = Table(
        title="[bold cyan]USB Devices[/bold cyan]",
        show_header=True,
        header_style="bold green",
        border_style="dim green",
        show_lines=True,
    )
    usb_table.add_column("VID", style="cyan", width=8)
    usb_table.add_column("PID", style="cyan", width=8)
    usb_table.add_column("Manufacturer", style="white", width=30)
    usb_table.add_column("Product", style="white", width=30)
    usb_table.add_column("Serial", style="dim white", width=20)
    usb_table.add_column("DrewLinq?", style="white", width=12)

    if not usb_devices:
        usb_table.add_row(
            "[dim]—[/dim]", "[dim]—[/dim]",
            "[dim]No USB devices found or pyusb not available[/dim]",
            "", "", "",
        )
    else:
        for dev in usb_devices:
            flag = "[bold green]YES ★[/bold green]" if dev["likely_drewlinq"] else "[dim]no[/dim]"
            vid_str = f"[bold green]{dev['vid_hex']}[/bold green]" if dev["likely_drewlinq"] else dev["vid_hex"]
            usb_table.add_row(
                vid_str,
                dev["pid_hex"],
                dev["manufacturer"] or "[dim]—[/dim]",
                dev["product"] or "[dim]—[/dim]",
                dev["serial"] or "[dim]—[/dim]",
                flag,
            )

    _console.print(usb_table)
    _console.print()

    # --- Serial ports table ---
    serial_ports = scan_serial_ports()

    serial_table = Table(
        title="[bold cyan]Serial / CDC-ACM Ports[/bold cyan]",
        show_header=True,
        header_style="bold green",
        border_style="dim green",
        show_lines=True,
    )
    serial_table.add_column("Port", style="cyan", width=16)
    serial_table.add_column("Description", style="white", width=40)
    serial_table.add_column("HWID", style="dim white", width=40)

    if not serial_ports:
        serial_table.add_row(
            "[dim]—[/dim]",
            "[dim]No serial ports found or pyserial not available[/dim]",
            "",
        )
    else:
        for port in serial_ports:
            serial_table.add_row(
                port["port"],
                port["description"] or "[dim]—[/dim]",
                port["hwid"] or "[dim]—[/dim]",
            )

    _console.print(serial_table)
    _console.print()

    # Summary
    likely = [d for d in usb_devices if d["likely_drewlinq"]]
    if likely:
        _console.print(
            f"[bold green]Found {len(likely)} likely DrewLinq device(s):[/bold green]"
        )
        for d in likely:
            vid_name = _VID_NAMES.get(d["vid"], "Unknown")
            _console.print(
                f"  • VID={d['vid_hex']} PID={d['pid_hex']} "
                f"[cyan]{vid_name}[/cyan] — {d['product'] or d['manufacturer'] or 'Unknown'}"
            )
    else:
        _console.print(
            "[yellow]No likely DrewLinq devices found. "
            "Connect the DrewLinq J2534 adapter or use --simulate.[/yellow]"
        )
    _console.print()


if __name__ == "__main__":
    print_scan_results()
