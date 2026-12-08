"""Read the Ethernet link state of the robot controller from the host kernel.

When robot feedback stops, the link state tells two faults apart:

- No carrier: the controller is off, or the cable is out.
- Carrier, but no ARP reply: the controller hardware keeps the link, but its
  network stack does not run. The controller is hung, and it does not reset
  itself. Only a power cycle recovers it.

The check reads only kernel tables (`/proc/net/route`, `/proc/net/arp` and
`/sys/class/net/<interface>/carrier`). It sends nothing to the controller. The
feedback reader reconnects after a lost connection, and that traffic makes the
kernel ask for the controller's ARP reply.
"""

import ipaddress
import socket
import struct
from dataclasses import dataclass
from pathlib import Path

# /proc/net/arp flag of a resolved entry (ATF_COM).
_ATF_COM = 0x2


@dataclass(frozen=True)
class LinkState:
    interface: str | None
    # True, False, or None when the kernel does not tell.
    carrier: bool | None
    # "resolved", "unresolved" (the kernel asked and got no reply), or "unknown".
    arp: str

    @property
    def hung(self):
        """Link up, and no ARP reply: the controller does not run its network stack."""
        return self.carrier is True and self.arp == "unresolved"

    @property
    def down(self):
        return self.carrier is False

    def as_dict(self):
        return {
            "interface": self.interface,
            "carrier": self.carrier,
            "arp": self.arp,
            "hung": self.hung,
        }


HUNG_MESSAGE = (
    "Controller hung: link up, no ARP reply. Power cycle needed. "
    "Switch the controller off and on, then start sync and click Recover."
)


def down_message(interface):
    where = f" on {interface}" if interface else ""
    return (
        f"Controller link down: no Ethernet carrier{where}. "
        "Check the controller power and the cable."
    )


def _read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return None


def _route_interface(host, route_text):
    """Return the interface of the most specific IPv4 route to host."""
    try:
        address = int(ipaddress.IPv4Address(host))
    except ValueError:
        return None
    best = None
    for line in route_text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 8:
            continue
        try:
            # The kernel prints the in-memory (network order) word in host order.
            destination = _route_word(fields[1])
            mask = _route_word(fields[7])
        except (ValueError, struct.error):
            continue
        if address & mask == destination and (best is None or mask > best[0]):
            best = (mask, fields[0])
    return best[1] if best else None


def _route_word(text):
    return int(ipaddress.IPv4Address(socket.inet_ntoa(struct.pack("=I", int(text, 16)))))


def _arp_state(host, arp_text):
    for line in arp_text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 6 or fields[0] != host:
            continue
        try:
            flags = int(fields[2], 16)
        except ValueError:
            return "unknown", fields[5]
        return ("resolved" if flags & _ATF_COM else "unresolved"), fields[5]
    return "unknown", None


def probe(host, *, proc="/proc/net", sys_net="/sys/class/net"):
    """Return the LinkState of host. Never raises for missing or odd kernel files."""
    if not _is_ipv4(host):
        # The panel sets the controller by IPv4 address. A name would need a DNS call here.
        return LinkState(None, None, "unknown")
    arp_text = _read(f"{proc}/arp") or ""
    arp, interface = _arp_state(host, arp_text)
    if interface is None:
        interface = _route_interface(host, _read(f"{proc}/route") or "")
    carrier = None
    if interface:
        value = (_read(f"{sys_net}/{interface}/carrier") or "").strip()
        carrier = {"1": True, "0": False}.get(value)
    return LinkState(interface, carrier, arp)


def _is_ipv4(host):
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return True
