# Nodewerk NW-01 Reproducible Toolchain Manifest Contract
# Pins and actively verifies the selected compiler/linker, Windows SDK, DXC,
# CMake/Ninja versions, minimum target Windows 11 build, and required feature manifest.
#
# There is exactly one authoritative version contract:
# benchmarks/toolchain-manifest.v1.json. The pins below are read from that JSON
# on every configure so bootstrap, doctor and this downstream verifier cannot
# drift to independently duplicated literals. Missing or malformed pins fail
# closed instead of silently falling back to a hard-coded value.

get_filename_component(_nw_repository_root "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(NW_TOOLCHAIN_MANIFEST_JSON "${_nw_repository_root}/benchmarks/toolchain-manifest.v1.json"
    CACHE FILEPATH "Authoritative NW-01 repository toolchain pin contract")
if(NOT EXISTS "${NW_TOOLCHAIN_MANIFEST_JSON}")
    message(FATAL_ERROR "[NW-TOOLCHAIN-ERR] Missing authoritative toolchain manifest: ${NW_TOOLCHAIN_MANIFEST_JSON}")
endif()
file(READ "${NW_TOOLCHAIN_MANIFEST_JSON}" _nw_toolchain_manifest_json)

string(JSON _nw_pinned_selected_toolchain GET "${_nw_toolchain_manifest_json}" selected_toolchain toolchain_id)
string(JSON _nw_pinned_cmake_version GET "${_nw_toolchain_manifest_json}" pinned_dependencies cmake_version)
string(JSON _nw_pinned_ninja_version GET "${_nw_toolchain_manifest_json}" pinned_dependencies ninja_version)
string(JSON _nw_pinned_windows_sdk_version GET "${_nw_toolchain_manifest_json}" pinned_dependencies windows_sdk_version)
string(JSON _nw_pinned_dxc_version GET "${_nw_toolchain_manifest_json}" pinned_dependencies dxc_version)

string(JSON _nw_evaluated_toolchain_count LENGTH "${_nw_toolchain_manifest_json}" evaluated_toolchains)
set(_nw_pinned_clang_version "")
set(_nw_pinned_msvc_compiler_version "")
set(_nw_pinned_msvc_linker_version "")
math(EXPR _nw_evaluated_toolchain_last "${_nw_evaluated_toolchain_count} - 1")
foreach(_nw_evaluated_index RANGE 0 ${_nw_evaluated_toolchain_last})
    string(JSON _nw_evaluated_toolchain_id GET "${_nw_toolchain_manifest_json}" evaluated_toolchains ${_nw_evaluated_index} toolchain_id)
    string(JSON _nw_evaluated_compiler_version GET "${_nw_toolchain_manifest_json}" evaluated_toolchains ${_nw_evaluated_index} compiler_version)
    string(JSON _nw_evaluated_linker_version GET "${_nw_toolchain_manifest_json}" evaluated_toolchains ${_nw_evaluated_index} linker_version)
    if(_nw_evaluated_toolchain_id STREQUAL "clang-cl-lld")
        set(_nw_pinned_clang_version "${_nw_evaluated_compiler_version}")
    elseif(_nw_evaluated_toolchain_id STREQUAL "msvc-ltcg")
        set(_nw_pinned_msvc_compiler_version "${_nw_evaluated_compiler_version}")
        set(_nw_pinned_msvc_linker_version "${_nw_evaluated_linker_version}")
    endif()
endforeach()
if(_nw_pinned_clang_version STREQUAL ""
   OR _nw_pinned_msvc_compiler_version STREQUAL ""
   OR _nw_pinned_msvc_linker_version STREQUAL "")
    message(FATAL_ERROR
        "[NW-TOOLCHAIN-ERR] Toolchain manifest '${NW_TOOLCHAIN_MANIFEST_JSON}' must record clang-cl-lld and msvc-ltcg evaluated toolchain versions.")
endif()

string(JSON _nw_minimum_tested_windows_build
    ERROR_VARIABLE _nw_minimum_tested_windows_build_error
    GET "${_nw_toolchain_manifest_json}" intended_minimum_windows_build)
if(_nw_minimum_tested_windows_build_error)
    string(JSON _nw_minimum_tested_windows_build GET "${_nw_toolchain_manifest_json}" minimum_tested_windows_build)
