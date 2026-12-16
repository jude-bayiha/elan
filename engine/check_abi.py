"""Smoke-test the exact native ABI used by Gecko, including signed priorities."""
from ctypes import CDLL, c_int32, c_uint32
from pathlib import Path
import sys


def check(path):
    lib = CDLL(str(Path(path).resolve()))
    lib.elan_abi.argtypes = []
    lib.elan_abi.restype = c_uint32
    plan = lib.elan_plan
    plan.argtypes = [c_uint32, c_uint32, c_int32, c_uint32, c_uint32, c_uint32]
    plan.restype = c_uint32
    if (lib.elan_abi() != 1 or
            plan(2, 1, 0, 6, 6, 1) != (3 << 17 | 1 << 16 | 0xffec) or
            plan(6, 2, -10, 6, 6, 0) != (4 << 17 | 0xfff1) or
            plan(3, 4, 10, 6, 6, 1) != (1 << 17 | 10)):
        raise RuntimeError("Unexpected Élan scheduling ABI")


if __name__ == "__main__":
    check(sys.argv[1])
