"""The network KISS TNC server: frames heard go to every program in the local network; what the programs send is
dropped ("rx") or transmitted ("full", where the app does nothing else)."""

import argparse
import asyncio
import pathlib
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from aprs_kiss_core import kissserver  # noqa: E402
from aprs_kiss_core.ax25 import Address, Frame, KissDecoder, kiss_frame  # noqa: E402
from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.engine import Engine  # noqa: E402
from tests.fake_tnc import FakeTnc  # noqa: E402

MYCALL = "OK1SIM-7"


def ui(src="N1CALL", text=">test"):
    return Frame(Address.parse("APRS"), Address.parse(src), [], text.encode(), 0x03, 0xF0, True).encode()


async def wait_for(check, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        await asyncio.sleep(0.05)
    return False


async def read_frames(reader, n=1, timeout=5.0):
    decoder, out = KissDecoder(), []
    end = time.monotonic() + timeout
    while len(out) < n and time.monotonic() < end:
        try:
            data = await asyncio.wait_for(reader.read(4096), max(0.05, end - time.monotonic()))
        except asyncio.TimeoutError:
            break
        if not data:
            break
        out += decoder.feed(data)
    return out


class AllowedTest(unittest.TestCase):
    def test_local_network_only(self):
        for ip in ("127.0.0.1", "192.168.0.10", "10.1.2.3", "172.16.5.5", "169.254.1.1", "::1", "fe80::1%eth0",
                   "::ffff:192.168.1.2", "fd00::5"):
            self.assertTrue(kissserver.allowed(ip), ip)
        for ip in ("8.8.8.8", "2001:4860::8888", "", None, "nonsense"):
            self.assertFalse(kissserver.allowed(ip), ip)


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def start(self, mode):
        self.sent = []

        async def transmit(raw):
            self.sent.append(raw)

        self.srv = kissserver.KissServer(mode, 0, transmit, host="127.0.0.1")
        await self.srv.start()
        self.addAsyncCleanup(self.srv.stop)
        reader, writer = await asyncio.open_connection("127.0.0.1", self.srv.port)
        self.addCleanup(writer.close)
        self.assertTrue(await wait_for(lambda: len(self.srv.clients) == 1))
        return reader, writer

    async def test_rx_only_drops_what_programs_send(self):
        reader, writer = await self.start("rx")
        self.srv.heard(ui(text=">heard"))
        self.assertEqual(await read_frames(reader), [ui(text=">heard")])
        writer.write(kiss_frame(ui("OK1SIM", ">from a program")))
        await writer.drain()
        self.assertTrue(await wait_for(lambda: next(iter(self.srv.clients.values())).dropped == 1))
        self.assertEqual(self.sent, [])

    async def test_full_transmits_what_programs_send(self):
        reader, writer = await self.start("full")
        writer.write(kiss_frame(ui("OK1SIM", ">one")) + kiss_frame(b"\x01", command=1))  # data, then TXDELAY: ignored
        await writer.drain()
        self.assertTrue(await wait_for(lambda: len(self.sent) == 1))
        self.assertEqual(self.sent, [ui("OK1SIM", ">one")])
        self.assertEqual([e["dir"] for e in self.srv.log], ["out"])
        self.srv.heard(ui(text=">back"))
        self.assertEqual(await read_frames(reader), [ui(text=">back")])

    async def test_off_listens_nowhere(self):
        srv = kissserver.KissServer("off", 0)
        await srv.start()
        self.assertFalse(srv.running)


class EngineKissTest(unittest.IsolatedAsyncioTestCase):
    async def make(self, mode):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tnc = FakeTnc(argparse.Namespace(port=0, mycall=MYCALL, bbs="N0CALL", interval=0.1, message_every=3))
        server = await asyncio.start_server(self.tnc.client, "127.0.0.1", 0)
        self.addCleanup(server.close)
        beacons = asyncio.create_task(self.tnc.beacons())
        self.addCleanup(beacons.cancel)
        conf = Config(callsign=MYCALL, host="127.0.0.1", port=server.sockets[0].getsockname()[1], latitude=49.7,
                      longitude=13.4, beacon_minutes=1, aprsis_enabled=True, licence_confirmed=True, aprsis_host="127.0.0.1", aprsis_port=1,
                      kiss_server=mode).validate()
        conf.kiss_server_port = 0
        self.engine = Engine(conf, pathlib.Path(self.tmp.name))
        await self.engine.start()
        self.addAsyncCleanup(self.engine.stop)
        self.assertTrue(await wait_for(lambda: self.engine.connection.connected))
        reader, writer = await asyncio.open_connection("127.0.0.1", self.engine.kiss_server.port)
        self.addCleanup(writer.close)
        return reader, writer

    async def test_full_does_nothing_else(self):
        reader, writer = await self.make("full")
        self.assertEqual(self.engine.exclusive_mode, "kiss")
        self.assertIsNone(self.engine.aprsis)
        self.assertIsNone(self.engine._beacon_task)
        self.assertTrue(await read_frames(reader))  # the fake radio's packets reach the program
        self.assertEqual(self.engine.station.heard, {})  # ... and nothing else
        sent = []

        async def send(raw):
            sent.append(raw)

        self.engine.connection.send = send
        writer.write(kiss_frame(ui("OK1SIM", ">tx off")))
        await writer.drain()
        self.assertTrue(await wait_for(lambda: any(e["dir"] == "drop" for e in self.engine.kiss_server.log)))
        self.assertEqual(sent, [])  # transmitting off: dropped
        self.engine.set_tx(True)
        writer.write(kiss_frame(ui("OK1SIM", ">tx on")))
        await writer.drain()
        self.assertTrue(await wait_for(lambda: sent == [ui("OK1SIM", ">tx on")]))

    async def test_api_reads_in_full_mode(self):
        """A display next to the radio reads the server's state; nothing can be changed through the API."""
        from aprs_kiss_core.objects_api import ApiError, ObjectsApi

        await self.make("full")
        # connected on our side does not mean the server has listed it yet
        self.assertTrue(await wait_for(lambda: self.engine.kiss_server.clients))
        api = ObjectsApi(self.engine, "k")
        code, body = await api.handle("GET", "/api/v1/status", None)
        self.assertEqual((code, body["mode"]), (200, "kiss"))
        self.assertEqual(body["kiss_server"]["mode"], "full")
        self.assertEqual(len(body["kiss_server"]["clients"]), 1)
        with self.assertRaises(ApiError) as err:
            await api.handle("POST", "/api/v1/send", {"to": "N0CALL", "text": "x"})
        self.assertEqual(err.exception.status, 409)

    async def test_rx_keeps_the_app_going(self):
        reader, writer = await self.make("rx")
        self.assertEqual(self.engine.exclusive_mode, "")
        self.assertIsNotNone(self.engine.aprsis)
        self.assertTrue(await read_frames(reader))
        self.assertTrue(await wait_for(lambda: self.engine.station.heard))
        self.engine.set_tx(True)
        sent = []

        async def send(raw):
            sent.append(raw)

        self.engine.connection.send = send
        writer.write(kiss_frame(ui("OK1SIM", ">nope")))
        await writer.drain()
        await asyncio.sleep(0.3)
        self.assertNotIn(ui("OK1SIM", ">nope"), sent)


class ConfigTest(unittest.TestCase):
    def test_checked(self):
        self.assertEqual(Config(kiss_server="bogus").validate().kiss_server, "off")
        self.assertEqual(Config(kiss_server_port=99999).validate().kiss_server_port, 8001)
        self.assertTrue(Config(kiss_server="rx", connection="tcp", host="127.0.0.1", port=8001).kiss_port_clash())
        self.assertFalse(Config(kiss_server="rx", connection="tcp", host="127.0.0.1", port=8001,
                                kiss_server_port=8002).kiss_port_clash())
        self.assertFalse(Config(kiss_server="rx", connection="serial").kiss_port_clash())
        self.assertFalse(Config(kiss_server="off", connection="tcp", host="127.0.0.1", port=8001).kiss_port_clash())



class MapCallTest(unittest.IsolatedAsyncioTestCase):
    async def test_a_page_in_the_background_does_not_end_it(self):
        try:
            from aprs_kiss_app.views.map import map_call
        except ImportError:
            self.skipTest("flet is not installed")

        async def timeout():
            raise RuntimeError("TimeoutException after 0:00:10.000000: Timeout waiting for invoke method listener")

        async def fine():
            return None

        self.assertFalse(await map_call(timeout()))
        self.assertTrue(await map_call(fine()))


if __name__ == "__main__":
    unittest.main()