endif()

# The derived cache entries exist only for inspection/logging. FORCE guarantees
# a changed manifest pin wins over a stale value left in an existing build tree;
# there is no supported independent pin override.
set(NW_PINNED_TOOLCHAIN_ID "${_nw_pinned_selected_toolchain}" CACHE STRING "Selected toolchain ID (from toolchain manifest)" FORCE)
set(NW_PINNED_CLANG_VERSION "${_nw_pinned_clang_version}" CACHE STRING "Pinned LLVM clang-cl/lld-link version (from toolchain manifest)" FORCE)
set(NW_PINNED_MSVC_VERSION "${_nw_pinned_msvc_compiler_version}" CACHE STRING "Pinned MSVC cl.exe version (from toolchain manifest)" FORCE)
set(NW_PINNED_MSVC_LINKER_VERSION "${_nw_pinned_msvc_linker_version}" CACHE STRING "Pinned MSVC link.exe version (from toolchain manifest)" FORCE)
set(NW_PINNED_WINDOWS_SDK_VERSION "${_nw_pinned_windows_sdk_version}" CACHE STRING "Pinned Windows 11 SDK version (from toolchain manifest)" FORCE)
set(NW_PINNED_DXC_VERSION "${_nw_pinned_dxc_version}" CACHE STRING "Pinned offline DXC shader compiler version (from toolchain manifest)" FORCE)
set(NW_PINNED_CMAKE_VERSION "${_nw_pinned_cmake_version}" CACHE STRING "Pinned CMake version (from toolchain manifest)" FORCE)
set(NW_PINNED_NINJA_VERSION "${_nw_pinned_ninja_version}" CACHE STRING "Pinned Ninja version (from toolchain manifest)" FORCE)
set(NW_MIN_TESTED_WINDOWS_BUILD "${_nw_minimum_tested_windows_build}" CACHE STRING "Minimum target Windows 11 x64 build (from toolchain manifest)" FORCE)

set(NW_WINDOWS_SDK_VERSION "" CACHE STRING "Explicit Windows SDK version override or detected version")
set(NW_WINDOWS_SDK_ROOT "" CACHE PATH "Explicit Windows Kits 10 root directory")
set(NW_REQUIRED_FEATURE_MANIFEST "${_nw_repository_root}/benchmarks/capability-manifest.v1.json")
set(NW_DEPENDENCY_INVENTORY_JSON "${_nw_repository_root}/benchmarks/dependency-inventory.v1.json")

option(NW_ENFORCE_PINNED_TOOLCHAIN
    "Enforce exact pinned compiler, linker, Windows SDK, DXC, CMake, and Ninja versions during configure"
    ON)

function(nw_report_toolchain_drift drift_msg)
    if(NW_ENFORCE_PINNED_TOOLCHAIN)
        message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] ${drift_msg} (Set -DNW_ENFORCE_PINNED_TOOLCHAIN=OFF only for unpinned local exploration)")
    else()
        message(WARNING "[NW-TOOLCHAIN-DRIFT] ${drift_msg}")
    endif()
endfunction()

# Find the first real header/library in the compiler's ordered environment,
# not any matching SDK installation. Keep this equivalent to activation's
# Assert-NwSelectedBuildInputs without running vcvars or changing the environment.
function(nw_assert_first_build_input variable name expected)
    file(TO_CMAKE_PATH "$ENV{${variable}}" _search)
    set(_actual "")
    foreach(_dir IN LISTS _search)
        string(STRIP "${_dir}" _dir)
        string(REGEX REPLACE "^\"|\"$" "" _dir "${_dir}")
        if(NOT _dir STREQUAL "" AND EXISTS "${_dir}/${name}" AND NOT IS_DIRECTORY "${_dir}/${name}")
            file(REAL_PATH "${_dir}/${name}" _actual)
            break()
        endif()
    endforeach()
    if(NOT EXISTS "${expected}" OR IS_DIRECTORY "${expected}" OR _actual STREQUAL "")
        message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Missing first-match ${variable} input ${name}; expected ${expected}")
    endif()
    file(REAL_PATH "${expected}" _expected)
    string(TOLOWER "${_actual}" _actual)
    string(TOLOWER "${_expected}" _expected)
    if(NOT _actual STREQUAL _expected)
        message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Foreign first-match ${variable} input ${name}: ${_actual}; expected ${_expected}")
    endif()
