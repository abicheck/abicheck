import AbiLean.HiddenContracts

/- Evidence floors for bounded ABI witnesses. The observable projections are
   premises of this model. Native replay checks those premises separately. -/
namespace AbiLean.CAbiEvidenceFloor

open AbiLean.HiddenContracts

inductive Evidence
  | l0 | l2 | l4 | frozenClient
  deriving DecidableEq

inductive Contract
  | cNamedCallAllocation | cRecursiveAggregateClassification | cPackedAggregateClassification | cAggregateReturn | cUnionTransport | cBitFieldTransport | cNestedBitFields | cPackedBitFields | cUnnamedBitFields | cSignedBitFields | cUnionNamedBitFields | cUnionZeroBitFields | cX87Transport | cVariadicCursor | cVectorStack | cOveralignedStack | cAlignedHiddenResult | cFlexibleRows | cFlexibleCallbacks | cCxxInvisibleCall
  | cDeclaration | cxxDeclaration | cxxVirtualSlots | cxxVirtualDiamondDispatch | cxxNamedVttDispatch | cxxStrippedVttDispatch | cxxBaseOffsets
  | cxxNamedVttLifetime | cxxStrippedVttLifetime
  | cxxExportedNestedVtt | cxxLocalNestedVtt
  | cxxVirtualBaseOffsets | cxxVirtualDiamondOffsets | cxxEmptyBaseAddresses
  | cxxBaseTailPadding | cxxOverlappingMemberPadding
  | cxxEmptyMemberIdentity | cxxEmptyMemberDesignatorOrder | cxxMixedEmptyBase
  | cxxNestedBasePadding | cxxNestedMemberPadding | cxxUniqueBinding | cxxUniqueNamespace | cxxUniqueRetention | cxxGuardRetry
  | cxxStaticGuardExport | cxxStaticGuardSharing | cxxGuardContention | cxxGuardAbortWaiter
  | cxxGuardMultipleWaiters | cxxGuardReentry | cxxGuardWeakBinding | cxxGuardWeakScope
  | cxxGuardMixedScope | cxxGuardThirdScope | cxxGuardLoadTiming | cxxGuardLazyPlt | cxxGuardVersionedPlt
  | cxxGuardConcurrentPlt | cxxGuardNeededNode | cxxGuardNeededSymbol | cxxGuardUnversionedNeed
  | cxxGuardTransitiveNeed | cxxGuardWeakNeed | cxxGuardWeakImportNeed
  | cxxVirtualBaseInsertion | cxxVirtualBaseRemoval
  | cxxIndirectInsertion | cxxIndirectRemoval | cxxIndirectRelocation
  | cxxDeclaredCast | cxxHiddenCast | cxxExportedRttiCast
  | cxxExceptionSelection | cxxUnwindCleanup | cxxNestedRethrow | cxxExceptionRetention | cxxExceptionDestructionThread | cxxExceptionProviderUnload
  | cxxExportedBaseCatch | cxxDeclaredBaseCatch | cxxDiamondBaseCatch | cxxDiamondPublicPathCatch | cxxDiamondJointCatch | cxxDiamondPrivateCatch
  | cxxDiamondRankedJointCatch | cxxDiamondOuterAccessCatch | cxxDiamondFullRuntimeCatch
  | cxxMemberPointerAdjustment | cxxHiddenDataMember | cxxHiddenFunctionMember
  | cxxMemberPointerParameter | cxxStoredMemberOffsets
  | cxxNestedOrder | cxxNestedRegisterClass | cxxWideVectorTargetArgument | cxxWideVectorTargetReturn | cxxWideVectorSsePressure | cxxWideVectorMixedRollback | cxxWideVectorPrefixReclassification | cxxWideVectorInvisibleReference | cxxWideVectorSretRollback | cxxWideVectorLocalTargetReturn | cxxWideVectorLocalTargetArgument | cxxWideVectorLocalTargetLastPair | cxxWideVectorLocalTargetPartialStack | cxxWideVectorLocalTargetMixedRollback | cxxWideVectorLocalTargetSretRollback | cxxWideVectorLocalTargetTwoArguments | cxxVector512LocalTargetArgument | cxxVector512LocalTargetReturn | cxxVector512LocalTargetXmmPressure | cxxVector512LocalTargetYmmPressure | cxxVector512LocalTargetMixedRollback | cxxVector512LocalTargetSretRollback | cxxVector512TuArgument | cxxVector512TuReturn | cxxVector512LocalTargetTwoArguments | cxxVector512MixedWidthArguments
  | cxxNontrivialCopyParameter | cxxNontrivialDestructorReturn
  | cxxMoveConstructorCall | cxxGccInheritedImmovable
  | deletingDestructor | completeDestructor | baseDestructor
  | placementCleanup | virtualDeallocation
  | secondaryCompleteThunk | secondaryDeletingThunk
  | hiddenSecondaryCompleteSlot | hiddenSecondaryDeletingSlot
  | virtualBaseCompleteThunk | virtualBaseDeletingThunk
  | hiddenVirtualBaseCompleteSlot | hiddenVirtualBaseDeletingSlot | virtualDestructorVcall | virtualMethodVcall | covariantVirtualResultWord | covariantReceiverWord | localCovariantReceiverWord | localCovariantResultWord | localCovariantResultRttiWord | localCovariantBaseRttiWord | localCovariantLeafRttiWord | localCovariantNonleafRttiWord | localCovariantTableRttiWord | unanchoredCovariantResult | unnamedCovariantThunk
  | offsetZeroCovariance | adjustedCovariance | virtualBaseCovariance
  | cxxElfDefault | cxxElfBinding | cxxElfNode
  | tlsStorage | tlsSize | tlsAlignment
  | tlsInitialValue | tlsThreadExit
  | tlsRequiredInitializer | tlsWeakFirstAccess
  | tlsHookVersionBinding | tlsHookVersionNode | tlsInterposition | tlsDlopenScope
  | tlsWeakNeedGate | tlsWeakNeedLifecycle | tlsNamespaceIsolation
  | tlsPendingDlclose | tlsNodeleteRetention | tlsNamespaceClose | tlsTwoWorkers
  | tlsCrossDsoMembership | tlsCrossDsoOrder | tlsReentrantRegistration | tlsReentrantOrder
  | copiedList | crossFileReader | indirectReader | literalTag | literalFormat
  | ownership | capacity | callback | lifecycle
  deriving DecidableEq

