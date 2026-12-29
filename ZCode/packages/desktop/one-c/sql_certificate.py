"""Early SQL Server certificate check for the connection button, without a login."""

import socket
import ssl
import struct
from time import monotonic

import reader_processes
import server_database


# MS-TDS 2.2.6.5. Two PRELOGIN options, VERSION (6 bytes) and ENCRYPT_ON (1 byte).
_PRELOGIN = bytes.fromhex("00 000b 0006 01 0011 0001 ff 100000000000 01")
_HEADER = struct.Struct("!BBHHBB")


def _send(connection, payload):
    connection.sendall(_HEADER.pack(0x12, 1, _HEADER.size + len(payload), 0, 1, 0) + payload)


def _receive(connection, count, deadline):
    data = bytearray()
    while len(data) < count:
        reader_processes.check_batch()
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        connection.settimeout(remaining)
        chunk = connection.recv(count - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return data


def _packet(connection, deadline):
    header = _receive(connection, _HEADER.size, deadline)
    kind, _, size, *_ = _HEADER.unpack(header)
    if kind not in (0x04, 0x12) or size <= _HEADER.size:
        raise EOFError
    return _receive(connection, size - _HEADER.size, deadline)


def untrusted(server):
    # A named instance needs discovery. Leave that, and inconclusive handshakes, to the reader.
    host, port, instance = server_database.server_address(server_database.SQL_SERVER, server)
    if instance and port is None:
        return False
    try:
        deadline = monotonic() + 2
        with socket.create_connection((host, port or 1433), timeout=2) as connection:
            _send(connection, _PRELOGIN)
            _packet(connection, deadline)
            incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
            tls = ssl.create_default_context().wrap_bio(incoming, outgoing, server_hostname=host)
            # TDS 7.x wraps SSL handshake data in PRELOGIN packets. No LOGIN7 is ever sent.
            for _ in range(16):
                try:
                    tls.do_handshake()
                    break
                except ssl.SSLWantReadError:
                    if outgoing.pending:
                        _send(connection, outgoing.read())
                    incoming.write(_packet(connection, deadline))
    except ssl.SSLCertVerificationError:
        return True
    except (OSError, EOFError, ValueError, OverflowError):
        pass
    return False
