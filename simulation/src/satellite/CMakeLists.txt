set(SATELLITE_BASE_PATH ${CMAKE_CURRENT_SOURCE_DIR}/model)
set(SATELLITE_DATA_PATH ${CMAKE_CURRENT_SOURCE_DIR}/model/data)

option(NS3_SATELLITE_REGENERATE_IERS_DATA
       "Regenerate satellite IERS data sources from model/data inputs" OFF
)

if(${NS3_SATELLITE_REGENERATE_IERS_DATA})
  add_executable(satellite-cgen
    ${SATELLITE_DATA_PATH}/constants-gen.cc
  )

  add_custom_command(
    OUTPUT
      ${SATELLITE_BASE_PATH}/iers-data.h
      ${SATELLITE_BASE_PATH}/iers-data.cc
    COMMAND satellite-cgen header ${SATELLITE_BASE_PATH}
    COMMAND satellite-cgen source ${SATELLITE_BASE_PATH}
    DEPENDS satellite-cgen
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
  )

  add_custom_target(satellite-generate
    DEPENDS
      ${SATELLITE_BASE_PATH}/iers-data.h
      ${SATELLITE_BASE_PATH}/iers-data.cc
  )
endif()

build_lib(
  LIBNAME satellite
  SOURCE_FILES
    model/iers-data.cc
    model/julian-date.cc
    model/satellite.cc
    model/satellite-position-helper.cc
    model/satellite-position-mobility-model.cc
    model/sgp4ext.cpp
    model/sgp4io.cpp
    model/sgp4unit.cpp
    model/vector-extensions.cc
  HEADER_FILES
    model/iers-data.h
    model/julian-date.h
    model/satellite.h
    model/satellite-position-helper.h
    model/satellite-position-mobility-model.h
    model/sgp4ext.h
    model/sgp4io.h
    model/sgp4unit.h
    model/vector-extensions.h
  LIBRARIES_TO_LINK
    ${libcore}
    ${libmobility}
)

if(${NS3_SATELLITE_REGENERATE_IERS_DATA})
  add_dependencies(${libsatellite} satellite-generate)
endif()
