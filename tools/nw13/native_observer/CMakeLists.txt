cmake_minimum_required(VERSION 3.28)
# N3-L1 standalone object compilation only. Never include this project from another
# build. Requires the ordinary, separately configured Studio Ninja build with
# compile_commands.json and the pinned generated headers it already uses.
if(NOT CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR OR
   CMAKE_SOURCE_DIR STREQUAL CMAKE_BINARY_DIR OR NOT CMAKE_HOST_WIN32)
  message(FATAL_ERROR "Use a separate native Windows x64 build directory; no portable object case")
endif()
# Compiler discovery must not produce or run an observer executable.
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
project(nw154_object_only LANGUAGES CXX)
get_filename_component(ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../.." ABSOLUTE)
if(NOT WIN32 OR NOT CMAKE_CXX_COMPILER_ID STREQUAL "MSVC" OR
   NOT CMAKE_SIZEOF_VOID_P EQUAL 8 OR NOT CMAKE_GENERATOR STREQUAL "Ninja" OR
   NOT CMAKE_BUILD_TYPE STREQUAL "MinSizeRel" OR NOT NW_BUILD_PROFILE STREQUAL "release" OR
   NOT NW_USE_INBOX_UCRT OR NOT NW_ENFORCE_PINNED_TOOLCHAIN OR NW_ENABLE_DLSS OR
   NOT NW_ACTIVE_TOOLCHAIN_ID STREQUAL "msvc-ltcg")
  message(FATAL_ERROR "Use the pinned stock Studio Common release configuration")
endif()
file(REAL_PATH "${CMAKE_TOOLCHAIN_FILE}" toolchain)
if(NOT toolchain STREQUAL "${ROOT}/cmake/toolchains/msvc-x64.cmake")
  message(FATAL_ERROR "Wrong stock toolchain file")
endif()
include("${ROOT}/cmake/ToolchainManifest.cmake")
nw_verify_toolchain_manifest()
include("${ROOT}/cmake/BuildProfiles.cmake")
find_package(Python3 REQUIRED COMPONENTS Interpreter)
foreach(var IN ITEMS NW154_STOCK_STUDIO_BUILD NW_STUDIO_RUNTIME_BUILD_DIR)
  if(NOT IS_ABSOLUTE "${${var}}")
    message(FATAL_ERROR "Absolute ${var} required")
  endif()
endforeach()
if(NOT EXISTS "${NW154_STOCK_STUDIO_BUILD}/compile_commands.json")
  message(FATAL_ERROR "Export compile_commands.json during the ordinary Studio Ninja configure")
endif()
# Record only hashes of the verified configure's inherited include/toolchain
# inputs. The per-compile launcher checks the active values and actual paths.
set(env_receipt "")
foreach(key IN ITEMS INCLUDE EXTERNAL_INCLUDE VCToolsInstallDir VCToolsVersion
        WindowsSdkDir WindowsSDKVersion UniversalCRTSdkDir UCRTVersion)
  string(SHA256 digest "$ENV{${key}}")
  string(APPEND env_receipt "${key}=${digest}\n")
endforeach()
file(GENERATE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/nw154-configure-environment.txt"
     CONTENT "${env_receipt}" NEWLINE_STYLE UNIX)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
set(gen "${CMAKE_CURRENT_BINARY_DIR}/generated/nw154-object")
set(stock "${NW154_STOCK_STUDIO_BUILD}/generated/nw08-authoring-runtime")
set(dxil "${NW_STUDIO_RUNTIME_BUILD_DIR}/shaders/generated")
set(files "${gen}/package_player.cpp" "${gen}/package_player.h" "${gen}/stage_tap.h")
add_custom_command(OUTPUT ${files}
  COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/make_overlay.py"
          --private-build "${CMAKE_CURRENT_BINARY_DIR}" --stock-build "${NW154_STOCK_STUDIO_BUILD}"
          --runtime "${NW_STUDIO_RUNTIME_BUILD_DIR}"
  DEPENDS make_overlay.py stage_tap.h "${ROOT}/tools/nw08_authoring_runtime_overlay.py"
          "${ROOT}/src/player/package_player.cpp" "${ROOT}/src/player/package_player.h"
          "${CMAKE_CURRENT_BINARY_DIR}/compile_commands.json" "${NW154_STOCK_STUDIO_BUILD}/compile_commands.json"
          "${stock}/package_player.cpp" "${stock}/package_player.h"
          "${dxil}/compute_fixture_dxil.h" "${dxil}/display_fixture_dxil.h"
  VERBATIM)
add_library(nw154_native_object OBJECT EXCLUDE_FROM_ALL ${files})
# An OUTPUT rule can stay current while Ninja recompiles only the object.
# Intercept every such compilation, including a direct Ninja object build.
# The launcher first inspects /EP output from this admitted MSVC/SDK command,
# proving five active guarded submissions and four excluded textual sites;
# only then runs the unchanged object command. This is not a GPU/native
# retirement receipt. Missing real Windows compilation remains an explicit gate.
set_property(TARGET nw154_native_object PROPERTY CXX_COMPILER_LAUNCHER
  "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/make_overlay.py"
  --private-build "${CMAKE_CURRENT_BINARY_DIR}" --stock-build "${NW154_STOCK_STUDIO_BUILD}"
  --runtime "${NW_STUDIO_RUNTIME_BUILD_DIR}" --compile)
target_include_directories(nw154_native_object PRIVATE "${gen}" "${dxil}" "${ROOT}/src" "${ROOT}/src/player" "${ROOT}/src/platform")
target_compile_definitions(nw154_native_object PRIVATE NW08_AUTHORING_RUNTIME=1)
nw_apply_player_profile(nw154_native_object)
