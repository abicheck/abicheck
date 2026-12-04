# case137: Keep new dtags enabled in both releases. V2 adds one library
# search directory and keeps the same bindings and lookup semantics.
abicheck_add_case(case137_runpath_changed
    V1_SOURCES old/lib.c
    V2_SOURCES new/lib.c
    V1_LINK_OPTIONS -Wl,--enable-new-dtags
    V2_LINK_OPTIONS -Wl,-rpath,/opt/vendor/lib -Wl,--enable-new-dtags
    APP_SOURCES app.c
    PLATFORMS linux
)
