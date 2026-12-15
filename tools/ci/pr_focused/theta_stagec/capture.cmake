# Included only by the disposable focused target. No default project change.
function(nw_theta_stagec_focused_targets)
    set(proof "${CMAKE_SOURCE_DIR}/tools/ci/pr_focused/theta_stagec")
    if(NOT WIN32 OR NOT NW_BUILD_PROFILE STREQUAL "dev" OR NW05_FROZEN_EMBEDDED_SPECIALIZATION OR NOT NW07_CAPTURE_CONTROLS)
        message(FATAL_ERROR "Theta Stage C needs the Windows ordinary dev diagnostic player")
    endif()
    # This library owns PackagePlayer's implementation and publishes its layout
    # to every target that links it in this disposable build.
    target_compile_definitions(nw_player_bootstrap PUBLIC NW_THETA_STAGEC_PROOF=1)
    add_executable(nw_theta_stagec_capture "${proof}/capture.cpp")
    target_link_libraries(nw_theta_stagec_capture PRIVATE nw_player_bootstrap nw_package_player_diagnostic gdi32)
    # The disposable harness handles filesystem exceptions without unwinding
    # a heap-owned player. The player library retains the stock dev profile.
    target_compile_definitions(nw_theta_stagec_capture PRIVATE NW_PROFILE_DEV=1 NW07_CAPTURE_CONTROLS=1)
    target_compile_options(nw_theta_stagec_capture PRIVATE /EHsc)
    set_property(TARGET nw_theta_stagec_capture PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreadedDebugDLL")
    add_executable(nw_theta_stagec_oracle "${proof}/oracle.cpp")
    target_compile_options(nw_theta_stagec_oracle PRIVATE /O2 /fp:strict)
    set_target_properties(nw_theta_stagec_capture nw_theta_stagec_oracle PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/proof")
endfunction()

cmake_language(DEFER CALL nw_theta_stagec_focused_targets)