def inventory : List (String × Contract) :=
  [("c-declaration", .cDeclaration), ("cxx-declaration", .cxxDeclaration),
   ("sysv-named-call-allocation-composition", .cNamedCallAllocation),
   ("sysv-recursive-aggregate-classification", .cRecursiveAggregateClassification),
   ("sysv-packed-aggregate-classification", .cPackedAggregateClassification),
   ("sysv-aggregate-return-composition", .cAggregateReturn),
   ("sysv-union-transport-composition", .cUnionTransport),
   ("sysv-bit-field-transport-composition", .cBitFieldTransport),
   ("sysv-nested-bit-field-transport", .cNestedBitFields),
   ("sysv-packed-bit-field-transport", .cPackedBitFields),
   ("sysv-unnamed-bit-field-compiler-transport", .cUnnamedBitFields),
   ("sysv-named-bit-field-signedness", .cSignedBitFields),
   ("sysv-union-named-bit-field-transport", .cUnionNamedBitFields),
   ("sysv-union-zero-width-bit-field-compiler-transport", .cUnionZeroBitFields),
   ("sysv-x87-transport-composition", .cX87Transport),
   ("sysv-variadic-cursor-composition", .cVariadicCursor),
   ("sysv-full-width-vector-stack-composition", .cVectorStack),
   ("sysv-overaligned-record-stack-composition", .cOveralignedStack),
   ("sysv-aligned-hidden-result-storage", .cAlignedHiddenResult),
   ("sysv-flexible-array-row-stride", .cFlexibleRows),
   ("sysv-flexible-array-callback-transport", .cFlexibleCallbacks),
   ("cxx-sysv-invisible-call-composition", .cCxxInvisibleCall),
   ("virtual-slots", .cxxVirtualSlots), ("cxx-virtual-diamond-dispatch", .cxxVirtualDiamondDispatch),
   ("cxx-named-vtt-construction-dispatch", .cxxNamedVttDispatch),
   ("cxx-stripped-vtt-construction-dispatch", .cxxStrippedVttDispatch),
   ("cxx-named-vtt-lifetime-dispatch", .cxxNamedVttLifetime),
   ("cxx-stripped-vtt-lifetime-dispatch", .cxxStrippedVttLifetime),
   ("cxx-exported-nested-vtt-routes", .cxxExportedNestedVtt),
   ("cxx-local-nested-vtt-routes", .cxxLocalNestedVtt), ("base-offsets", .cxxBaseOffsets),
   ("virtual-base-offsets", .cxxVirtualBaseOffsets), ("virtual-diamond-offsets", .cxxVirtualDiamondOffsets),
   ("empty-base-addresses", .cxxEmptyBaseAddresses),
   ("base-tail-padding-address", .cxxBaseTailPadding),
   ("overlapping-member-padding-address", .cxxOverlappingMemberPadding),
   ("overlapping-empty-member-identity", .cxxEmptyMemberIdentity),
   ("overlapping-empty-member-designator-order", .cxxEmptyMemberDesignatorOrder),
   ("mixed-empty-base-address-conflict", .cxxMixedEmptyBase),
   ("nested-base-tail-padding", .cxxNestedBasePadding),
   ("nested-overlapping-member-tail-padding", .cxxNestedMemberPadding),
   ("template-static-gnu-unique-binding", .cxxUniqueBinding),
   ("template-static-namespace-sharing", .cxxUniqueNamespace),
   ("hidden-static-guard-exception-retry", .cxxGuardRetry),
   ("hidden-static-guard-concurrent-publication", .cxxGuardContention),
   ("hidden-static-guard-abort-with-waiter", .cxxGuardAbortWaiter),
   ("hidden-static-guard-repeated-abort-with-waiters", .cxxGuardMultipleWaiters),
   ("hidden-static-guard-cross-slot-reentry", .cxxGuardReentry),
   ("static-guard-gnu-unique-to-weak", .cxxGuardWeakBinding),
   ("weak-static-guard-load-scope", .cxxGuardWeakScope),
   ("mixed-static-guard-load-scope", .cxxGuardMixedScope),
   ("static-guard-third-provider-preemption", .cxxGuardThirdScope),
   ("static-guard-late-third-provider-preemption", .cxxGuardLoadTiming),
   ("static-guard-late-plt-initializer-preemption", .cxxGuardLazyPlt),
   ("static-guard-versioned-late-plt-preemption", .cxxGuardVersionedPlt),
   ("static-guard-concurrent-versioned-plt-retry", .cxxGuardConcurrentPlt),
   ("static-guard-needed-version-node-gate", .cxxGuardNeededNode),
   ("static-guard-needed-version-symbol-resolution", .cxxGuardNeededSymbol),
   ("static-guard-unversioned-needed-fallback", .cxxGuardUnversionedNeed),
   ("static-guard-transitive-version-needs-only-provider", .cxxGuardTransitiveNeed),
   ("static-guard-weak-version-need-gate", .cxxGuardWeakNeed),
   ("static-guard-weak-import-with-version-need", .cxxGuardWeakImportNeed),
   ("static-guard-export-removal", .cxxStaticGuardExport),
   ("static-guard-namespace-sharing", .cxxStaticGuardSharing),
   ("template-static-gnu-unique-lookup-retention", .cxxUniqueRetention),
   ("virtual-base-insertion", .cxxVirtualBaseInsertion), ("virtual-base-removal", .cxxVirtualBaseRemoval),
   ("indirect-virtual-base-insertion", .cxxIndirectInsertion),
   ("indirect-virtual-base-removal", .cxxIndirectRemoval),
   ("indirect-virtual-base-relocation", .cxxIndirectRelocation),
   ("declared-dynamic-cast", .cxxDeclaredCast), ("hidden-dynamic-cast", .cxxHiddenCast),
   ("exported-rtti-dynamic-cast", .cxxExportedRttiCast),
   ("hidden-exception-selection", .cxxExceptionSelection), ("hidden-unwind-cleanup", .cxxUnwindCleanup),
   ("hidden-nested-rethrow", .cxxNestedRethrow), ("hidden-exception-retention", .cxxExceptionRetention),
   ("hidden-exception-destruction-thread", .cxxExceptionDestructionThread),
   ("hidden-exception-provider-unload", .cxxExceptionProviderUnload),
   ("exported-rtti-base-catch", .cxxExportedBaseCatch), ("declared-base-catch", .cxxDeclaredBaseCatch),
   ("declared-diamond-base-catch", .cxxDiamondBaseCatch),
   ("declared-diamond-public-path-catch", .cxxDiamondPublicPathCatch),
   ("declared-diamond-joint-catch", .cxxDiamondJointCatch),
   ("declared-diamond-private-path-catch", .cxxDiamondPrivateCatch),
   ("declared-diamond-ranked-joint-catch", .cxxDiamondRankedJointCatch),
   ("declared-diamond-outer-access-catch", .cxxDiamondOuterAccessCatch),
   ("declared-diamond-full-runtime-catch", .cxxDiamondFullRuntimeCatch),
   ("declared-member-pointer-base-adjustment", .cxxMemberPointerAdjustment),
   ("hidden-data-member-pointer", .cxxHiddenDataMember), ("hidden-function-member-pointer", .cxxHiddenFunctionMember),
   ("member-pointer-parameter-width", .cxxMemberPointerParameter),
   ("stored-member-pointer-offsets", .cxxStoredMemberOffsets),
   ("nested-eightbyte-order", .cxxNestedOrder), ("nested-eightbyte-register-class", .cxxNestedRegisterClass),
   ("cxx-wide-vector-target-argument", .cxxWideVectorTargetArgument),
   ("cxx-wide-vector-target-return", .cxxWideVectorTargetReturn),
   ("cxx-wide-vector-sse-pressure", .cxxWideVectorSsePressure),
   ("cxx-wide-vector-mixed-bank-rollback", .cxxWideVectorMixedRollback),
   ("cxx-wide-vector-prefix-reclassification", .cxxWideVectorPrefixReclassification),
   ("cxx-wide-vector-prefix-invisible-reference", .cxxWideVectorInvisibleReference),
   ("cxx-wide-vector-sret-mixed-bank-rollback", .cxxWideVectorSretRollback),
   ("cxx-wide-vector-local-target-argument", .cxxWideVectorLocalTargetArgument),
   ("cxx-wide-vector-local-target-last-xmm-pair", .cxxWideVectorLocalTargetLastPair),
   ("cxx-wide-vector-local-target-mixed-rollback", .cxxWideVectorLocalTargetMixedRollback),
   ("cxx-wide-vector-local-target-partial-stack", .cxxWideVectorLocalTargetPartialStack),
   ("cxx-wide-vector-local-target-return", .cxxWideVectorLocalTargetReturn),
   ("cxx-wide-vector-local-target-sret-rollback", .cxxWideVectorLocalTargetSretRollback),
   ("cxx-wide-vector-local-target-two-arguments", .cxxWideVectorLocalTargetTwoArguments),
   ("cxx-vector512-local-target-argument", .cxxVector512LocalTargetArgument),
   ("cxx-vector512-local-target-mixed-rollback", .cxxVector512LocalTargetMixedRollback),
   ("cxx-vector512-local-target-return", .cxxVector512LocalTargetReturn),
   ("cxx-vector512-local-target-sret-rollback", .cxxVector512LocalTargetSretRollback),
   ("cxx-vector512-local-target-two-arguments", .cxxVector512LocalTargetTwoArguments),
   ("cxx-vector512-mixed-width-arguments", .cxxVector512MixedWidthArguments),
   ("cxx-vector512-tu-argument", .cxxVector512TuArgument),
   ("cxx-vector512-tu-return", .cxxVector512TuReturn),
   ("cxx-vector512-local-target-xmm-pressure", .cxxVector512LocalTargetXmmPressure),
   ("cxx-vector512-local-target-ymm-pressure", .cxxVector512LocalTargetYmmPressure),
   ("nontrivial-copy-parameter", .cxxNontrivialCopyParameter),
   ("nontrivial-destructor-return", .cxxNontrivialDestructorReturn),
   ("move-constructor-call-transport", .cxxMoveConstructorCall),
   ("gcc-inherited-immovable-argument", .cxxGccInheritedImmovable),
   ("deleting-destructor-export", .deletingDestructor), ("complete-destructor-export", .completeDestructor),
   ("base-destructor-export", .baseDestructor), ("hidden-placement-cleanup", .placementCleanup),
   ("hidden-virtual-deallocation", .virtualDeallocation),
   ("secondary-complete-destructor-thunk-export", .secondaryCompleteThunk),
   ("secondary-deleting-destructor-thunk-export", .secondaryDeletingThunk),
   ("hidden-secondary-complete-destructor-slot", .hiddenSecondaryCompleteSlot),
   ("hidden-secondary-deleting-destructor-slot", .hiddenSecondaryDeletingSlot),
   ("virtual-base-complete-destructor-thunk-export", .virtualBaseCompleteThunk),
   ("virtual-base-deleting-destructor-thunk-export", .virtualBaseDeletingThunk),
   ("hidden-virtual-base-complete-destructor-slot", .hiddenVirtualBaseCompleteSlot),
   ("hidden-virtual-base-deleting-destructor-slot", .hiddenVirtualBaseDeletingSlot),
   ("virtual-base-destructor-vcall-word", .virtualDestructorVcall),
   ("virtual-base-method-vcall-word", .virtualMethodVcall),
   ("covariant-virtual-result-vbase-word", .covariantVirtualResultWord),
   ("covariant-virtual-receiver-vcall-word", .covariantReceiverWord),
   ("local-covariant-virtual-receiver-vcall-word", .localCovariantReceiverWord),
   ("local-covariant-virtual-result-vbase-word", .localCovariantResultWord),
   ("covariant-virtual-result-local-rtti-vbase-word", .localCovariantResultRttiWord),
   ("covariant-virtual-result-local-base-rtti-vbase-word", .localCovariantBaseRttiWord),
   ("covariant-virtual-result-local-leaf-rtti-vbase-word", .localCovariantLeafRttiWord),
   ("covariant-virtual-result-local-nonleaf-rtti-vbase-word", .localCovariantNonleafRttiWord),
   ("covariant-virtual-result-local-primary-vtable-word", .localCovariantTableRttiWord),
   ("covariant-virtual-result-without-anchors", .unanchoredCovariantResult),
   ("covariant-virtual-result-with-unnamed-thunk", .unnamedCovariantThunk),
   ("offset-zero-covariant-narrowing", .offsetZeroCovariance),
   ("adjusted-covariant-return", .adjustedCovariance),
   ("virtual-base-covariant-return", .virtualBaseCovariance),
   ("cxx-elf-default-version-switch", .cxxElfDefault), ("cxx-elf-alias-retirement", .cxxElfBinding),
   ("cxx-elf-node-retirement", .cxxElfNode),
   ("elf-tls-storage-kind", .tlsStorage), ("elf-tls-symbol-size", .tlsSize),
   ("elf-tls-object-alignment", .tlsAlignment),
   ("hidden-tls-initial-value", .tlsInitialValue), ("hidden-tls-thread-exit-callback", .tlsThreadExit),
   ("elf-tls-initializer-required-binding", .tlsRequiredInitializer),
   ("tls-initializer-weak-first-access", .tlsWeakFirstAccess),
   ("elf-tls-hook-version-binding", .tlsHookVersionBinding),
   ("elf-tls-hook-version-node", .tlsHookVersionNode),
   ("elf-tls-weak-version-need-gate", .tlsWeakNeedGate),
   ("elf-tls-weak-version-need-lifecycle", .tlsWeakNeedLifecycle),
   ("elf-tls-symbolic-interposition", .tlsInterposition),
   ("elf-tls-dlopen-scope-and-promotion", .tlsDlopenScope),
   ("elf-tls-dlmopen-namespace-isolation", .tlsNamespaceIsolation),
   ("hidden-tls-pending-dlclose", .tlsPendingDlclose),
   ("hidden-tls-dlmopen-close-and-reload", .tlsNamespaceClose),
   ("hidden-tls-two-worker-close-and-reload", .tlsTwoWorkers),
   ("elf-tls-nodelete-retention", .tlsNodeleteRetention),
   ("hidden-cross-dso-tls-destructor-membership", .tlsCrossDsoMembership),
   ("hidden-cross-dso-tls-destructor-order", .tlsCrossDsoOrder),
   ("hidden-reentrant-tls-destructor-registration", .tlsReentrantRegistration),
   ("hidden-reentrant-tls-destructor-order", .tlsReentrantOrder),
   ("copy", .copiedList), ("cross-tu", .crossFileReader), ("indirect", .indirectReader),
   ("format-selector", .literalTag), ("format-string", .literalFormat),
   ("ownership", .ownership), ("capacity", .capacity),
   ("callback", .callback), ("lifecycle", .lifecycle)]

