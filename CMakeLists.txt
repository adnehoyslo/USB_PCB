cmake_minimum_required(VERSION 3.22)

#
# This file is generated only once,
# and is not re-generated if converter is called multiple times.
#
# User is free to modify the file as much as necessary
#

# Setup compiler settings
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)


# Define the build type
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE "Debug")
endif()

# Set the project name
set(CMAKE_PROJECT_NAME USB-C_PD_Dev_Board_PCB)

# Enable compile command to ease indexing with e.g. clangd
set(CMAKE_EXPORT_COMPILE_COMMANDS TRUE)

# Core project settings
project(${CMAKE_PROJECT_NAME})
message("Build type: " ${CMAKE_BUILD_TYPE})

# Enable CMake support for ASM and C languages
enable_language(C ASM)

# Enable CMake support for C++ language
enable_language(C CXX ASM)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)


# Create an executable object type
add_executable(${CMAKE_PROJECT_NAME})

# Set compiler options
target_compile_options(${CMAKE_PROJECT_NAME} PRIVATE
    $<$<COMPILE_LANGUAGE:CXX>:-fno-exceptions -fno-rtti>
    
)
target_link_options(${CMAKE_PROJECT_NAME} PRIVATE
    -u _printf_float
)
# Add STM32CubeMX generated sources
add_subdirectory(cmake/stm32cubemx)

# Link directories setup
target_link_directories(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user defined library search paths
)

# Add sources to executable
target_sources(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user sources here
    ${CMAKE_CURRENT_SOURCE_DIR}/App/App.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/BMI270/BMI270.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/INA236/INA236.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/SD_CARD/SD_CARD.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/I2C/I2C.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/Protocol/Packet.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/Protocol/Streamer.cpp
    ${CMAKE_CURRENT_SOURCE_DIR}/App/Protocol/Link.cpp
)

# Add include paths
target_include_directories(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user defined include paths
    ${CMAKE_CURRENT_SOURCE_DIR}/App
    ${CMAKE_CURRENT_SOURCE_DIR}/App/BMI270
    ${CMAKE_CURRENT_SOURCE_DIR}/App/INA236
    ${CMAKE_CURRENT_SOURCE_DIR}/App/SD_CARD
    ${CMAKE_CURRENT_SOURCE_DIR}/App/I2C
    ${CMAKE_CURRENT_SOURCE_DIR}/App/Protocol
)

# Add project symbols (macros)
target_compile_definitions(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user defined symbols
)

# Remove wrong libob.a library dependency when using cpp files
list(REMOVE_ITEM CMAKE_C_IMPLICIT_LINK_LIBRARIES ob)

# Add linked libraries
target_link_libraries(${CMAKE_PROJECT_NAME}
    stm32cubemx

    # Add user defined libraries
)
