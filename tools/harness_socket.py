"""Connect to the recovery harness through the selected phone's USB interface."""
import os
from pathlib import Path
import socket


def interface_for_port(port, usb=Path("/sys/bus/usb/devices")):
    device = (usb / port).resolve(strict=True)
    identity = tuple((device / field).read_text().strip() for field in ("idVendor", "idProduct"))
    if identity != ("1209", "a528"):
        raise OSError(f"{port} does not contain the kernel test harness")
    interfaces = list(device.glob(f"{port}:*/net/*"))
    if len(interfaces) != 1:
        raise OSError(f"expected one USB network interface on {port}, found {len(interfaces)}")
    return interfaces[0].name


def connect_harness():
    host = os.environ.get("TSH_IP", "172.16.42.1")
    port = os.environ.get("TSH_USB_PORT")
    if port is None:
        return socket.create_connection((host, 23), timeout=5)
    if Path(port).name != port or not port:
        raise ValueError("TSH_USB_PORT must be a USB port name")
    interface = interface_for_port(port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(5)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, os.fsencode(interface) + b"\0")
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_DONTROUTE, 1)
        sock.connect((host, 23))
    except BaseException:
        sock.close()
        raise
    return sock
