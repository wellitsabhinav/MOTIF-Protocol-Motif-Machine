import cocotb
from cocotb.triggers import Timer
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motif.assembler import assemble, spi_image, target_spi_image
from motif.protocols.i2c import target
from motif.transaction import (host_bytes, Entry, RX, RISING, WAIT, HALT, program,
                               temporal_wait, TEMPORAL, INTERRUPT_BRANCH)
from tools.exchange_decomposition import microwire_config

HOST_INTERFACE_VERSION = 5


async def load_table(driver, words, start=0, end=128):
    data=host_bytes(words)
    for index in range(start,end):
        await driver.transaction(2,128+index,data[index])


@cocotb.test()
async def runtime_temporal_validation(dut):
    driver = Driver(dut)
    dut.rst_n.value = 0
    dut.ena.value = 1
    await driver.tick(4)
    dut.rst_n.value = 1
    await driver.tick()
    assert await driver.transaction(1, 21) == HOST_INTERFACE_VERSION
    await load_table(driver, program([Entry(HALT)]))
    await driver.transaction(2, 22, 1)
    invalid = [Entry(WAIT, flags=TEMPORAL, argument=3),
               Entry(WAIT, RISING, flags=TEMPORAL, argument=3, mask=1),
               Entry(WAIT, flags=TEMPORAL, argument=1, mask=1),
               Entry(WAIT, flags=TEMPORAL | 1, argument=3, mask=1),
               Entry(WAIT, flags=TEMPORAL | 16, argument=3, mask=1),
               Entry(WAIT, flags=TEMPORAL, argument=7, mask=1),
               Entry(WAIT, flags=TEMPORAL, argument=3, value=2, mask=1),
               Entry(WAIT, flags=TEMPORAL | INTERRUPT_BRANCH, argument=2, mask=1),
               Entry(WAIT, flags=TEMPORAL, argument=2, value=1, mask=1)]
    for entry in invalid:
        for index, value in enumerate(entry.encode().to_bytes(8, 'little')):
            await driver.transaction(2, 128+index, value)
        await driver.transaction(2, 0, 1)
        assert await driver.transaction(1, 0) == 8, "Invalid temporal entry enabled"
        assert await driver.transaction(1, 18) & 1
    await load_table(driver, program([temporal_wait(0,4,next=1,chain=True),
                                      Entry(2,next=2), Entry(HALT,flags=2)]))
    await driver.transaction(2, 0, 1)
    driver.pins = 250
    await driver.tick(12)
    assert int(dut.uio_oe.value) == 8
    assert not int(dut.uio_out.value) & 8
    await driver.transaction(2, 3, 99)
    assert await driver.transaction(1, 3) == (434 & 255), "Enabled configuration write changed timer"
    await driver.transaction(2, 0, 0)
    assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def runtime_one_wire_training(dut):
    from tools.temporal_campaign import repair_specification
    from tools.unseen_protocol import oracle
    workload, config = repair_specification()
    driver = Driver(dut)
    dut.rst_n.value = 0
    dut.ena.value = 1
    await driver.tick(4)
    dut.rst_n.value = 1
    await driver.tick()
    await load_table(driver, config.program)
    await driver.transaction(2, 2, 18)
    await driver.transaction(2, 6, 4)
    await driver.transaction(2, 22, 1)
    await driver.transaction(2, 0, 3)
    level = [1]
    controller, low, data, enables = [], [], [], []
    def resolve_line(current):
        ownership = int(dut.uio_oe.value)
        current.pins = 248 | (7 if level[0] and not ownership & 4 else 0)
        controller.append(level[0]); low.append(bool(ownership & 4))
        data.append(int(dut.uio_out.value)); enables.append(ownership)
    driver.on_tick = resolve_line
    for case in ([(1,100),(0,24000),(1,10000)],
                 [(1,100),(0,10000),(1,50),(0,15000),(1,10000)]):
        controller.clear(); low.clear(); data.clear(); enables.clear()
        for value, cycles in case:
            level[0] = value
            await driver.tick(cycles)
        expected = 1 if len(case) == 3 else 0
        result = oracle(controller, low, data, enables, workload,
                        {"expected_presence":expected})
        assert result['passed'], result['errors']
    driver.on_tick = None


