"""Absolute deadlines and exact HTTP framing for the private lab fixture."""
import http.client
import io
import socket
import time


def milliseconds():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000


def remaining(end):
    left = end - milliseconds()
    if left <= 0:
        raise TimeoutError("whole-probe deadline")
    return left / 1000


class Reader(io.RawIOBase):
    """Update the read budget even if the peer sends a byte at a time."""
    def __init__(self, stream, end):
        self.stream = stream
        self.end = end

    def readable(self):
        return True

    def makefile(self, mode):
        if mode != "rb":
            raise ValueError("read only")
        return io.BufferedReader(self)

    def readinto(self, target):
        self.stream.settimeout(remaining(self.end))
        return self.stream.recv_into(target)


def body(stream, expected, end):
    with http.client.HTTPResponse(Reader(stream, end)) as response:
        response.begin()
        lengths = response.headers.get_all("Content-Length")
        if (response.status != 200 or response.headers.defects or "Transfer-Encoding" in response.headers
                or lengths != [str(len(expected))] or response.read() != expected):
            return "BODY"
    remaining(end)
    return "OK"


def canary(context, port, expected):
    deadline = milliseconds() + 8500
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
        raw.settimeout(min(3, remaining(deadline)))
        raw.connect(("127.0.0.1", port))
        raw.settimeout(min(3, remaining(deadline)))
        with context.wrap_socket(raw, server_hostname="app.solo.test") as stream:
            stream.settimeout(remaining(deadline))
            stream.sendall(b"GET /canary HTTP/1.1\r\nHost: app.solo.test\r\nConnection: close\r\n\r\n")
            return body(stream, expected, deadline)


def ssh_failure(code, stderr):
    if code != 255:
        return {91: "IDENTITY", 70: "DOCKER", 71: "BOOT", 72: "IDENTITY", 73: "PORT",
                74: "NETWORK"}.get(code, "PROBE")
    error = stderr.lower()
    if any(word in error for word in (b"host key", b"host identification", b"known_hosts", b"no matching")):
        return "PIN"
    if any(word in error for word in (b"permission denied", b"authentication", b"private key", b"identity file")):
        return "AUTH"
    if any(word in error for word in (b"connection refused", b"connection reset", b"connection timed out",
                                      b"connection closed", b"closed by", b"broken pipe", b"timed out")):
        return "SSH"
    return "PROBE"