endfunction()

# RC is enabled only for actual resource-consuming targets, after the initial
# CXX manifest check. Validate the selected (including cached) tool.
function(nw_verify_resource_compiler)
    if(NW_ENFORCE_PINNED_TOOLCHAIN AND CMAKE_HOST_WIN32 AND CMAKE_SYSTEM_NAME STREQUAL "Windows")
        file(TO_CMAKE_PATH "$ENV{WindowsSdkDir}" _sdk)
        set(_expected "${_sdk}/bin/${NW_PINNED_WINDOWS_SDK_VERSION}/x64/rc.exe")
        nw_assert_first_build_input(PATH rc.exe "${_expected}")
        if(IS_ABSOLUTE "${CMAKE_RC_COMPILER}" AND EXISTS "${CMAKE_RC_COMPILER}")
            file(REAL_PATH "${CMAKE_RC_COMPILER}" _configured)
        elseif(CMAKE_RC_COMPILER STREQUAL "rc" OR CMAKE_RC_COMPILER STREQUAL "rc.exe")
            file(REAL_PATH "${_expected}" _configured)
        else()
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Missing or foreign configured resource compiler: ${CMAKE_RC_COMPILER}")
        endif()
        file(REAL_PATH "${_expected}" _expected)
        string(TOLOWER "${_configured}" _configured)
        string(TOLOWER "${_expected}" _expected)
        if(NOT _configured STREQUAL _expected)
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Foreign configured resource compiler: ${_configured}; expected ${_expected}")
        endif()
    endif()
endfunction()

