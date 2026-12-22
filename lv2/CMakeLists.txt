# LV2 instrument of the ASR-10 emulator.
#
#   cmake -S lv2 -B build-lv2 -DCMAKE_BUILD_TYPE=Release
#   cmake --build build-lv2
#
# Result: build-lv2/asr10.lv2/  (asr10_lv2.so, manifest.ttl, asr10.ttl)
# It needs only the LV2 headers (lv2-dev) and the emulator core: no Steinberg SDK, no SDL2.
cmake_minimum_required(VERSION 3.16)
project(asr10lv2 C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

set(EMU ${CMAKE_CURRENT_SOURCE_DIR}/..)

find_package(PkgConfig REQUIRED)
pkg_check_modules(LV2 lv2)
if(NOT LV2_FOUND)
  find_path(LV2_INCLUDE_DIR lv2/core/lv2.h)
  if(NOT LV2_INCLUDE_DIR)
    message(FATAL_ERROR "LV2 headers not found: install lv2-dev")
  endif()
  set(LV2_INCLUDE_DIRS ${LV2_INCLUDE_DIR})
endif()

# ---- emulator core (same sources as the VST3's asr10core_pic)
add_library(asr10core_lv2 STATIC
  ${EMU}/musashi/m68kcpu.c ${EMU}/musashi/m68kstate.c ${EMU}/musashi/m68kops.c
  ${EMU}/musashi/m68kdasm.c ${EMU}/musashi/softfloat/softfloat.c
  ${EMU}/src/asr10.cpp ${EMU}/src/dac_out.cpp ${EMU}/src/m68302.cpp ${EMU}/src/duart.cpp
  ${EMU}/src/fdc.cpp ${EMU}/src/es5506.cpp ${EMU}/src/es5510.cpp ${EMU}/src/panel.cpp
  ${EMU}/src/scsi.cpp ${EMU}/src/raw_disk.cpp ${EMU}/src/efe_disk.cpp ${EMU}/src/settings.cpp)
target_include_directories(asr10core_lv2 PUBLIC ${EMU}/src ${EMU}/musashi ${EMU}/musashi/softfloat)
set_target_properties(asr10core_lv2 PROPERTIES POSITION_INDEPENDENT_CODE ON)

# ---- the plug-in
add_library(asr10_lv2 MODULE
  asr10_lv2.cpp asr10_menu.cpp
  ${EMU}/plugin/source/asr10_engine.cpp)
target_include_directories(asr10_lv2 PRIVATE ${EMU}/plugin/source ${EMU}/src ${LV2_INCLUDE_DIRS})
target_link_libraries(asr10_lv2 PRIVATE asr10core_lv2 ${CMAKE_DL_LIBS})
set_target_properties(asr10_lv2 PROPERTIES
  PREFIX ""                       # asr10_lv2.so, not libasr10_lv2.so
  LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/asr10.lv2)
if(UNIX AND NOT APPLE)
  # keep the emulator's symbols to ourselves: hosts load many plug-ins into one process
  target_link_options(asr10_lv2 PRIVATE -Wl,--no-undefined)
endif()

# ---- the X11 GUI (optional: needs X11 and SDL2 for the off-screen panel renderer)
option(ASR10_LV2_X11UI "Build the X11 plug-in GUI" ON)
if(ASR10_LV2_X11UI)
  find_package(X11)
  find_package(SDL2 QUIET)
  if(NOT SDL2_FOUND)
    pkg_check_modules(SDL2PC sdl2)
  endif()
  if(X11_FOUND AND (SDL2_FOUND OR SDL2PC_FOUND))
    add_library(asr10_x11ui MODULE
      asr10_x11ui.cpp
      ${EMU}/src/rack_offscreen.cpp ${EMU}/src/rack_ui.cpp ${EMU}/src/vfd.cpp
      ${EMU}/src/lcd.cpp ${EMU}/src/ui_text.cpp ${EMU}/src/panel.cpp
      ${EMU}/src/floppy_page.cpp ${EMU}/src/scsi_page.cpp ${EMU}/src/efe_disk.cpp
      ${EMU}/src/raw_disk.cpp ${EMU}/src/scsi.cpp menubar.cpp)
    target_include_directories(asr10_x11ui PRIVATE ${EMU}/plugin/source ${EMU}/src ${EMU}/musashi ${LV2_INCLUDE_DIRS} ${X11_INCLUDE_DIR})
    target_link_libraries(asr10_x11ui PRIVATE ${X11_LIBRARIES})
    if(SDL2_FOUND AND TARGET SDL2::SDL2)
      target_link_libraries(asr10_x11ui PRIVATE SDL2::SDL2)
    elseif(SDL2PC_FOUND)
      target_include_directories(asr10_x11ui PRIVATE ${SDL2PC_INCLUDE_DIRS})
      target_link_libraries(asr10_x11ui PRIVATE ${SDL2PC_LIBRARIES})
    else()
      target_include_directories(asr10_x11ui PRIVATE ${SDL2_INCLUDE_DIRS})
      target_link_libraries(asr10_x11ui PRIVATE ${SDL2_LIBRARIES})
    endif()
    set_target_properties(asr10_x11ui PROPERTIES
      PREFIX "" LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/asr10.lv2)
    message(STATUS "ASR-10 LV2: building the X11 GUI")
  else()
    message(WARNING "ASR-10 LV2: no X11 or SDL2 dev files, the X11 GUI is left out")
  endif()
endif()

# the .ttl files go next to the binary, in the bundle
foreach(f manifest.ttl asr10.ttl modgui.ttl)
  configure_file(${CMAKE_CURRENT_SOURCE_DIR}/${f} ${CMAKE_BINARY_DIR}/asr10.lv2/${f} COPYONLY)
endforeach()

# the MOD GUI: the faceplate and the files that sit on it
file(GLOB modgui_files ${CMAKE_CURRENT_SOURCE_DIR}/modgui/*)
foreach(f ${modgui_files})
  get_filename_component(n ${f} NAME)
  configure_file(${f} ${CMAKE_BINARY_DIR}/asr10.lv2/modgui/${n} COPYONLY)
endforeach()

install(DIRECTORY ${CMAKE_BINARY_DIR}/asr10.lv2
        DESTINATION ${CMAKE_INSTALL_PREFIX}/lib/lv2)
