"""Small binding to the optional NVIDIA driver. Never enumerate GPUs via NVML."""

from ctypes import (CDLL, Structure, byref, c_char_p, c_int, c_uint, c_ulonglong,
                    c_void_p, create_string_buffer, sizeof)

from .graphics import DeviceLost, checked, extra, utilization


class _Memory(Structure):
    # Layout of nvmlDeviceGetMemoryInfo, not the versioned _v2 interface.
    _fields_ = [("total", c_ulonglong), ("free", c_ulonglong), ("used", c_ulonglong)]


class _MemoryV2(Structure):
    _fields_ = [("version", c_uint), ("total", c_ulonglong), ("reserved", c_ulonglong),
                ("free", c_ulonglong), ("used", c_ulonglong)]


class Nvidia:
    def __init__(self):
        self.library = None
        self.active = False

    def close(self):
        if self.active:
            self.library.nvmlShutdown()
            self.active = False

    def _handle(self, address):
        if self.library is None:
            try:
                self.library = CDLL("libnvidia-ml.so.1")
            except OSError:
                return None
        lib = self.library
        # Init_v2 defers device attachment until the PCI lookup.
        if not self.active:
            if not hasattr(lib, "nvmlShutdown") or not hasattr(lib, "nvmlInit_v2"):
                return None
            self.active = lib.nvmlInit_v2() == 0
            if not self.active:
                return None
        handle = c_void_p()
        lookup = getattr(lib, "nvmlDeviceGetHandleByPciBusId_v2", None)
        bus = c_char_p(address.encode("ascii"))
        if not lookup or checked(lookup(bus, byref(handle))) or not handle.value:
            # An existing session can retain an obsolete device list across
            # a driver reload. Reinitialize on the next awake sample.
            self.close()
            return None
        return handle

    def apps(self, address):
        from .gpu_apps import processes
        try:
            handle = self._handle(address)
            return processes(self.library, handle) if handle else None
        except DeviceLost:
            self.close()
            return None

    def read(self, address, *, fan=True, history=False, identify=True, compact=False):
        """Omit failed sensors. Discard the whole sample if the device is lost."""
        try:
            handle = self._handle(address)
            return self._sensors(handle, fan, history, identify, compact) if handle else {}
        except DeviceLost:
            self.close()
            return None

    def _sensors(self, handle, fan, history, identify, compact):
        def query(suffix, *args):
            method = getattr(self.library, "nvmlDeviceGet" + suffix, None)
            return method is not None and checked(method(handle, *args)) == 0

        result = utilization(query) if history else extra(query, compact=compact)
        # NVML sensor type 0 is the GPU die.
        temperature = c_uint()
        if query("Temperature", c_int(0), byref(temperature)) and temperature.value <= 150:
            result["temperature"] = temperature.value
        if history:
            return result
        if identify:
            name = create_string_buffer(128)
            if query("Name", name, c_uint(len(name))):
                result["name"] = name.value.decode(errors="replace").strip()
        # The version tag packs the ABI byte count and revision. V2 separates
        # firmware and driver reservations from allocations made by applications.
        memory = _MemoryV2(version=(2 << 24) | sizeof(_MemoryV2))
        valid = query("MemoryInfo_v2", byref(memory))
        if not valid:
            memory = _Memory()
            valid = query("MemoryInfo", byref(memory))
        if valid and 0 < memory.total < c_ulonglong(-1).value and memory.used <= memory.total:
            result.update(used=memory.used, total=memory.total)
        if compact:
            return result
        # Clock domain 0 is graphics.
        for key, method, args in (
            ("power", "PowerUsage", ()),
            ("clock", "ClockInfo", (c_int(0),)),
            ("fan", "FanSpeed", ()),
        ):
            if key == "fan" and not fan:
                continue
            reading = c_uint()
            if query(method, *args, byref(reading)) and reading.value != c_uint(-1).value:
                result[key] = reading.value / 1000 if key == "power" else reading.value
        return result
