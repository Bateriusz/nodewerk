# Nodewerk NW-01 Build Profiles Contract
# Defines dev, release, and compact_experiment profiles for Windows 11 x64 C++20 builds.
# - Authoring/compiler targets (future NW-02..NW-09) may use the C++ standard library.
# - Player and measurement fixture targets disable exceptions (/EHs-c-, _HAS_EXCEPTIONS=0)
#   and RTTI (/GR-), avoid heavy STL dependencies, and retain platform security mitigations.
# - CRT elimination (/NODEFAULTLIB) is strictly an opt-in experiment
#   (NW_ENABLE_CRT_ELIMINATION_EXPERIMENT=ON) with explicit initialization/cleanup obligations.
# - Unsafe section merging (/MERGE:.rdata=.text /ALIGN:16) is strictly an opt-in experiment
#   (NW_ENABLE_UNSAFE_SECTION_MERGE_EXPERIMENT=ON) preserved to reproduce CFG/CET loader conflict.

set(NW_ALLOWED_PROFILES "dev" "release" "compact_experiment")
if(NOT DEFINED NW_BUILD_PROFILE)
    set(NW_BUILD_PROFILE "release" CACHE STRING "Nodewerk build profile (dev, release, compact_experiment)")
endif()
set_property(CACHE NW_BUILD_PROFILE PROPERTY STRINGS ${NW_ALLOWED_PROFILES})

if(NOT NW_BUILD_PROFILE IN_LIST NW_ALLOWED_PROFILES)
    message(FATAL_ERROR "Invalid NW_BUILD_PROFILE='${NW_BUILD_PROFILE}'. Expected one of: ${NW_ALLOWED_PROFILES}")
endif()

option(NW_ENABLE_CRT_ELIMINATION_EXPERIMENT
    "Explicit opt-in experiment for /NODEFAULTLIB CRT elimination (requires custom entry and obligations)"
    OFF)

option(NW_ENABLE_UNSAFE_SECTION_MERGE_EXPERIMENT
    "Explicit opt-in compact experiment testing /MERGE:.rdata=.text and /ALIGN:16 with /guard:cf and /CETCOMPAT retained"
    OFF)

option(NW_CI_FAST_BUILD
    "Nonshipping neutral CI witnesses: retain release semantics and hardening, omit LTO"
    OFF)
if(NW_CI_FAST_BUILD AND NOT NW_BUILD_PROFILE STREQUAL "release")
    message(FATAL_ERROR "NW_CI_FAST_BUILD is a separate release-semantics test configuration")
endif()

option(NW_USE_INBOX_UCRT
    "Link release players to the Windows inbox UCRT while keeping the MSVC C++/compiler runtime static"
    OFF)

# NW-07 capture controls are only available in the diagnostic sibling build.
# The release executable must never contain capture hooks, timing queries, or
# diagnostic tooling; keeping the option dev-only makes that a configure-time
# invariant rather than a review convention.
option(NW07_CAPTURE_CONTROLS
    "Compile NW-07 diagnostic capture controls (requires NW_BUILD_PROFILE=dev)"
    OFF)
if(NW07_CAPTURE_CONTROLS AND NOT NW_BUILD_PROFILE STREQUAL "dev")
    message(FATAL_ERROR
        "NW07_CAPTURE_CONTROLS requires NW_BUILD_PROFILE=dev; release players must not contain capture controls")
endif()

# MSVC's CMake default CXX flags contain /EHsc. A player profile then
# supplies /EHs-c-, producing D9025 twice for every translation unit.
# Move only that inherited default to a target-aware directory option:
# authoring/compiler targets retain /EHsc, player targets get only the
# existing no-exceptions flag. Do not edit the user/cache toolchain flags.
if(MSVC)
    set(_nw_inherited_cxx_flags "${CMAKE_CXX_FLAGS}")
    string(REGEX REPLACE "(^|[ \t])[-/]EHsc([ \t]|$)" "\\1\\2"
        CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS}")
    if(NOT "${_nw_inherited_cxx_flags}" STREQUAL "${CMAKE_CXX_FLAGS}")
        add_compile_options("$<$<AND:$<COMPILE_LANGUAGE:CXX>,$<NOT:$<BOOL:$<TARGET_PROPERTY:NW_PLAYER_PROFILE>>>>:/EHsc>")
    endif()
    unset(_nw_inherited_cxx_flags)
endif()

