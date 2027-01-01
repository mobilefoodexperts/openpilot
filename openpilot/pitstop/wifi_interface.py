"""wifi_interface.py add|del <name>: a second Wi-Fi interface of type AP on the comma's chip. Needs root. AGNOS has no iw, so nl80211 by hand."""
import socket
import struct
import sys

GENL_ID_CTRL, CTRL_GETFAMILY, ATTR_FAMILY_ID, ATTR_FAMILY_NAME = 16, 3, 1, 2
NEW_INTERFACE, DEL_INTERFACE = 7, 8
ATTR_IFINDEX, ATTR_IFNAME, ATTR_IFTYPE, TYPE_AP = 3, 4, 5, 3
REQUEST, ACK = 1, 4


def attr(kind: int, value: bytes) -> bytes:
  return struct.pack("HH", 4 + len(value), kind) + value + b"\0" * (-len(value) % 4)


def attrs(data: bytes) -> dict[int, bytes]:
  out, i = {}, 0
  while i + 4 <= len(data):
    n, kind = struct.unpack_from("HH", data, i)
    if n < 4:
      break
    out[kind & 0x3fff] = data[i + 4:i + n]
    i += (n + 3) & ~3
  return out


def message(family: int, command: int, flags: int, payload: bytes) -> bytes:
  body = struct.pack("BBH", command, 1, 0) + payload
  return struct.pack("IHHII", 16 + len(body), family, flags, 1, 0) + body


def main(action: str, name: str) -> int:
  with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16) as s:
    s.bind((0, 0))
    s.settimeout(3)
    s.send(message(GENL_ID_CTRL, CTRL_GETFAMILY, REQUEST, attr(ATTR_FAMILY_NAME, b"nl80211\0")))
    family = struct.unpack("H", attrs(s.recv(65536)[20:])[ATTR_FAMILY_ID])[0]
    index = attr(ATTR_IFINDEX, struct.pack("I", socket.if_nametoindex("wlan0" if action == "add" else name)))
    more = attr(ATTR_IFNAME, name.encode() + b"\0") + attr(ATTR_IFTYPE, struct.pack("I", TYPE_AP)) if action == "add" else b""
    s.send(message(family, NEW_INTERFACE if action == "add" else DEL_INTERFACE, REQUEST | ACK, index + more))
    data = s.recv(65536)
    kind = struct.unpack_from("H", data, 4)[0]
    return -struct.unpack_from("i", data, 16)[0] if kind == 2 else 0


if __name__ == "__main__":
  sys.exit(main(sys.argv[1], sys.argv[2]) and 1)
