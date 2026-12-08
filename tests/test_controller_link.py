import pytest

from mg400.controller_link import HUNG_MESSAGE, LinkState, down_message, probe

ROUTE = (
    "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
    "wlan0\t00000000\t0100190A\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
    "eth1\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n"
)
ARP_HEAD = "IP address       HW type     Flags       HW address            Mask     Device\n"


def tables(tmp_path, arp_rows="", carrier="1"):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "route").write_text(ROUTE)
    (proc / "arp").write_text(ARP_HEAD + arp_rows)
    net = tmp_path / "net" / "eth1"
    net.mkdir(parents=True)
    if carrier is not None:
        (net / "carrier").write_text(carrier + "\n")
    return {"proc": str(proc), "sys_net": str(tmp_path / "net")}


def test_link_up_without_arp_reply_is_hung(tmp_path):
    rows = "192.168.1.6      0x1         0x0         00:00:00:00:00:00     *        eth1\n"
    state = probe("192.168.1.6", **tables(tmp_path, rows))
    assert state == LinkState("eth1", True, "unresolved")
    assert state.hung and not state.down
    assert state.as_dict() == {
        "interface": "eth1",
        "carrier": True,
        "arp": "unresolved",
        "hung": True,
    }


def test_resolved_arp_is_not_hung(tmp_path):
    rows = "192.168.1.6      0x1         0x2         aa:bb:cc:dd:ee:ff     *        eth1\n"
    state = probe("192.168.1.6", **tables(tmp_path, rows))
    assert state == LinkState("eth1", True, "resolved")
    assert not state.hung


def test_missing_arp_entry_uses_the_route_and_stays_unknown(tmp_path):
    state = probe("192.168.1.6", **tables(tmp_path))
    assert state == LinkState("eth1", True, "unknown")
    assert not state.hung


def test_no_carrier_is_a_down_link_not_a_hang(tmp_path):
    rows = "192.168.1.6      0x1         0x0         00:00:00:00:00:00     *        eth1\n"
    state = probe("192.168.1.6", **tables(tmp_path, rows, carrier="0"))
    assert state.down and not state.hung
    assert "eth1" in down_message(state.interface)


@pytest.mark.parametrize("host", ["robot.test", "not an address"])
def test_names_and_missing_tables_give_an_unknown_state(tmp_path, host):
    assert probe(host, proc=str(tmp_path), sys_net=str(tmp_path)) == LinkState(
        None, None, "unknown"
    )
    assert probe("192.168.1.6", proc=str(tmp_path), sys_net=str(tmp_path)) == LinkState(
        None, None, "unknown"
    )


def test_unreadable_carrier_is_unknown(tmp_path):
    state = probe("192.168.1.6", **tables(tmp_path, carrier=None))
    assert state.carrier is None and not state.hung and not state.down


def test_hung_message_says_power_cycle():
    assert HUNG_MESSAGE.startswith("Controller hung: link up, no ARP reply. Power cycle needed.")