function(nw_apply_player_profile target_name)
    # The package reader already has a deliberately quiet native warning
    # policy in the root/Studio builds. Select it directly, not by overriding
    # a previously added /W4 (or -Wall); all other targets keep /WX and /W4.
    set(_nw_quiet_reader OFF)
    if(ARGC GREATER 1)
        if(NOT ARGC EQUAL 2 OR NOT ARGV1 STREQUAL "QUIET_PACKAGE_READER")
            message(FATAL_ERROR "Unknown player profile option for ${target_name}")
        endif()
        set(_nw_quiet_reader ON)
    endif()
    set_property(TARGET ${target_name} PROPERTY NW_PLAYER_PROFILE TRUE)
    target_compile_features(${target_name} PRIVATE cxx_std_20)
    target_compile_definitions(${target_name} PRIVATE
        _HAS_EXCEPTIONS=0
        WIN32_LEAN_AND_MEAN
        NOMINMAX
    )

    if(NW_BUILD_PROFILE STREQUAL "dev")
        target_compile_definitions(${target_name} PRIVATE
            NW_PROFILE_DEV=1
            NW_ENABLE_D3D12_VALIDATION=1
            NW_DEPENDENCY_CLOSURE="dev"
            NW07_CAPTURE_CONTROLS=$<BOOL:${NW07_CAPTURE_CONTROLS}>
        )
    elseif(NW_BUILD_PROFILE STREQUAL "release")
        target_compile_definitions(${target_name} PRIVATE
            NW_PROFILE_RELEASE=1
            NW_ENABLE_D3D12_VALIDATION=0
            NW_DEPENDENCY_CLOSURE="release"
            NW07_CAPTURE_CONTROLS=0
            NDEBUG
        )
    elseif(NW_BUILD_PROFILE STREQUAL "compact_experiment")
        target_compile_definitions(${target_name} PRIVATE
            NW_PROFILE_COMPACT_EXPERIMENT=1
            NW_ENABLE_D3D12_VALIDATION=0
            NW_DEPENDENCY_CLOSURE="compact_experiment"
            NW07_CAPTURE_CONTROLS=0
            NDEBUG
        )
        if(NW_ENABLE_CRT_ELIMINATION_EXPERIMENT)
            target_compile_definitions(${target_name} PRIVATE NW_CRT_EXPERIMENT=1)
        endif()
    endif()

    if(MSVC)
        # Shared player constraints across clang-cl and cl.exe:
        # 1. Disable C++ exceptions (/EHs-c-) and RTTI (/GR-)
        # 2. Preserve platform security mitigations (/GS, /guard:cf)
        # 3. Deterministic reproducible builds (/Brepro)
        if(_nw_quiet_reader)
            target_compile_options(${target_name} PRIVATE /W0)
        else()
            target_compile_options(${target_name} PRIVATE /W4)
        endif()
        target_compile_options(${target_name} PRIVATE
            /WX
            /EHs-c-
            /GR-
            /GS
            /guard:cf
            /Zc:inline
            /Gw
            /Gy
            /GF
            /Brepro
        )
        if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
            target_compile_options(${target_name} PRIVATE
                -Wno-c++98-compat
                -Wno-c++98-compat-pedantic
                /clang:-ffile-prefix-map=${CMAKE_SOURCE_DIR}=.
            )
        endif()

        # Linker security mitigations retained across all profiles (no speculative disabling)
        target_link_options(${target_name} PRIVATE
            /DYNAMICBASE
            /HIGHENTROPYVA
            /NXCOMPAT
            /CETCOMPAT
            /guard:cf
            /Brepro
            /INCREMENTAL:NO
        )

        if(NW_BUILD_PROFILE STREQUAL "dev")
            set_property(TARGET ${target_name} PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreadedDebugDLL")
            target_compile_options(${target_name} PRIVATE /Od /Zi)
            target_link_options(${target_name} PRIVATE /DEBUG:FULL)
        elseif(NW_BUILD_PROFILE STREQUAL "release")
            # Fully static CRT (equivalent to /MT): supplies native startup (mainCRTStartup), /GS security
            # cookie support, and the floating-point ABI marker in one supported
            # configuration. This avoids both the forbidden vcruntime140 DLL imports and
            # the incomplete split linkage that would otherwise omit startup code.
            set_property(TARGET ${target_name} PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded")
            target_compile_options(${target_name} PRIVATE /O1 /Os)
            target_compile_definitions(${target_name} PRIVATE
                NW_CRT_LINKAGE_STATIC=1)
            if(NW_CI_FAST_BUILD)
                if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
                    target_compile_options(${target_name} PRIVATE -fno-lto)
                else()
                    target_compile_options(${target_name} PRIVATE /GL-)
                    target_link_options(${target_name} PRIVATE /LTCG:OFF)
                endif()
            elseif(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
                target_compile_options(${target_name} PRIVATE -flto=thin)
            else()
                target_compile_options(${target_name} PRIVATE /GL)
                target_link_options(${target_name} PRIVATE /LTCG)
            endif()
            target_link_options(${target_name} PRIVATE
                /OPT:REF
                /OPT:ICF=4
                /PDBALTPATH:%_PDB%
            )
            if(NW_USE_INBOX_UCRT)
                # Windows 11 supplies ucrtbase.dll as an inbox component and
                # the release dependency contract explicitly allowlists it.
                # Preserve the static MSVC C++ runtime/startup/security support
                # while replacing only the static UCRT archive.
                target_compile_definitions(${target_name} PRIVATE
                    NW_UCRT_LINKAGE_INBOX=1)
                target_link_options(${target_name} PRIVATE
                    /NODEFAULTLIB:libucrt.lib
                    /DEFAULTLIB:ucrt.lib
                )
            endif()
        elseif(NW_BUILD_PROFILE STREQUAL "compact_experiment")
            # Fully static CRT (/MT) baseline; /NODEFAULTLIB remains an explicit experiment.
            set_property(TARGET ${target_name} PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded")
            target_compile_options(${target_name} PRIVATE /O1 /Os)
            target_compile_definitions(${target_name} PRIVATE
                NW_CRT_LINKAGE_STATIC=1)
            if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
                target_compile_options(${target_name} PRIVATE -flto)
            else()
                target_compile_options(${target_name} PRIVATE /GL)
                target_link_options(${target_name} PRIVATE /LTCG)
            endif()
            target_link_options(${target_name} PRIVATE
                /OPT:REF
                /OPT:ICF=8
                /PDBALTPATH:%_PDB%
            )
            if(NW_ENABLE_UNSAFE_SECTION_MERGE_EXPERIMENT)
                target_link_options(${target_name} PRIVATE
                    /MERGE:.rdata=.text
                    /ALIGN:16
                )
            endif()
            if(NW_ENABLE_CRT_ELIMINATION_EXPERIMENT)
                # Explicit CRT-elimination experiment obligations:
                # Must provide WinMainCRTStartup / mainCRTStartup, __security_init_cookie, _fltused,
                # and deterministic GPU/COM cleanup before ExitProcess.
                target_link_options(${target_name} PRIVATE
                    /NODEFAULTLIB
                    /ENTRY:mainCRTStartup
                )
            endif()
        endif()
        # Ninja already schedules independent link targets. Only an explicitly
        # isolated single-target owner may consume its whole child budget;
        # multi-target builds use one backend slot to avoid nested CPU multiplication.
        if("$ENV{GITHUB_ACTIONS}" STREQUAL "true")
            set(_nw_link_threads 1)
            if(target_name STREQUAL "nw05_generated_player" AND DEFINED NW_CI_SPECIALIZED_LINK_THREADS)
                if(NOT NW_CI_SPECIALIZED_LINK_THREADS MATCHES "^[1-9][0-9]*$")
                    message(FATAL_ERROR "invalid specialized link CPU budget")
                endif()
                set(_nw_link_threads "${NW_CI_SPECIALIZED_LINK_THREADS}")
            endif()
            if(DEFINED NW_CI_SINGLE_LINK_TARGET AND "${target_name}" STREQUAL "${NW_CI_SINGLE_LINK_TARGET}")
                if(NOT target_name MATCHES "^(nw_film_player|nw_procedural_image_player|nw_package_player_fixture)$"
                   OR NOT DEFINED NW_CI_SINGLE_LINK_THREADS
                   OR NOT NW_CI_SINGLE_LINK_THREADS MATCHES "^[1-9][0-9]*$")
                    message(FATAL_ERROR "invalid isolated single-target link budget")
                endif()
                set(_nw_link_threads "${NW_CI_SINGLE_LINK_THREADS}")
            endif()
            if(DEFINED ENV{NW_CI_CPU_SLOTS} AND _nw_link_threads GREATER "$ENV{NW_CI_CPU_SLOTS}")
                message(FATAL_ERROR "link budget exceeds assigned child CPU slots")
            endif()
            if(CMAKE_CXX_COMPILER_ID STREQUAL "MSVC")
                target_link_options(${target_name} PRIVATE /TIME)
                if(NOT NW_CI_FAST_BUILD AND NOT NW_BUILD_PROFILE STREQUAL "dev")
                    # MSVC accepts 1..8 code-generation threads.
                    if(_nw_link_threads GREATER 8)
                        set(_nw_link_threads 8)
                    endif()
                    target_link_options(${target_name} PRIVATE "/CGTHREADS:${_nw_link_threads}")
                endif()
            elseif(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
                target_link_options(${target_name} PRIVATE "/threads:${_nw_link_threads}")
                if(NW_BUILD_PROFILE STREQUAL "release" AND NOT NW_CI_FAST_BUILD)
                    # Never share across independent roots or untrusted runs.
                    target_link_options(${target_name} PRIVATE
                        "/opt:lldltojobs=${_nw_link_threads}"
                        "/lldltocache:${CMAKE_CURRENT_BINARY_DIR}/thinlto-cache"
                        "/lldltocachepolicy:cache_size_bytes=512m")
                endif()
            endif()
        endif()
    else()
        # Host simulation / syntax verification flags on non-MSVC hosts
        if(_nw_quiet_reader)
            target_compile_options(${target_name} PRIVATE -w)
        else()
            target_compile_options(${target_name} PRIVATE -Wall -Wextra)
        endif()
        target_compile_options(${target_name} PRIVATE
            -Werror
            -fno-exceptions
            -fno-rtti
            -fstack-protector-strong
            -ffile-prefix-map=${CMAKE_SOURCE_DIR}=.
        )
    endif()
endfunction()
