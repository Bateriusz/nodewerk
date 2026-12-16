# This is a private top-level fixture include, never a product CMake option.
if(NOT CMAKE_SOURCE_DIR STREQUAL NW295_SOURCE
   OR NOT CMAKE_BINARY_DIR STREQUAL NW295_BINARY
   OR NOT IS_ABSOLUTE "${NW295_WORK}"
   OR NOT NW295_MODE STREQUAL "neutral-static-v1")
    message(FATAL_ERROR "Foreign neutral root configure")
endif()
# Defer until stock common targets/hardening already exist in THIS root scope.
file(TO_CMAKE_PATH "${CMAKE_CURRENT_LIST_DIR}/leaves.cmake" _nw295_rules)
cmake_language(EVAL CODE "cmake_language(DEFER CALL include [[${_nw295_rules}]])")
