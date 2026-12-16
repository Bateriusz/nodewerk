# Reference shape: product CMakeLists.txt stock nw_film_player, no DXR.
if(NOT WIN32 OR NOT MSVC OR NOT NW_BUILD_AUDIO OR NW_FILM_ASSETS
   OR NW_CI_FAST_BUILD OR NW_ENABLE_DLSS OR NOT NW_ENFORCE_PINNED_TOOLCHAIN
   OR CMAKE_BUILD_TYPE STREQUAL "Debug"
   OR NOT NW06_COMPILE_INDEXED_INSTANCED_INDIRECT OR NOT NW06_COMPILE_GPU_INITIALIZATION)
    message(FATAL_ERROR "Foreign neutral build profile")
endif()
enable_language(RC)
nw_verify_resource_compiler()
foreach(_nw295_lib IN ITEMS nw_wasapi_output nw_player_bootstrap nw_package_player_diagnostic)
    if(NOT TARGET "${_nw295_lib}")
        message(FATAL_ERROR "Missing exact stock common-library target")
    endif()
endforeach()
foreach(_nw295_arm IN ITEMS ordinary rgt1)
    set(_nw295_assets "${NW295_WORK}/assets/${_nw295_arm}")
    set(_nw295_leaf "nw295_neutral_film_${_nw295_arm}")
    set(_nw295_header "${_nw295_assets}/film_assets.h")
    set(_nw295_rc "${_nw295_assets}/film_assets.rc")
    set(_nw295_nwp "${_nw295_assets}/film.nwp")
    # All three are really generated externally by the sole owned exporter
    # after NW02 and before Ninja is asked for either leaf. This rule
    # deliberately cannot manufacture/recover a missing export.
    add_custom_command(OUTPUT "${_nw295_header}" "${_nw295_rc}" "${_nw295_nwp}"
        COMMAND "${CMAKE_COMMAND}" "-DNW295_ASSETS=${_nw295_assets}"
            -P "${CMAKE_CURRENT_LIST_DIR}/sealed.cmake" VERBATIM)
    set_source_files_properties("${_nw295_header}" "${_nw295_rc}" "${_nw295_nwp}"
        PROPERTIES GENERATED TRUE)
    set_property(SOURCE "${_nw295_rc}" APPEND PROPERTY OBJECT_DEPENDS "${_nw295_nwp}")
    add_custom_target("${_nw295_leaf}_assets"
        COMMAND "${CMAKE_COMMAND}" "-DNW295_ASSETS=${_nw295_assets}"
            -P "${CMAKE_CURRENT_LIST_DIR}/sealed.cmake"
        DEPENDS "${_nw295_header}" "${_nw295_rc}" "${_nw295_nwp}" VERBATIM)
    add_executable("${_nw295_leaf}" EXCLUDE_FROM_ALL
        "${CMAKE_SOURCE_DIR}/src/cube/main.cpp" "${_nw295_rc}")
    add_dependencies("${_nw295_leaf}" "${_nw295_leaf}_assets")
    target_include_directories("${_nw295_leaf}" PRIVATE "${_nw295_assets}")
    target_compile_definitions("${_nw295_leaf}" PRIVATE NW_GENERIC_FILM=1)
    target_link_libraries("${_nw295_leaf}" PRIVATE nw_wasapi_output nw_player_bootstrap
        nw_package_player_diagnostic gdi32)
    nw_apply_player_profile("${_nw295_leaf}")
    set_target_properties("${_nw295_leaf}" PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/nw295-bin")
endforeach()
