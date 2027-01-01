# SPDX-License-Identifier: Apache-2.0
"""Bits in the optional SysV return-state evidence for an ELF export."""

from enum import IntFlag


class ReturnState(IntFlag):
    RBX = 1
    RSP = 2
    MXCSR = 4
    X87 = 8
    DF = 16
    RBP = 32
    R12 = 64
    R13 = 128
    R14 = 256
    R15 = 512
    MMX = 1024


STATE_NAMES = {
    ReturnState.RBX: "RBX",
    ReturnState.RSP: "RSP",
    ReturnState.MXCSR: "MXCSR control bits",
    ReturnState.X87: "x87 control word",
    ReturnState.DF: "direction flag (DF)",
    ReturnState.RBP: "RBP",
    ReturnState.R12: "R12",
    ReturnState.R13: "R13",
    ReturnState.R14: "R14",
    ReturnState.R15: "R15",
    ReturnState.MMX: "x87 mode after MMX",
}
STATE_MASK = sum(STATE_NAMES)
