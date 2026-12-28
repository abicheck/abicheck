# SPDX-License-Identifier: Apache-2.0
"""Receiver and result adjustments of a stable covariant thunk."""

from .sysv_cxx_vtt_lifetime import Profile

WITNESS = "covariant-virtual-result-vbase-word"
RECEIVER_WITNESS = "covariant-virtual-receiver-vcall-word"
LOCAL_RESULT_RTTI_WITNESS = "covariant-virtual-result-local-rtti-vbase-word"
LOCAL_BASE_RTTI_WITNESS = "covariant-virtual-result-local-base-rtti-vbase-word"
LOCAL_LEAF_RTTI_WITNESS = "covariant-virtual-result-local-leaf-rtti-vbase-word"
LOCAL_NONLEAF_RTTI_WITNESS = "covariant-virtual-result-local-nonleaf-rtti-vbase-word"
LOCAL_TABLE_RTTI_WITNESS = "covariant-virtual-result-local-primary-vtable-word"
UNANCHORED_RESULT_WITNESS = "covariant-virtual-result-without-anchors"
UNNAMED_THUNK_WITNESS = "covariant-virtual-result-with-unnamed-thunk"
LOCAL_RESULT_WITNESS = "local-covariant-virtual-result-vbase-word"
LOCAL_RECEIVER_WITNESS = "local-covariant-virtual-receiver-vcall-word"
THUNK = "_ZTcv0_n32_v0_n24_N7Factory6selectEb"


def vbase_word(adjusted: bool) -> int:
    return 48 if adjusted else 16


def vcall_word(adjusted: bool) -> int:
    return 8 if adjusted else -24


def observe(profile: Profile) -> tuple[int, int]:
    receiver, result = profile
    return (200 if receiver else 0) + (202 if result else 101), 1