theorem inventory_covers (contract : Contract) : contract ∈ inventory.map Prod.snd := by
  cases contract <;> decide

set_option maxRecDepth 2048 in
theorem inventory_has_unique_contracts : (inventory.map Prod.snd).Nodup := by decide

set_option maxRecDepth 2048 in
theorem inventory_has_unique_names : (inventory.map Prod.fst).Nodup := by decide

def minimum : Contract → Evidence
  | .cxxExportedRttiCast | .cxxExportedBaseCatch | .cxxNamedVttDispatch | .cxxNamedVttLifetime => .l0
  | .cxxExportedNestedVtt => .l0
  | .deletingDestructor | .completeDestructor | .baseDestructor => .l0
  | .secondaryCompleteThunk | .secondaryDeletingThunk | .virtualBaseCompleteThunk | .virtualBaseDeletingThunk => .l0
  | .cxxElfDefault | .cxxElfBinding | .cxxElfNode => .l0
  | .tlsStorage | .tlsSize => .l0
  | .tlsAlignment => .l2
  | .tlsInitialValue | .tlsThreadExit | .tlsDlopenScope | .tlsPendingDlclose
  | .tlsNamespaceIsolation | .tlsNamespaceClose | .tlsTwoWorkers => .frozenClient
  | .tlsNodeleteRetention => .l0
  | .tlsCrossDsoMembership | .tlsCrossDsoOrder => .frozenClient
  | .tlsReentrantRegistration | .tlsReentrantOrder => .frozenClient
  | .tlsRequiredInitializer | .tlsHookVersionBinding | .tlsHookVersionNode | .tlsInterposition => .l0
  | .tlsWeakNeedGate => .l0
  | .tlsWeakFirstAccess | .tlsWeakNeedLifecycle => .frozenClient
  | .cDeclaration | .cxxDeclaration | .cxxVirtualSlots | .cxxVirtualDiamondDispatch | .cxxBaseOffsets => .l2
  | .cNamedCallAllocation | .cRecursiveAggregateClassification | .cPackedAggregateClassification | .cAggregateReturn | .cUnionTransport | .cBitFieldTransport | .cNestedBitFields | .cPackedBitFields | .cSignedBitFields | .cUnionNamedBitFields | .cX87Transport | .cVariadicCursor | .cVectorStack | .cOveralignedStack | .cAlignedHiddenResult | .cFlexibleRows | .cFlexibleCallbacks | .cCxxInvisibleCall => .l2
  | .cxxVirtualBaseOffsets => .l0
  | .cxxVirtualDiamondOffsets | .cxxEmptyBaseAddresses => .l2
  | .cxxBaseTailPadding | .cxxOverlappingMemberPadding => .l2
  | .cxxUniqueBinding | .cxxStaticGuardExport | .cxxGuardWeakBinding | .cxxGuardNeededNode
  | .cxxGuardWeakNeed => .l0
  | .cxxUniqueNamespace | .cxxUniqueRetention | .cxxGuardRetry => .frozenClient
  | .cxxStaticGuardSharing | .cxxGuardContention | .cxxGuardAbortWaiter
  | .cxxGuardMultipleWaiters | .cxxGuardReentry | .cxxGuardWeakScope => .frozenClient
  | .cxxGuardMixedScope | .cxxGuardThirdScope | .cxxGuardLoadTiming
  | .cxxGuardLazyPlt | .cxxGuardVersionedPlt | .cxxGuardConcurrentPlt | .cxxGuardNeededSymbol
  | .cxxGuardUnversionedNeed | .cxxGuardTransitiveNeed | .cxxGuardWeakImportNeed => .frozenClient
  | .cxxEmptyMemberIdentity | .cxxEmptyMemberDesignatorOrder | .cxxMixedEmptyBase => .l2
  | .cxxNestedBasePadding | .cxxNestedMemberPadding => .l2
  | .cxxVirtualBaseInsertion | .cxxVirtualBaseRemoval => .l2
  | .cxxIndirectInsertion | .cxxIndirectRemoval | .cxxIndirectRelocation => .l2
  | .cxxDeclaredCast | .cxxDeclaredBaseCatch | .cxxDiamondBaseCatch | .cxxDiamondPublicPathCatch | .cxxDiamondJointCatch | .cxxDiamondPrivateCatch => .l2
  | .cxxDiamondRankedJointCatch | .cxxDiamondOuterAccessCatch | .cxxDiamondFullRuntimeCatch => .l2
  | .cxxMemberPointerAdjustment => .l2
  | .cxxMemberPointerParameter | .cxxStoredMemberOffsets => .l2
  | .cxxNestedOrder | .cxxNestedRegisterClass | .cxxWideVectorTargetArgument | .cxxWideVectorTargetReturn | .cxxWideVectorSsePressure | .cxxWideVectorMixedRollback | .cxxWideVectorPrefixReclassification | .cxxWideVectorInvisibleReference | .cxxWideVectorSretRollback | .cxxWideVectorLocalTargetReturn | .cxxWideVectorLocalTargetArgument | .cxxWideVectorLocalTargetLastPair | .cxxWideVectorLocalTargetPartialStack | .cxxWideVectorLocalTargetMixedRollback | .cxxWideVectorLocalTargetSretRollback | .cxxWideVectorLocalTargetTwoArguments | .cxxVector512LocalTargetArgument | .cxxVector512LocalTargetReturn | .cxxVector512LocalTargetXmmPressure | .cxxVector512LocalTargetYmmPressure | .cxxVector512LocalTargetMixedRollback | .cxxVector512LocalTargetSretRollback | .cxxVector512TuArgument | .cxxVector512TuReturn | .cxxVector512LocalTargetTwoArguments | .cxxVector512MixedWidthArguments => .l2
  | .cxxNontrivialCopyParameter | .cxxNontrivialDestructorReturn => .l2
  | .cxxMoveConstructorCall => .l2
  | .offsetZeroCovariance | .adjustedCovariance | .virtualBaseCovariance => .l2
  | .copiedList | .crossFileReader | .indirectReader | .literalTag | .literalFormat => .l4
  | .ownership | .capacity | .callback | .lifecycle => .l4
  | .cxxHiddenCast | .cUnnamedBitFields | .cUnionZeroBitFields => .frozenClient
  | .cxxNestedRethrow | .cxxExceptionRetention | .cxxExceptionDestructionThread | .cxxExceptionProviderUnload => .frozenClient
  | .cxxExceptionSelection | .cxxUnwindCleanup | .cxxStrippedVttDispatch | .cxxStrippedVttLifetime => .frozenClient
  | .cxxLocalNestedVtt => .frozenClient
  | .cxxHiddenDataMember | .cxxHiddenFunctionMember => .frozenClient
  | .cxxGccInheritedImmovable => .frozenClient
  | .placementCleanup | .virtualDeallocation => .frozenClient
  | .hiddenSecondaryCompleteSlot | .hiddenSecondaryDeletingSlot => .frozenClient
  | .hiddenVirtualBaseCompleteSlot | .hiddenVirtualBaseDeletingSlot | .virtualDestructorVcall | .virtualMethodVcall | .covariantVirtualResultWord | .covariantReceiverWord | .localCovariantReceiverWord | .localCovariantResultWord | .localCovariantResultRttiWord | .localCovariantBaseRttiWord | .localCovariantLeafRttiWord | .localCovariantNonleafRttiWord | .localCovariantTableRttiWord | .unanchoredCovariantResult | .unnamedCovariantThunk => .frozenClient