class Driver:
    def __init__(self, dut):
        self.dut = dut
        self.ui = 2
        self.pins = 255
        self.cycle = 0
        self.on_tick = None

    async def tick(self, count=8):
        for _ in range(count):
            if self.on_tick:
                self.on_tick(self)
            self.dut.ui_in.value = self.ui
            self.dut.uio_in.value = self.pins
            self.dut.clk.value = 0
            await Timer(10, unit="ns")
            self.cycle += 1
            self.dut.clk.value = 1
            await Timer(10, unit="ns")
        self.dut.clk.value = 0

    async def byte(self, data):
        result = 0
        for bit in range(7, -1, -1):
            self.ui = (self.ui & ~5) | (((data >> bit) & 1) << 2)
            await self.tick()
            self.ui |= 1
            await self.tick()
            result = (result << 1) | (int(self.dut.uo_out.value) & 1)
            self.ui &= ~1
            await self.tick()
        return result

    async def transaction(self, command, address, value=0):
        self.ui &= ~2
        await self.tick()
        await self.byte(command)
        await self.byte(address)
        result = await self.byte(value)
        self.ui |= 2
        await self.tick()
        return result


@cocotb.test()
async def runtime_protocol_configurations(dut):
    driver = Driver(dut)
    dut.rst_n.value = 0
    dut.ena.value = 1
    await driver.tick(4)
    dut.rst_n.value = 1
    await driver.tick(8)
    assert int(dut.uio_oe.value) == 0

    assert await driver.transaction(1, 3) == 178
    await driver.transaction(2, 2, 2)
    await driver.transaction(2, 0, 9)
    driver.pins &= ~3
    await driver.tick()
    assert int(dut.uio_oe.value) == 0
    assert await driver.transaction(1, 18) & 1
    dut.rst_n.value = 0
    await driver.tick(4)
    driver.pins = 255
    dut.rst_n.value = 1
    await driver.tick()
    await driver.transaction(2, 0, 9)
    await driver.transaction(2, 16, 165)
    driver.pins &= ~2
    await driver.tick()
    driver.pins &= ~1
    await driver.tick()
    result = 0
    for bit in range(7, -1, -1):
        driver.pins = (driver.pins & ~4) | (((85 >> bit) & 1) << 2)
        await driver.tick()
        driver.pins |= 2
        await driver.tick()
        result = (result << 1) | ((int(dut.uio_out.value) >> 3) & 1)
        driver.pins &= ~2
        await driver.tick()
    driver.pins |= 1
    await driver.tick()
    assert int(dut.uio_oe.value) == 0
    assert result == 165
    assert await driver.transaction(1, 17) == 85
    await driver.transaction(2, 3, 17)
    assert await driver.transaction(1, 3) == 178
    await driver.transaction(2, 0, 8)
    await driver.transaction(2, 6, 8)
    await driver.transaction(2, 0, 9)
    driver.pins &= ~1
    await driver.tick()
    assert not int(dut.uio_oe.value) & 8
    driver.pins |= 1
    await driver.tick()
    assert await driver.transaction(1, 18) & 1
    await driver.transaction(2, 0, 8)
    await driver.transaction(2, 6, 0)
    await driver.transaction(2, 1, 10)
    await driver.transaction(2, 3, 32)
    await driver.transaction(2, 4, 0)
    await driver.transaction(2, 0, 119)
    driver.pins |= 4
    await driver.tick(32)
    driver.pins &= ~4
    await driver.tick(32)
    for bit in range(8):
        driver.pins = (driver.pins & ~4) | (((37 >> bit) & 1) << 2)
        await driver.tick(32)
    driver.pins |= 4
    await driver.tick(40)
    assert await driver.transaction(1, 17) == 37
    assert int(dut.uio_oe.value) == 0
    await driver.transaction(2, 0, 0)
    await driver.transaction(2, 3, 4)
    await driver.transaction(2, 0, 119)
    inject_start = driver.cycle + 420
    def inject_uart(controller):
        offset = controller.cycle - inject_start
        if 0 <= offset < 36:
            bit = 0 if offset < 4 else (37 >> ((offset - 4) // 4)) & 1
            controller.pins = (controller.pins & ~4) | (bit << 2)
        elif offset >= 36:
            controller.pins |= 4
    driver.on_tick = inject_uart
    assert await driver.transaction(1, 17) == 0
    driver.on_tick = None
    assert await driver.transaction(1, 17) == 37
    await driver.transaction(2, 0, 0)
    await driver.transaction(2, 1, 8)
    await driver.transaction(2, 3, 16)
    await driver.transaction(2, 0, 5)
    driver.pins |= 1
    await driver.tick()
    driver.pins &= ~1
    await driver.tick(4)
    for bit in range(7, -1, -1):
        driver.pins = (driver.pins & ~4) | (((170 >> bit) & 1) << 2)
        await driver.tick(16)
    driver.pins |= 1
    await driver.tick()
    assert await driver.transaction(1, 17) == 170
    dut.ena.value = 0
    await driver.tick()
    assert int(dut.uio_oe.value) == 0


class I2CController:
    """Independent wired-AND controller, also used against the routed netlist."""
    def __init__(self, driver):
        self.driver = driver
        self.scl = self.sda = 1
        driver.on_tick = self.resolve

    def resolve(self, driver):
        oe = int(driver.dut.uio_oe.value)
        data = int(driver.dut.uio_out.value)
        assert data == 0 and oe & ~6 == 0, "I2C drove high or acquired an unrelated pad"
        driver.pins = (255 & ~6) | ((self.scl and not (oe & 2)) << 1) | ((self.sda and not (oe & 4)) << 2)

    async def hold(self, cycles=8, scl=None, sda=None):
        if scl is not None:
            self.scl = scl
        if sda is not None:
            self.sda = sda
        await self.driver.tick(cycles)

    async def start(self):
        await self.hold(scl=0, sda=1)
        await self.hold(scl=1)
        await self.hold(sda=0)
        await self.hold(scl=0)

    async def stop(self):
        await self.hold(scl=0, sda=0)
        await self.high()
        await self.hold(sda=1)

    async def high(self):
        self.scl = 1
        for _ in range(4096):
            if not int(self.driver.dut.uio_oe.value) & 2:
                break
            await self.hold(1)
        else:
            raise AssertionError("Stretch did not finish")
        await self.hold()

    async def write(self, value):
        for bit in range(7, -1, -1):
            await self.hold(scl=0, sda=(value >> bit) & 1)
            await self.high()
        await self.hold(scl=0, sda=1)
        await self.high()
        ack = bool(int(self.driver.dut.uio_oe.value) & 4)
        await self.hold(scl=0)
        return ack

    async def read(self, ack=False):
        value = 0
        await self.hold(sda=1)
        for _ in range(8):
            await self.high()
            value = (value << 1) | int(not (int(self.driver.dut.uio_oe.value) & 4))
            await self.hold(scl=0)
        await self.hold(sda=0 if ack else 1)
        await self.high()
        await self.hold(scl=0)
        await self.hold(sda=1)
        return value


@cocotb.test()
async def runtime_i2c_qualification(dut):
    driver = Driver(dut)
    dut.rst_n.value = 0
    dut.ena.value = 1
    await driver.tick(4)
    dut.rst_n.value = 1
    await driver.tick()
    assert await driver.transaction(1, 21) == HOST_INTERFACE_VERSION
    assert await driver.transaction(1, 9) == 0
    assert await driver.transaction(1, 10) == 0
    await send_spi_image(driver, target_spi_image(target()))
    # Invalid hold ownership cannot enable the generic transaction path.
    await driver.transaction(2, 6, 0)
    await driver.transaction(2, 0, 9)
    assert await driver.transaction(1, 0) == 8
    assert await driver.transaction(1, 18) & 1
    await driver.transaction(2, 6, 6)
    invalid_first=Entry(RX,RISING,1,argument=0).encode().to_bytes(8,"little")
    for index,value in enumerate(invalid_first):
        await driver.transaction(2,128+index,value)
    await driver.transaction(2, 0, 9)
    assert await driver.transaction(1, 0) == 8, "Invalid receive length enabled"
    await load_table(driver,target().program,0,8)
    await driver.transaction(2, 0, 9)
    bus = I2CController(driver)
    await bus.hold(16)
    await bus.start()
    assert not await bus.write(0xa6)
    await bus.stop()
    await bus.start()
    assert await bus.write(0xa4)
    for value in (0, 255, 85, 170):
        assert await bus.write(value)
    assert not await bus.write(99)
    await bus.stop()
    assert [await driver.transaction(1, 17) for _ in range(4)] == [0, 255, 85, 170]
    await bus.start()
    assert await bus.write(0xa4) and await bus.write(37)
    await driver.transaction(2, 16, 165)
    await bus.start()  # RX -> TX through repeated START.
    assert await bus.write(0xa5)
    assert await bus.read(ack=True) == 165
    await bus.hold(100, scl=1)
    assert int(dut.uio_oe.value) & 2
    await driver.transaction(2, 16, 90)  # Host progresses while target stretches.
    assert await bus.read() == 90
    await bus.stop()
    assert await driver.transaction(1, 17) == 37
    assert await driver.transaction(1, 20) == 0
    original_byte=await driver.transaction(1,128)
    await driver.transaction(2,128,original_byte ^ 255)
    assert await driver.transaction(1,128)==original_byte, "Enabled configuration changed"
    await driver.transaction(2, 0, 8)
    await load_table(driver,target(ack_data=False).program,64,72)
    await driver.transaction(2, 0, 9)
    await bus.start()
    assert await bus.write(0xa4) and not await bus.write(85)
    await bus.stop()
    await bus.start()
    assert await bus.write(0xa5)
    await bus.hold(20, scl=1)
    assert int(dut.uio_oe.value) & 2
    dut.rst_n.value = 0
    await driver.tick(4)
    assert int(dut.uio_oe.value) == 0
    dut.rst_n.value = 1
    await driver.tick()
    assert await driver.transaction(1, 21) == HOST_INTERFACE_VERSION
    assert await driver.transaction(1, 22) == 0
    assert await driver.transaction(1, 19) == 0


@cocotb.test()
async def runtime_microwire_qualification(dut):
    driver=Driver(dut)
    dut.rst_n.value=0;dut.ena.value=1
    driver.pins=252
    await driver.tick(4)
    dut.rst_n.value=1
    await driver.tick()
    await load_table(driver,microwire_config().program)
    await driver.transaction(2,22,5)
    await driver.transaction(2,0,9)

    def resolve(current):
        oe=int(dut.uio_oe.value);value=int(dut.uio_out.value)
        assert oe & ~8==0, "Microwire target acquired a controller pin"
        level=(value>>3)&1 if oe&8 else 1
        current.pins=(current.pins & ~8)|(level<<3)

    driver.on_tick=resolve
    for _ in range(2):
        await driver.transaction(2,16,0xa5)
        await driver.transaction(2,16,0x5a)
        driver.pins |= 1
        await driver.tick(32)
        for bit in [1,1,0,0,0,0,0,0,0]:
            driver.pins=(driver.pins & ~6)|(bit<<2)
            await driver.tick(32)
            driver.pins |= 2
            await driver.tick(32)
            driver.pins &= ~2
            await driver.tick(32)
        assert int(dut.uio_oe.value)&8 and not int(dut.uio_out.value)&8, "Missing dummy zero"
        word=0
        for _bit in range(16):
            driver.pins |= 6
            await driver.tick(32)
            assert int(dut.uio_oe.value)&8, "Interrupted continuous response"
            value=int(dut.uio_out.value)&8
            word=(word<<1)|int(bool(value))
            driver.pins &= ~2
            await driver.tick(32)
            assert int(dut.uio_out.value)&8==value, "Falling edge advanced response"
        assert word==0xa55a
        driver.pins &= ~1
        await driver.tick(8)
        assert int(dut.uio_oe.value)==0
    assert await driver.transaction(1,20)==0


async def reset_for_sequencer(dut):
    driver = Driver(dut)
    dut.rst_n.value = 0
    dut.ena.value = 1
    await driver.tick(4)
    dut.rst_n.value = 1
    await driver.tick()
    return driver


async def send_spi_image(driver, image):
    for offset in range(0, len(image), 3):
        await driver.transaction(*image[offset:offset + 3])


async def load_sequencer(driver, firmware):
    await send_spi_image(driver, spi_image(assemble(firmware)))


def firmware(name):
    return (Path(__file__).resolve().parents[1] / "examples" / f"{name}.isa").read_text(encoding="utf-8")


@cocotb.test()
async def sequencer_uart_transmit(dut):
    driver = await reset_for_sequencer(dut)
    await load_sequencer(driver, firmware("uart_tx"))
    data = (0x55, 0xa6)
    for value in data:
        await driver.transaction(2, 0x10, value)
    trace = []

    def observe(_):
        oe = int(dut.uio_oe.value)
        assert oe & ~1 == 0
        trace.append(int(dut.uio_out.value) & 1 if oe else None)

    driver.on_tick = observe
    await driver.transaction(2, 0, 1)
    await driver.tick(9_000)
    offset = 1
    for value in data:
        start = next(i for i in range(offset, len(trace)) if trace[i - 1:i + 1] == [1, 0])
        bits = [0] + [(value >> bit) & 1 for bit in range(8)] + [1]
        assert trace[start:start + 4340] == [level for level in bits for _ in range(434)]
        offset = start + 4340
    assert all(level == 1 for level in trace[offset:])
    assert await driver.transaction(1, 0x13) == 0x40


@cocotb.test()
async def sequencer_spi_controller(dut):
    driver = await reset_for_sequencer(dut)
    await load_sequencer(driver, firmware("spi_mode0"))
    tx = (0x96, 0x5e)
    replies = (0xa6, 0xd3)
    for value in tx:
        await driver.transaction(2, 0x10, value)
    frames, edges = [], []
    last_select, last_clock = False, 0

    def peer(current):
        nonlocal last_select, last_clock
        oe = int(dut.uio_oe.value)
        data = int(dut.uio_out.value)
        assert oe & ~0x0b == 0
        selected = bool(oe & 8 and not data & 8)
        clock = (data >> 1) & 1
        if selected and not last_select:
            assert not clock
            frames.append([])
            edges.append([])
        if selected and clock != last_clock:
            edges[-1].append(current.cycle)
        if selected and clock and not last_clock:
            frames[-1].append(data & 1)
        if selected and not clock and len(frames[-1]) < 8:
            bit = (replies[len(frames) - 1] >> (7 - len(frames[-1]))) & 1
            current.pins = (current.pins & ~4) | (bit << 2)
        if last_select and not selected:
            assert not clock
        last_select, last_clock = selected, clock

    driver.on_tick = peer
    await driver.transaction(2, 0, 1)
    await driver.tick(350)
    assert frames == [[(value >> bit) & 1 for bit in range(7, -1, -1)] for value in tx]
    assert all(len(frame) == 16 and all(b - a == 8 for a, b in zip(frame, frame[1:])) for frame in edges)
    assert [(await driver.transaction(1, 0x11)) for _ in replies] == list(replies)


class I2CWriteTarget:
    """Observe START, data, ACK and STOP on the resolved open-drain bus."""

    def __init__(self, acknowledgments, stretch):
        self.acknowledgments = acknowledgments
        self.stretch = stretch
        self.stretch_left = 0
        self.stretch_seen = 0
        self.bits = []
        self.edges = []
        self.starts = self.stops = 0
        self.scl = self.sda = self.released_clock = True
        self.ack_low = self.active = False

    def __call__(self, driver):
        oe = int(driver.dut.uio_oe.value)
        assert int(driver.dut.uio_out.value) == 0 and oe & ~3 == 0
        released_clock = not bool(oe & 2)
        if self.active and released_clock and not self.released_clock and len(self.bits) == 2:
            self.stretch_left = self.stretch
        scl = released_clock and not self.stretch_left
        if self.stretch_left:
            self.stretch_seen += 1
            self.stretch_left -= 1
        if self.active and self.scl != scl:
            self.edges.append((driver.cycle, scl))
        if self.active and self.scl and not scl:
            byte, bit = divmod(len(self.bits), 9)
            self.ack_low = bit == 8 and byte < len(self.acknowledgments) and self.acknowledgments[byte]
        sda = not (oe & 1 or self.ack_low)
        if self.scl and scl and self.sda and not sda:
            self.starts += 1
            self.active = True
        if self.active and not self.scl and scl:
            self.bits.append(int(sda))
        if self.scl and scl and not self.sda and sda:
            self.stops += 1
            self.active = False
        self.scl, self.sda, self.released_clock = scl, sda, released_clock
        driver.pins = 0xfc | (int(scl) << 1) | int(sda)


@cocotb.test()
async def sequencer_i2c_controller(dut):
    for acknowledgments, stretch in (((True, True), 73), ((False,), 0), ((True, False), 23)):
        driver = await reset_for_sequencer(dut)
        await load_sequencer(driver, firmware("i2c_write"))
        values = (0xa4, 0x65)[:len(acknowledgments)]
        for value in values:
            await driver.transaction(2, 0x10, value)
        target_peer = I2CWriteTarget(acknowledgments, stretch)
        driver.on_tick = target_peer
        await driver.transaction(2, 0, 1)
        await driver.tick(11_000)
        expected = []
        for value, ack in zip(values, acknowledgments, strict=True):
            expected.extend((value >> bit) & 1 for bit in range(7, -1, -1))
            expected.append(int(not ack))
        # The final SCL rise is the setup for STOP with SDA still low.
        assert target_peer.bits == expected + [0]
        assert (target_peer.starts, target_peer.stops, target_peer.stretch_seen) == (1, 1, stretch)
        for (cycle, high), (next_cycle, _) in zip(target_peer.edges, target_peer.edges[1:]):
            assert next_cycle - cycle >= (200 if high else 235), "I2C standard-mode phase too short"
        rising_edges = [cycle for cycle, high in target_peer.edges if high]
        assert all(b - a >= 500 for a, b in zip(rising_edges, rising_edges[1:]))
        assert [(await driver.transaction(1, 0x11)) for _ in values] == [int(not ack) for ack in acknowledgments]
        assert (await driver.transaction(1, 0x1a)) & 0xe0 == 0x20
        assert int(dut.uio_oe.value) == 0


class JTAGTarget:
    """Independent TAP transitions with a shift register loaded on Capture-DR."""

    NEXT = {
        "reset": ("idle", "reset"), "idle": ("idle", "select_dr"),
        "select_dr": ("capture_dr", "select_ir"), "capture_dr": ("shift_dr", "exit_dr"),
        "shift_dr": ("shift_dr", "exit_dr"), "exit_dr": ("pause_dr", "update_dr"),
        "pause_dr": ("pause_dr", "exit2_dr"), "exit2_dr": ("shift_dr", "update_dr"),
        "update_dr": ("idle", "select_dr"), "select_ir": ("capture_ir", "reset"),
        "capture_ir": ("shift_ir", "exit_ir"), "shift_ir": ("shift_ir", "exit_ir"),
        "exit_ir": ("pause_ir", "update_ir"), "pause_ir": ("pause_ir", "exit2_ir"),
        "exit2_ir": ("shift_ir", "update_ir"), "update_ir": ("idle", "select_dr"),
    }

    def __init__(self, idcode):
        self.idcode = idcode
        self.state = "shift_ir"
        self.clock = self.tdo = self.shift_register = self.shift_count = self.capture_count = 0

    def __call__(self, driver):
        output = int(driver.dut.uo_out.value)
        tms, tck, tdi = ((output >> index) & 1 for index in (2, 3, 4))
        assert int(driver.dut.uio_oe.value) == 0
        if tck and not self.clock:
            if self.state == "capture_dr":
                self.shift_register = self.idcode
                self.capture_count += 1
            elif self.state == "shift_dr":
                self.shift_register = (self.shift_register >> 1) | (tdi << 31)
                self.shift_count += 1
            self.state = self.NEXT[self.state][tms]
        elif self.clock and not tck:
            self.tdo = self.shift_register & 1 if self.state == "shift_dr" else 0
        self.clock = tck
        driver.ui = (driver.ui & 0x7f) | (self.tdo << 7)


@cocotb.test()
async def sequencer_jtag_idcode(dut):
    driver = await reset_for_sequencer(dut)
    await load_sequencer(driver, firmware("jtag_idcode"))
    idcode = 0x4ba00477
    peer = JTAGTarget(idcode)
    driver.on_tick = peer
    await driver.transaction(2, 0, 1)
    await driver.tick(900)
    assert await driver.transaction(1, 0x13) == 4
    assert bytes([(await driver.transaction(1, 0x11)) for _ in range(4)]) == idcode.to_bytes(4, "little")
    assert (peer.state, peer.capture_count, peer.shift_count) == ("idle", 1, 33)
    assert (await driver.transaction(1, 0x1a)) & 0xe0 == 0x20


@cocotb.test()
async def sequencer_pin_and_mode_safety(dut):
    driver = await reset_for_sequencer(dut)
    await driver.transaction(2, 0x10, 0x7e)  # Saved in the target engine's TX FIFO.
    instructions = [f"set {pin}, 1" for pin in range(8, 15)]
    instructions.extend(f"in {pin}, msb" for pin in range(8, 13))
    instructions.extend(("push", "set 0, 1", "wait 7, 0"))
    await load_sequencer(driver, "\n".join(instructions))
    assert await driver.transaction(1, 0x83) == 1  # High pin bit committed.
    await driver.transaction(2, 0x80, 99)
    await driver.transaction(2, 0x83, 0)  # Missing bytes 1 and 2. Old word stays intact.
    assert await driver.transaction(1, 0x80) == 0
    assert await driver.transaction(1, 0x83) == 1
    assert await driver.transaction(1, 0x13) == 0
    for pattern in (0b11010, 0b00101):
        driver.ui = (driver.ui & 7) | (pattern << 3)
        await driver.transaction(2, 0, 1)
        await driver.tick(32)
        assert int(dut.uo_out.value) & 0xfe == 0xfe and int(dut.uio_oe.value) == 1
        assert await driver.transaction(1, 0x11) == int(f"{pattern:05b}"[::-1], 2)
        await driver.transaction(2, 0x17, 0)
        await driver.transaction(2, 0x19, 0)
        await driver.transaction(2, 0x80, 255)
        assert await driver.transaction(1, 0x17) == 1
        assert await driver.transaction(1, 0x19) == 0x7f
        assert await driver.transaction(1, 0x12) & 1
        await driver.transaction(2, 0, 0)
        assert await driver.transaction(1, 0x80) == 0
        assert int(dut.uio_oe.value) == 0 and int(dut.uo_out.value) & 0xfe == 0

    await driver.transaction(2, 0x17, 0)
    assert await driver.transaction(1, 0x13) == 8
    await load_sequencer(driver, ".watchdog 16\nset 0, 1\nwait 7, 0\n")
    await driver.transaction(2, 0, 1)
    await driver.tick(32)
    assert int(dut.uio_oe.value) == 0
    assert await driver.transaction(1, 0x1a) == 0xe1  # Watchdog halt at WAIT.
    assert await driver.transaction(1, 0x12) & 0x40
    await driver.transaction(2, 0, 0)
    await driver.transaction(2, 0x18, 0)
    await driver.transaction(2, 0, 1)
    assert await driver.transaction(1, 0x1a) == 0x60  # Unowned SET is a fault at PC 0.
    assert int(dut.uio_oe.value) == 0

    dut.rst_n.value = 0
    await driver.tick(4)
    dut.rst_n.value = 1
    await driver.tick()
    assert await driver.transaction(1, 0x17) == 0
    await driver.transaction(2, 0x17, 1)
    assert await driver.transaction(1, 0x83) == 0
    assert await driver.transaction(1, 0x13) == 0
    await driver.transaction(2, 0, 1)
    assert await driver.transaction(1, 0x1a) == 0x20  # Reset invalidated code to HALT.
