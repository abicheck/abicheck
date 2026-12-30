# SPDX-License-Identifier: Apache-2.0
"""Bits in the optional SysV return-state evidence for an ELF export."""

from enum import IntFlag


class ReturnState(IntFlag):
    RBX = 1
    RSP = 2
    MXCSR = 4
    X87 = 8
    DF = 16


STATE_NAMES = {
    ReturnState.RBX: "RBX",
    ReturnState.RSP: "RSP",
    ReturnState.MXCSR: "MXCSR control bits",
    ReturnState.X87: "x87 control word",
    ReturnState.DF: "direction flag (DF)",
}
STATE_MASK = sum(STATE_NAMES)