def rank : Evidence → Nat
  | .l0 => 0
  | .l2 => 1
  | .l4 => 2
  | .frozenClient => 3

/-- The bit denotes a change to a retained contract in this finite fragment.
    The all-false projection reflects indistinguishable control and break. -/
def observe (contract : Contract) (evidence : Evidence) (changed : Bool) : Bool :=
  match evidence, contract with
  | _, .cxxExportedRttiCast | _, .cxxExportedBaseCatch
  | _, .cxxNamedVttDispatch | _, .cxxNamedVttLifetime | _, .cxxExportedNestedVtt => changed
  | _, .deletingDestructor | _, .completeDestructor | _, .baseDestructor => changed
  | _, .secondaryCompleteThunk | _, .secondaryDeletingThunk
  | _, .virtualBaseCompleteThunk | _, .virtualBaseDeletingThunk => changed
  | _, .cxxElfDefault | _, .cxxElfBinding | _, .cxxElfNode => changed
  | _, .tlsStorage | _, .tlsSize | _, .tlsRequiredInitializer => changed
  | _, .tlsHookVersionBinding | _, .tlsHookVersionNode | _, .tlsInterposition => changed
  | _, .tlsNodeleteRetention | _, .tlsWeakNeedGate => changed
  | _, .cxxUniqueBinding | _, .cxxStaticGuardExport | _, .cxxGuardWeakBinding
  | _, .cxxGuardNeededNode | _, .cxxGuardWeakNeed | _, .cxxVirtualBaseOffsets => changed
  | .l0, _ => false
  | _, .tlsAlignment => changed
  | _, .cDeclaration | _, .cxxDeclaration | _, .cxxVirtualSlots | _, .cxxVirtualDiamondDispatch | _, .cxxBaseOffsets => changed
  | _, .cNamedCallAllocation | _, .cRecursiveAggregateClassification | _, .cPackedAggregateClassification | _, .cAggregateReturn | _, .cUnionTransport | _, .cBitFieldTransport | _, .cNestedBitFields | _, .cPackedBitFields | _, .cSignedBitFields | _, .cUnionNamedBitFields | _, .cX87Transport | _, .cVariadicCursor | _, .cVectorStack | _, .cOveralignedStack | _, .cAlignedHiddenResult | _, .cFlexibleRows | _, .cFlexibleCallbacks | _, .cCxxInvisibleCall => changed
  | _, .cxxVirtualDiamondOffsets | _, .cxxEmptyBaseAddresses => changed
  | _, .cxxBaseTailPadding | _, .cxxOverlappingMemberPadding => changed
  | _, .cxxEmptyMemberIdentity | _, .cxxEmptyMemberDesignatorOrder | _, .cxxMixedEmptyBase => changed
  | _, .cxxNestedBasePadding | _, .cxxNestedMemberPadding => changed
  | _, .cxxVirtualBaseInsertion | _, .cxxVirtualBaseRemoval => changed
  | _, .cxxIndirectInsertion | _, .cxxIndirectRemoval | _, .cxxIndirectRelocation => changed
  | _, .cxxDeclaredCast | _, .cxxDeclaredBaseCatch | _, .cxxDiamondBaseCatch | _, .cxxDiamondPublicPathCatch | _, .cxxDiamondJointCatch | _, .cxxDiamondPrivateCatch => changed
  | _, .cxxDiamondRankedJointCatch | _, .cxxDiamondOuterAccessCatch | _, .cxxDiamondFullRuntimeCatch => changed
  | _, .cxxMemberPointerAdjustment => changed
  | _, .cxxMemberPointerParameter | _, .cxxStoredMemberOffsets => changed
  | _, .cxxNestedOrder | _, .cxxNestedRegisterClass | _, .cxxWideVectorTargetArgument | _, .cxxWideVectorTargetReturn | _, .cxxWideVectorSsePressure | _, .cxxWideVectorMixedRollback | _, .cxxWideVectorPrefixReclassification | _, .cxxWideVectorInvisibleReference | _, .cxxWideVectorSretRollback | _, .cxxWideVectorLocalTargetReturn | _, .cxxWideVectorLocalTargetArgument | _, .cxxWideVectorLocalTargetLastPair | _, .cxxWideVectorLocalTargetPartialStack | _, .cxxWideVectorLocalTargetMixedRollback | _, .cxxWideVectorLocalTargetSretRollback | _, .cxxWideVectorLocalTargetTwoArguments | _, .cxxVector512LocalTargetArgument | _, .cxxVector512LocalTargetReturn | _, .cxxVector512LocalTargetXmmPressure | _, .cxxVector512LocalTargetYmmPressure | _, .cxxVector512LocalTargetMixedRollback | _, .cxxVector512LocalTargetSretRollback | _, .cxxVector512TuArgument | _, .cxxVector512TuReturn | _, .cxxVector512LocalTargetTwoArguments | _, .cxxVector512MixedWidthArguments => changed
  | _, .cxxNontrivialCopyParameter | _, .cxxNontrivialDestructorReturn => changed
  | _, .cxxMoveConstructorCall => changed
  | _, .offsetZeroCovariance | _, .adjustedCovariance | _, .virtualBaseCovariance => changed
  | .frozenClient, _ => changed
  | .l4, .copiedList | .l4, .crossFileReader | .l4, .indirectReader
  | .l4, .literalTag | .l4, .literalFormat => changed
  | .l4, .ownership | .l4, .capacity | .l4, .callback | .l4, .lifecycle => changed
  | _, _ => false

