"""Smoke-test the exact native ABI used by Gecko, including signed priorities."""
from ctypes import CDLL, c_double, c_int32, c_uint32
from pathlib import Path
import sys


def check(path):
    lib = CDLL(str(Path(path).resolve()))
    lib.elan_abi.argtypes = []
    lib.elan_abi.restype = c_uint32
    plan = lib.elan_plan
    plan.argtypes = [c_uint32, c_uint32, c_int32, c_uint32, c_uint32, c_uint32]
    plan.restype = c_uint32
    for function, size, arg in [
        (lib.elan_rank, 6, c_double),
        (lib.elan_batch, 4, c_uint32),
        (lib.elan_tail_delay, 3, c_uint32),
        (lib.elan_ranges, 7, c_uint32),
        (lib.elan_cut, 4, c_uint32),
    ]:
        function.argtypes = [arg] * size
        function.restype = c_uint32
    if (lib.elan_abi() != 1 or
            lib.elan_rank(50, 1000, 100, 60, 960, 800) != 0 or
            lib.elan_batch(7, 1, 6, 0) != 220 or
            lib.elan_tail_delay(100_000, 80, 110) != 120 or
            lib.elan_ranges(6 * 1048576, 140_000, 100, 0, 1400, 0, 8) != 2 or
            lib.elan_cut(1048576, 32768, 1, 1) != 540672 or
            plan(2, 1, 0, 6, 6, 1) != (3 << 17 | 1 << 16 | 0xffec) or
            plan(6, 2, -10, 6, 6, 0) != (4 << 17 | 0xfff1) or
            plan(3, 4, 10, 6, 6, 1) != (1 << 17 | 10)):
        raise RuntimeError("Unexpected Élan scheduling ABI")


if __name__ == "__main__":
    check(sys.argv[1])
