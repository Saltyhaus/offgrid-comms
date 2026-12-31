#!/usr/bin/env python3
"""
tnc_ble.py MAC LINK -- bridge a Bluetooth LE KISS TNC (Mobilinkd TNC4 and
others that use the BLE KISS service) to a pseudo-terminal, and point LINK
at it. Anything that opens LINK (Reticulum's KISSInterface, OffGrid's
APRS chat, TNC Test) talks KISS to the TNC as if it were a serial port.

Started and stopped by OffGrid (tnc.py); prints "connected" once the TNC
answers. Needs bleak (sudo apt install python3-bleak).

The BLE KISS service: one characteristic the TNC notifies with what it
hears, one we write KISS frames to (found by their properties, so the
exact UUID numbering doesn't matter).
"""

import asyncio
import os
import pty
import signal
import sys
import tty

SERVICE = "00000001-ba2a-46c9-ae49-01b0961f68bb"


def _point(link, target):
    tmp = link + ".tmp"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    os.symlink(target, tmp)
    os.replace(tmp, link)


async def bridge(mac, link):
    from bleak import BleakClient, BleakScanner

    master, slave = pty.openpty()
    tty.setraw(master)
    tty.setraw(slave)
    os.set_blocking(master, False)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(s, stop.set)

    # LE only: if BlueZ knows the TNC from a Classic scan it tries Classic and
    # fails with "BREDR.ProfileUnavailable". Then forget it and look again.
    for attempt in (1, 2):
        dev = await BleakScanner.find_device_by_address(mac, timeout=15, bluez={"filters": {"Transport": "le"}})
        if dev is None:
            print(f"{mac} not found over Bluetooth LE", flush=True)
            return 2
        client = BleakClient(dev, timeout=20, disconnected_callback=lambda _c: stop.set())
        try:
            await client.connect()
            break
        except Exception as e:
            if attempt == 1 and "ProfileUnavailable" in str(e):
                print("BlueZ tried Bluetooth Classic; forgetting the device and trying LE again", flush=True)
                proc = await asyncio.create_subprocess_exec("bluetoothctl", "remove", mac,
                                                            stdout=asyncio.subprocess.DEVNULL,
                                                            stderr=asyncio.subprocess.DEVNULL)
                await proc.wait()
                continue
            raise
    c = client
    try:
        svc = c.services.get_service(SERVICE)
        if svc is None:
            print("that device has no BLE KISS service", flush=True)
            return 3
        rx = next((ch for ch in svc.characteristics if "notify" in ch.properties), None)
        tx = next((ch for ch in svc.characteristics
                   if "write-without-response" in ch.properties or "write" in ch.properties), None)
        if rx is None or tx is None:
            print("the BLE KISS service is missing a characteristic", flush=True)
            return 3
        no_resp = "write-without-response" in tx.properties
        chunk = max(20, (c.mtu_size or 23) - 3)

        def heard(_h, data):
            try:
                os.write(master, bytes(data))
            except OSError:
                pass                                    # nobody has the port open: drop it
        await c.start_notify(rx, heard)

        q = asyncio.Queue()

        def readable():
            try:
                q.put_nowait(os.read(master, 4096))
            except (BlockingIOError, OSError):
                pass
        loop.add_reader(master, readable)
        _point(link, os.ttyname(slave))
        print(f"connected {mac} -> {os.ttyname(slave)} ({link})", flush=True)

        async def pump():
            while True:
                data = await q.get()
                for i in range(0, len(data), chunk):
                    await c.write_gatt_char(tx, data[i:i + chunk], response=not no_resp)
        task = asyncio.create_task(pump())
        await stop.wait()
        task.cancel()
        loop.remove_reader(master)
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass
    print("disconnected", flush=True)
    return 0


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    mac, link = sys.argv[1].upper(), sys.argv[2]
    try:
        return asyncio.run(bridge(mac, link))
    except FileNotFoundError:
        print("Bluetooth LE: can't reach BlueZ -- is Bluetooth on (systemctl status bluetooth)?", flush=True)
        return 4
    except Exception as e:                              # bleak raises its own kinds
        print(f"Bluetooth LE: {type(e).__name__}: {e}", flush=True)
        return 4
    finally:
        try:
            if os.path.islink(link):
                os.unlink(link)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
