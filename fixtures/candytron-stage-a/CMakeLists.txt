cmake_minimum_required(VERSION 3.30)
project(nodewerk_candytron_stage_a LANGUAGES CXX)

# Standalone opt-in diagnostic. Never add to the normal player/default build.
if(NOT WIN32 OR NOT CMAKE_CXX_COMPILER_ID STREQUAL "MSVC" OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
  message(FATAL_ERROR "The Stage A probe requires Windows x64 MSVC")
endif()
add_executable(candytron_stage_a_probe pso_probe.cpp)
target_compile_features(candytron_stage_a_probe PRIVATE cxx_std_20)
target_compile_definitions(candytron_stage_a_probe PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_compile_options(candytron_stage_a_probe PRIVATE /W4 /WX /permissive-)
target_link_libraries(candytron_stage_a_probe PRIVATE d3d12 dxgi bcrypt psapi)
