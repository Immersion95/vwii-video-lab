# I2C device model reused from evWii HDMI Register Probe V4.
import struct

BASE = 0xCD800000
SCL = 0x4000
SDA = 0x8000
MASK = SCL | SDA
F709 = bytes.fromhex("82 02 0d 87 30 a8 00 10 00") + bytes(8)
F601 = bytes.fromhex("82 02 0d c7 30 68 00 10 00") + bytes(8)
F480 = bytes.fromhex("82 02 0d f4 10 68 00 03 00") + bytes(8)


def packet(frame, idx, value):
    a = bytearray(frame)
    a[idx] = value
    a[3] = 0
    a[3] = (-sum(a)) & 255
    return bytes(a)


F720 = packet(F709, 7, 4)
F444 = packet(F709, 4, 0x50)
assert sum(F709) % 256 == sum(F601) % 256 == sum(F480) % 256 == 0


def u32(x):
    return struct.pack(">I", x)


class Bus:
    def __init__(self, scenario, frame):
        self.scenario = scenario
        self.out = 0x15A3C000
        self.oe = 0x1234C000
        self.prevout = self.out
        self.prevoe = self.oe
        self.sda_slave = 1
        self.phase = "idle"
        self.n = 0
        self.byte = 0
        self.idx = 0
        self.reads = 0
        self.pointer = None
        self.trace = []
        self.io = []
        self.reg3 = 0xDB if scenario == "bit_set" else 0x9B
        self.reg4 = 0x35
        self.reg_reads = 0
        self.avi_reads = 0
        self.ack = 1
        self.after = "idle"
        self.addresses = 0
        self.ptrwrites = 0
        self.errors = []
        self.store = bytearray(frame)
        self.current_read = bytes(frame)
        self.writes = []
        self.write_index = 0
        self.partial_done = False

    def wires(self):
        scl = 0 if self.oe & SCL and not self.out & SCL else 1
        sda = (0 if self.oe & SDA and not self.out & SDA else 1) & self.sda_slave
        if self.scenario == "stuck":
            sda = 0
        return scl, sda

    def input(self):
        c, d = self.wires()
        return 0x00001000 | (SCL if c else 0) | (SDA if d else 0)

    def update(self, off, val):
        oldc, oldd = self.wires()
        oldmasterd = 0 if self.oe & SDA and not self.out & SDA else 1
        if off == 0xC0:
            assert (val & ~MASK) == (self.prevout & ~MASK)
            self.out = val
        elif off == 0xC4:
            assert (val & ~MASK) == (self.prevoe & ~MASK)
            self.oe = val
        else:
            raise AssertionError(hex(off))
        newc, newd = self.wires()
        newmasterd = 0 if self.oe & SDA and not self.out & SDA else 1
        if oldc and newc and oldmasterd != newmasterd:
            if not newmasterd:
                self.phase = "address"
                self.n = 0
                self.byte = 0
                self.sda_slave = 1
                self.trace.append("start")
            elif self.sda_slave:
                self.phase = "idle"
                self.sda_slave = 1
                self.trace.append("stop")
            return
        if not oldc and newc:
            if self.phase in ("address", "pointer", "payload"):
                self.byte = (self.byte << 1) | newd
                self.n += 1
                if self.n == 8:
                    b = self.byte
                    self.trace.append(("tx", b))
                    self.ack = 0
                    if self.phase == "address":
                        if b == 0x72:
                            self.addresses += 1
                            self.after = "pointer"
                            self.ack = int(self.scenario == "nack")
                        elif b == 0x73 and self.pointer is not None:
                            self.reads += 1
                            self.idx = 0
                            self.after = "send"
                            self.io.append(("R", self.pointer))
                            self.ack = int(
                                self.scenario == "nack_read"
                                or self.scenario == f"nack_r{self.pointer:02x}"
                            )
                            if self.pointer == 0x10:
                                self.avi_reads += 1
                                if self.scenario == "changed" and self.avi_reads == 3:
                                    self.store[:] = F720
                                self.current_read = (
                                    F601
                                    if self.scenario == "different" and self.avi_reads == 2
                                    else bytes(self.store)
                                )
                            else:
                                self.reg_reads += 1
                                self.current_read = bytes(
                                    [self.reg3 if self.pointer == 3 else self.reg4]
                                )
                        else:
                            self.ack = 1
                            self.after = "idle"
                            self.errors.append(("wrong address", b))
                    elif self.phase == "pointer":
                        assert b in (3, 4, 0x10)
                        self.pointer = b
                        self.ptrwrites += 1
                        self.after = "payload"
                        self.write_index = 0
                    else:
                        i = self.write_index
                        assert i < (17 if self.pointer == 0x10 else 1)
                        if i == 0:
                            self.writes.append(bytearray())
                            self.io.append(("W", self.pointer, self.writes[-1]))
                        self.after = "payload"
                        if (
                            self.pointer == 0x10
                            and self.scenario == "partial"
                            and i == 5
                            and not self.partial_done
                        ) or self.scenario == f"nack_w{self.pointer:02x}":
                            self.partial_done = True
                            self.ack = 1
                            self.after = "idle"
                        else:
                            self.writes[-1].append(b)
                            if self.pointer == 0x10:
                                if self.scenario != "ignore":
                                    self.store[i] = b
                            elif self.pointer == 3:
                                self.reg3 = b
                            # Register 4 may be W1C. Actual semantics unknown: model only ACK.
                            elif self.pointer == 4:
                                assert b == 0xF9
                            self.write_index += 1
                    self.phase = "ack_prepare"
            elif self.phase == "ack_clock":
                self.phase = "ack_done"
            elif self.phase == "send":
                self.n += 1
                if self.n == 8:
                    self.phase = "send_done"
            elif self.phase == "master_ack":
                self.trace.append(("rx_ack", newd))
                self.ack = newd
                self.phase = "master_ack_done"
        elif oldc and not newc:
            if self.phase == "ack_prepare":
                self.sda_slave = self.ack
                self.phase = "ack_clock"
            elif self.phase == "ack_done":
                self.sda_slave = 1
                self.phase = self.after if not self.ack else "idle"
                self.n = 0
                self.byte = 0
                if self.phase == "send":
                    self.sda_slave = (self.current_read[self.idx] >> 7) & 1
            elif self.phase == "send":
                self.sda_slave = (self.current_read[self.idx] >> (7 - self.n)) & 1
            elif self.phase == "send_done":
                self.sda_slave = 1
                self.phase = "master_ack"
            elif self.phase == "master_ack_done":
                if self.ack:
                    self.phase = "idle"
                    self.sda_slave = 1
                else:
                    self.idx += 1
                    assert self.idx < len(self.current_read)
                    self.n = 0
                    self.phase = "send"
                    self.sda_slave = (self.current_read[self.idx] >> 7) & 1