function(nw_verify_toolchain_manifest)
    foreach(_manifest_file IN ITEMS
        "${NW_REQUIRED_FEATURE_MANIFEST}"
        "${NW_TOOLCHAIN_MANIFEST_JSON}"
        "${NW_DEPENDENCY_INVENTORY_JSON}")
        if(NOT EXISTS "${_manifest_file}")
            message(FATAL_ERROR "[NW-TOOLCHAIN-ERR] Missing required baseline manifest: ${_manifest_file}")
        endif()
    endforeach()

    # 1. Verify CMake version against NW_PINNED_CMAKE_VERSION
    if(NOT CMAKE_VERSION VERSION_EQUAL "${NW_PINNED_CMAKE_VERSION}")
        nw_report_toolchain_drift(
            "CMake version '${CMAKE_VERSION}' does not match pinned NW_PINNED_CMAKE_VERSION='${NW_PINNED_CMAKE_VERSION}'")
    endif()

    # 2. Verify Ninja version against NW_PINNED_NINJA_VERSION
    if(CMAKE_GENERATOR STREQUAL "Ninja" AND CMAKE_MAKE_PROGRAM)
        execute_process(
            COMMAND "${CMAKE_MAKE_PROGRAM}" --version
            OUTPUT_VARIABLE _nw_ninja_ver
            ERROR_QUIET
            OUTPUT_STRIP_TRAILING_WHITESPACE
        )
        if(NOT _nw_ninja_ver STREQUAL "${NW_PINNED_NINJA_VERSION}")
            nw_report_toolchain_drift(
                "Ninja version '${_nw_ninja_ver}' does not match pinned NW_PINNED_NINJA_VERSION='${NW_PINNED_NINJA_VERSION}'")
        endif()
    endif()

    # The current checkout, not a stale cache or foreign manifest, owns the pins.
    if(NW_ENFORCE_PINNED_TOOLCHAIN AND CMAKE_HOST_WIN32 AND CMAKE_SYSTEM_NAME STREQUAL "Windows")
        file(REAL_PATH "${NW_TOOLCHAIN_MANIFEST_JSON}" _nw_actual_manifest)
        file(REAL_PATH "${_nw_repository_root}/benchmarks/toolchain-manifest.v1.json" _nw_owned_manifest)
        if(NOT _nw_actual_manifest STREQUAL _nw_owned_manifest)
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Foreign toolchain manifest; use a fresh build directory")
        endif()
        file(TO_CMAKE_PATH "$ENV{WindowsSDKVersion}" _nw_active_sdk)
        string(REGEX REPLACE "/+$" "" _nw_active_sdk "${_nw_active_sdk}")
        if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8 OR NOT _nw_active_sdk STREQUAL NW_PINNED_WINDOWS_SDK_VERSION)
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Activate the pinned x64 Windows SDK environment before configure")
        endif()
        file(READ "${_nw_repository_root}/tools/nw01/toolchain-sources.json" _nw_sources)
        string(JSON _nw_package GET "${_nw_sources}" visual_studio msvc_toolset_package)
        file(TO_CMAKE_PATH "$ENV{VCToolsInstallDir}" _nw_vc)
        string(REGEX REPLACE "/$" "" _nw_vc "${_nw_vc}")
        file(TO_CMAKE_PATH "$ENV{VCToolsVersion}" _nw_active_package)
        string(REGEX REPLACE "/+$" "" _nw_active_package "${_nw_active_package}")
        if(NOT _nw_active_package STREQUAL _nw_package OR NOT IS_DIRECTORY "${_nw_vc}/bin/Hostx64/x64")
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Activate the exact registered MSVC package")
        endif()
        file(TO_CMAKE_PATH "$ENV{WindowsSdkDir}" _nw_sdk)
        file(TO_CMAKE_PATH "$ENV{UniversalCRTSdkDir}" _nw_ucrt)
        file(TO_CMAKE_PATH "$ENV{UCRTVersion}" _nw_ucrt_version)
        string(REGEX REPLACE "/+$" "" _nw_ucrt_version "${_nw_ucrt_version}")
        if(_nw_sdk STREQUAL "" OR _nw_ucrt STREQUAL "" OR NOT _nw_ucrt_version STREQUAL NW_PINNED_WINDOWS_SDK_VERSION)
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Missing or foreign SDK/UCRT environment")
        endif()
        file(REAL_PATH "${_nw_sdk}" _nw_sdk)
        file(REAL_PATH "${_nw_ucrt}" _nw_ucrt)
        string(TOLOWER "${_nw_sdk}" _nw_sdk_lower)
        string(TOLOWER "${_nw_ucrt}" _nw_ucrt_lower)
        if(NOT _nw_sdk_lower STREQUAL _nw_ucrt_lower)
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] SDK/UCRT roots disagree")
        endif()
        set(_nw_include "${_nw_sdk}/Include/${NW_PINNED_WINDOWS_SDK_VERSION}")
        set(_nw_lib "${_nw_sdk}/Lib/${NW_PINNED_WINDOWS_SDK_VERSION}")
        foreach(_name IN ITEMS yvals_core.h vcruntime.h)
            nw_assert_first_build_input(INCLUDE "${_name}" "${_nw_vc}/include/${_name}")
        endforeach()
        foreach(_name IN ITEMS windows.h d3d12.h)
            nw_assert_first_build_input(INCLUDE "${_name}" "${_nw_include}/um/${_name}")
        endforeach()
        foreach(_name IN ITEMS dxgi1_6.h sdkddkver.h)
            nw_assert_first_build_input(INCLUDE "${_name}" "${_nw_include}/shared/${_name}")
        endforeach()
        nw_assert_first_build_input(INCLUDE corecrt.h "${_nw_include}/ucrt/corecrt.h")
        foreach(_name IN ITEMS libcmt.lib libcpmt.lib msvcrtd.lib vcruntime.lib)
            nw_assert_first_build_input(LIB "${_name}" "${_nw_vc}/lib/x64/${_name}")
        endforeach()
        foreach(_name IN ITEMS kernel32.lib d3d12.lib dxgi.lib)
            nw_assert_first_build_input(LIB "${_name}" "${_nw_lib}/um/x64/${_name}")
        endforeach()
        foreach(_name IN ITEMS ucrt.lib libucrt.lib ucrtd.lib)
            nw_assert_first_build_input(LIB "${_name}" "${_nw_lib}/ucrt/x64/${_name}")
        endforeach()
        nw_assert_first_build_input(PATH rc.exe "${_nw_sdk}/bin/${NW_PINNED_WINDOWS_SDK_VERSION}/x64/rc.exe")
        if(NW_ACTIVE_TOOLCHAIN_ID STREQUAL "msvc-ltcg" AND CMAKE_CXX_COMPILER_ID STREQUAL "MSVC")
            set(_nw_cxx_name cl.exe)
            set(_nw_link_name link.exe)
            set(_nw_owned_cxx "${_nw_vc}/bin/Hostx64/x64/cl.exe")
            set(_nw_owned_link "${_nw_vc}/bin/Hostx64/x64/link.exe")
        elseif(NW_ACTIVE_TOOLCHAIN_ID STREQUAL "clang-cl-lld" AND CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
            set(_nw_cxx_name clang-cl.exe)
            set(_nw_link_name lld-link.exe)
            find_program(_nw_owned_cxx NAMES clang-cl.exe PATHS ENV PATH NO_DEFAULT_PATH NO_CACHE REQUIRED)
            get_filename_component(_nw_llvm_bin "${_nw_owned_cxx}" DIRECTORY)
            set(_nw_owned_link "${_nw_llvm_bin}/lld-link.exe")
            string(JSON _nw_clang_sha GET "${_nw_sources}" llvm clang_cl_sha256)
            string(JSON _nw_lld_sha GET "${_nw_sources}" llvm lld_link_sha256)
            file(SHA256 "${_nw_owned_cxx}" _nw_actual_clang_sha)
            file(SHA256 "${_nw_owned_link}" _nw_actual_lld_sha)
            if(NOT _nw_actual_clang_sha STREQUAL _nw_clang_sha OR NOT _nw_actual_lld_sha STREQUAL _nw_lld_sha)
                message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] LLVM publisher member hashes do not match")
            endif()
        else()
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Compiler identity does not match the selected profile")
        endif()
        find_program(_nw_active_cxx NAMES "${_nw_cxx_name}" PATHS ENV PATH NO_DEFAULT_PATH NO_CACHE REQUIRED)
        find_program(_nw_active_link NAMES "${_nw_link_name}" PATHS ENV PATH NO_DEFAULT_PATH NO_CACHE REQUIRED)
        # A toolchain file is loaded again on regeneration. Resolve only the
        # exact expected bare tool name; never reinterpret an arbitrary path.
        if(IS_ABSOLUTE "${CMAKE_CXX_COMPILER}")
            file(REAL_PATH "${CMAKE_CXX_COMPILER}" _nw_configured_cxx)
        elseif(CMAKE_CXX_COMPILER STREQUAL _nw_cxx_name OR
               (CMAKE_CXX_COMPILER STREQUAL "cl" AND _nw_cxx_name STREQUAL "cl.exe") OR
               (CMAKE_CXX_COMPILER STREQUAL "clang-cl" AND _nw_cxx_name STREQUAL "clang-cl.exe"))
            file(REAL_PATH "${_nw_active_cxx}" _nw_configured_cxx)
        else()
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Missing or foreign configured compiler: ${CMAKE_CXX_COMPILER}")
        endif()
        file(REAL_PATH "${_nw_owned_cxx}" _nw_expected_cxx)
        file(REAL_PATH "${_nw_owned_link}" _nw_expected_link)
        file(REAL_PATH "${_nw_active_cxx}" _nw_resolved_cxx)
        file(REAL_PATH "${_nw_active_link}" _nw_resolved_link)
        if(IS_ABSOLUTE "${CMAKE_LINKER}")
            file(REAL_PATH "${CMAKE_LINKER}" _nw_configured_link)
        elseif(CMAKE_LINKER STREQUAL _nw_link_name OR
               (CMAKE_LINKER STREQUAL "link" AND _nw_link_name STREQUAL "link.exe") OR
               (CMAKE_LINKER STREQUAL "lld-link" AND _nw_link_name STREQUAL "lld-link.exe"))
            set(_nw_configured_link "${_nw_resolved_link}")
        else()
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Missing configured linker")
        endif()
        foreach(_nw_var IN ITEMS _nw_configured_cxx _nw_expected_cxx _nw_resolved_cxx _nw_configured_link _nw_expected_link _nw_resolved_link)
            string(TOLOWER "${${_nw_var}}" ${_nw_var})
        endforeach()
        if(NOT _nw_configured_cxx STREQUAL _nw_expected_cxx OR NOT _nw_resolved_cxx STREQUAL _nw_expected_cxx OR
           NOT _nw_configured_link STREQUAL _nw_expected_link OR NOT _nw_resolved_link STREQUAL _nw_expected_link)
            message(FATAL_ERROR "[NW-TOOLCHAIN-DRIFT] Foreign compiler/linker or stale CMake cache; use a fresh build directory. Compiler configured=${_nw_configured_cxx}, active=${_nw_resolved_cxx}, expected=${_nw_expected_cxx}; linker configured=${_nw_configured_link}, active=${_nw_resolved_link}, expected=${_nw_expected_link}")
        endif()
        set(CMAKE_CXX_COMPILER "${_nw_active_cxx}" CACHE FILEPATH "Resolved current compiler" FORCE)
        set(CMAKE_CXX_COMPILER "${_nw_active_cxx}" PARENT_SCOPE)
        set(CMAKE_LINKER "${_nw_active_link}" CACHE FILEPATH "Resolved current linker" FORCE)
        set(CMAKE_LINKER "${_nw_active_link}")
        set(CMAKE_LINKER "${_nw_active_link}" PARENT_SCOPE)
    endif()
    # 3. Verify C++ compiler version against pinned clang-cl or MSVC version
    if(NW_ACTIVE_TOOLCHAIN_ID STREQUAL "clang-cl-lld" OR CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
        if(NOT CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "${NW_PINNED_CLANG_VERSION}")
            nw_report_toolchain_drift(
                "Clang compiler version '${CMAKE_CXX_COMPILER_VERSION}' does not match pinned NW_PINNED_CLANG_VERSION='${NW_PINNED_CLANG_VERSION}'")
        endif()
    elseif(NW_ACTIVE_TOOLCHAIN_ID STREQUAL "msvc-ltcg" OR CMAKE_CXX_COMPILER_ID STREQUAL "MSVC")
        if(NOT CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "${NW_PINNED_MSVC_VERSION}")
            nw_report_toolchain_drift(
                "MSVC compiler version '${CMAKE_CXX_COMPILER_VERSION}' does not match pinned NW_PINNED_MSVC_VERSION='${NW_PINNED_MSVC_VERSION}'")
        endif()
    endif()

    # 4. Verify linker version against pinned lld-link or link.exe version
    if(CMAKE_LINKER)
        if(NW_ACTIVE_TOOLCHAIN_ID STREQUAL "clang-cl-lld")
            execute_process(
                COMMAND "${CMAKE_LINKER}" --version
                OUTPUT_VARIABLE _nw_linker_out
                ERROR_QUIET
                OUTPUT_STRIP_TRAILING_WHITESPACE
            )
            string(REPLACE "." "[.]" _nw_lld_pattern "${NW_PINNED_CLANG_VERSION}")
            if(NOT _nw_linker_out MATCHES "(^|[^0-9.])${_nw_lld_pattern}([^0-9.]|$)")
                nw_report_toolchain_drift(
                    "lld-link version output '${_nw_linker_out}' does not match pinned '${NW_PINNED_CLANG_VERSION}'")
            endif()
        elseif(NW_ACTIVE_TOOLCHAIN_ID STREQUAL "msvc-ltcg")
            execute_process(
                COMMAND "${CMAKE_LINKER}"
                OUTPUT_VARIABLE _nw_msvc_linker_out
                ERROR_VARIABLE _nw_msvc_linker_err
                OUTPUT_STRIP_TRAILING_WHITESPACE
            )
            set(_nw_msvc_linker_combined "${_nw_msvc_linker_out} ${_nw_msvc_linker_err}")
            string(REPLACE "." "[.]" _nw_link_pattern "${NW_PINNED_MSVC_LINKER_VERSION}")
            if(NOT _nw_msvc_linker_combined MATCHES "(^|[^0-9.])${_nw_link_pattern}([^0-9.]|$)")
                nw_report_toolchain_drift(
                    "MSVC link.exe version output does not match pinned '${NW_PINNED_MSVC_LINKER_VERSION}'")
            endif()
        endif()
    endif()

    # 5. Verify Windows SDK version on Windows targets (supports Ninja/non-VS shells via cache, env, registry, or Kits root)
    if(WIN32 OR CMAKE_SYSTEM_NAME STREQUAL "Windows")
        set(_detected_win_sdk "${NW_WINDOWS_SDK_VERSION}")
        if(NOT _detected_win_sdk AND CMAKE_VS_WINDOWS_TARGET_PLATFORM_VERSION)
            set(_detected_win_sdk "${CMAKE_VS_WINDOWS_TARGET_PLATFORM_VERSION}")
        endif()
        if(NOT _detected_win_sdk AND DEFINED ENV{WindowsSDKVersion} AND NOT "$ENV{WindowsSDKVersion}" STREQUAL "")
            string(REGEX REPLACE "\\\\$" "" _detected_win_sdk "$ENV{WindowsSDKVersion}")
        endif()
        if(NOT _detected_win_sdk)
            set(_sdk_root "${NW_WINDOWS_SDK_ROOT}")
            if(NOT _sdk_root AND DEFINED ENV{WindowsSdkDir} AND NOT "$ENV{WindowsSdkDir}" STREQUAL "")
                string(REGEX REPLACE "\\\\$" "" _sdk_root "$ENV{WindowsSdkDir}")
            endif()
            if(NOT _sdk_root AND CMAKE_HOST_WIN32)
                cmake_host_system_information(
                    RESULT _reg_kits_root
                    QUERY WINDOWS_REGISTRY "HKLM/SOFTWARE/Microsoft/Windows Kits/Installed Roots"
                    VALUE "KitsRoot10"
                    VIEW BOTH
                    ERROR_VARIABLE _reg_kits_err
                )
                if(_reg_kits_root AND EXISTS "${_reg_kits_root}")
                    string(REGEX REPLACE "[/\\\\]$" "" _sdk_root "${_reg_kits_root}")
                endif()
            endif()
            if(NOT _sdk_root AND EXISTS "C:/Program Files (x86)/Windows Kits/10")
                set(_sdk_root "C:/Program Files (x86)/Windows Kits/10")
            endif()
            if(_sdk_root AND EXISTS "${_sdk_root}/Include")
                if(EXISTS "${_sdk_root}/Include/${NW_PINNED_WINDOWS_SDK_VERSION}")
                    set(_detected_win_sdk "${NW_PINNED_WINDOWS_SDK_VERSION}")
                else()
                    file(GLOB _sdk_include_dirs RELATIVE "${_sdk_root}/Include" "${_sdk_root}/Include/10.0.*")
                    if(_sdk_include_dirs)
                        list(SORT _sdk_include_dirs COMPARE NATURAL ORDER DESCENDING)
                        list(GET _sdk_include_dirs 0 _detected_win_sdk)
                    endif()
                endif()
            endif()
        endif()
        if(NOT _detected_win_sdk STREQUAL "${NW_PINNED_WINDOWS_SDK_VERSION}")
            nw_report_toolchain_drift(
                "Windows SDK version '${_detected_win_sdk}' does not match pinned NW_PINNED_WINDOWS_SDK_VERSION='${NW_PINNED_WINDOWS_SDK_VERSION}'")
        endif()
    endif()

    # 6. Verify offline DXC shader compiler version against NW_PINNED_DXC_VERSION
    find_program(NW_DXC_EXECUTABLE NAMES dxc dxc.exe)
    if(NOT NW_DXC_EXECUTABLE)
        nw_report_toolchain_drift(
            "Offline DXC shader compiler (dxc / dxc.exe) not found in PATH; expected version '${NW_PINNED_DXC_VERSION}'")
    else()
        execute_process(
            COMMAND "${NW_DXC_EXECUTABLE}" --version
            OUTPUT_VARIABLE _nw_dxc_out
            ERROR_VARIABLE _nw_dxc_err
            OUTPUT_STRIP_TRAILING_WHITESPACE
        )
        set(_nw_dxc_combined "${_nw_dxc_out} ${_nw_dxc_err}")
        if(NOT _nw_dxc_combined MATCHES "${NW_PINNED_DXC_VERSION}")
            nw_report_toolchain_drift(
                "DXC version output '${_nw_dxc_combined}' does not match pinned NW_PINNED_DXC_VERSION='${NW_PINNED_DXC_VERSION}'")
        endif()
    endif()
endfunction()

nw_verify_toolchain_manifest()