/-- Check the independently listed projection against the evidence table
    by reduction, leaving the exactness argument independent of table size. -/
private theorem observe_eq_gate (contract : Contract) (evidence : Evidence) :
    observe contract evidence = (fun changed => decide (rank (minimum contract) ≤ rank evidence) && changed) := by
  cases contract <;> cases evidence <;> rfl

theorem exact_iff_at_least_minimum (contract : Contract) (evidence : Evidence) :
    Exact (observe contract evidence) id ↔ rank (minimum contract) ≤ rank evidence := by
  rw [observe_eq_gate]
  constructor
  · intro h
    by_cases enough : rank (minimum contract) ≤ rank evidence
    · exact enough
    · have same := h.same_label false true (by simp [enough])
      cases same
  · intro enough
    exact ⟨id, by intro changed; simp [enough]⟩

theorem minimum_suffices (contract : Contract) :
    Exact (observe contract (minimum contract)) id :=
  (exact_iff_at_least_minimum contract (minimum contract)).mpr (Nat.le_refl _)

theorem lower_evidence_insufficient (contract : Contract) (evidence : Evidence)
    (lower : rank evidence < rank (minimum contract)) :
    ¬ Exact (observe contract evidence) id := by
  intro exactness
  exact Nat.not_le_of_gt lower ((exact_iff_at_least_minimum contract evidence).mp exactness)

