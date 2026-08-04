set(satellite_network_libraries
    ${libcore}
    ${libinternet}
    ${libapplications}
    ${libpoint-to-point}
    ${libsatellite}
    ${libmobility}
    ${libinternet-apps}
    ${libbasic-sim}
)

if(${ENABLE_MPI})
  list(APPEND satellite_network_libraries
      ${libmpi}
      MPI::MPI_CXX
  )
endif()

if(${ENABLE_MTP})
  list(APPEND satellite_network_libraries ${libmtp})
endif()

build_lib(
  LIBNAME satellite-network
  SOURCE_FILES
    model/point-to-point-laser-net-device.cc
    model/point-to-point-laser-channel.cc
    model/point-to-point-laser-remote-channel.cc
    model/gsl-net-device.cc
    model/gsl-channel.cc
    model/ground-station.cc
    helper/gsl-helper.cc
    helper/point-to-point-laser-helper.cc
    model/topology-satellite-network.cc
    model/arbiter-satnet.cc
    model/arbiter-single-forward.cc
    helper/arbiter-single-forward-helper.cc
    helper/gsl-if-bandwidth-helper.cc
  HEADER_FILES
    model/point-to-point-laser-net-device.h
    model/point-to-point-laser-channel.h
    model/point-to-point-laser-remote-channel.h
    model/gsl-net-device.h
    model/gsl-channel.h
    model/ground-station.h
    helper/gsl-helper.h
    helper/point-to-point-laser-helper.h
    model/topology-satellite-network.h
    model/arbiter-satnet.h
    model/arbiter-single-forward.h
    helper/arbiter-single-forward-helper.h
    helper/gsl-if-bandwidth-helper.h
  LIBRARIES_TO_LINK
    ${satellite_network_libraries}
)
