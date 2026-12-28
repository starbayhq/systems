"""Optional activity and clock limits on an already attached NVML device."""

from ctypes import Structure, byref, c_uint, c_ulonglong


class DeviceLost(Exception):
    """The driver session is no longer usable, even for other sensors."""


def checked(status):
    # NVML uninitialized, driver unloaded, GPU lost or reset required.
    if status in (1, 9, 15, 16):
        raise DeviceLost
    return status


class _Utilization(Structure):
    _fields_ = [("gpu", c_uint), ("memory", c_uint)]


def _reasons(query, kind):
    mask = c_ulonglong()
    for suffix in ("ClocksEventReasons", "ClocksThrottleReasons"):
        if query(kind + suffix, byref(mask)):
            return mask.value if mask.value != c_ulonglong(-1).value else None


def utilization(query):
    result = {}
    usage = _Utilization()
    if query("UtilizationRates", byref(usage)):
        if usage.gpu <= 100:
            result["load"] = usage.gpu
        # Fraction of sample time with device memory reads or writes.
        if usage.memory <= 100:
            result["memoryActivity"] = usage.memory
    return result


def extra(query, *, compact=False):
    """Read independent sensors, omitting unsupported or invalid measurements."""
    result = utilization(query)

    if not compact:
        for key, method in (("encoder", "EncoderUtilization"), ("decoder", "DecoderUtilization")):
            percent, period_us = c_uint(), c_uint()
            if query(method, byref(percent), byref(period_us)) and percent.value <= 100:
                result[key] = percent.value

        limit = c_uint()
        if query("EnforcedPowerLimit", byref(limit)) and 0 < limit.value < c_uint(-1).value:
            result["powerLimit"] = limit.value / 1000

    active = _reasons(query, "Current")
    if active is not None:
        # Health needs positive evidence of heat limiting on every live page.
        supported = 0 if compact else _reasons(query, "Supported") or 0
        # NVML SW/HW thermal and SW power cap. Generic HW slowdown (0x08)
        # and an external power brake (0x80) cannot identify either cause.
        for key, mask in (("thermalSlowdown", 0x20 | 0x40), ("powerCapped", 0x04)):
            if active & mask:
                result[key] = True
            elif supported & mask == mask:
                result[key] = False
    return result