private def lifecycleHistories : Nat → List (List Nat)
  | 0 => [[]]
  | n + 1 => [0, 1, 2].flatMap (fun selector =>
      (lifecycleHistories n).map (List.cons selector))

/-- Each bit says whether the call returns the failure sentinel instead of its payload. -/
private def lifecycleResults (changed : Bool) : Nat → List Nat → List Bool
  | _, [] => []
  | opens, selector :: tail =>
    let next := if selector == 1 then opens + 1 else opens
    (changed && selector == 0 && next == 2) :: lifecycleResults changed next tail

theorem lifecycle_initial_histories :
    ([1, 2, 3, 4].flatMap lifecycleHistories).length = 120 := by decide

theorem lifecycle_shortest_change :
    ([0, 1, 2].flatMap lifecycleHistories).all
      (fun history => lifecycleResults false 0 history == lifecycleResults true 0 history) = true ∧
    lifecycleResults true 0 [1, 1, 0] = [false, false, true] ∧
    lifecycleResults true 0 [1, 2, 1, 0] = [false, false, false, true] := by decide

def label : Evidence → String
  | .l0 => "L0"
  | .l2 => "L2"
  | .l4 => "L4"
  | .frozenClient => "frozen-client"

end AbiLean.CAbiEvidenceFloor
