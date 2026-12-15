cmake_minimum_required(VERSION 3.3.2)

project(verification)

include_directories(inc)

aux_source_directory(src SRCS)

add_executable(main_test ${SRCS} test/main_test.cpp)
add_executable(compress_test ${SRCS} test/compress_test.cpp)
add_executable(vtx_level_freq_test ${SRCS} test/vtx_level_freq_test.cpp)