set(network_backend_libraries
    ${libcore}
    ${libnetwork}
    ${libinternet}
    ${libapplications}
    ${libsatellite-network}
    ${libbasic-sim}
)

if(${ENABLE_MTP})
  list(APPEND network_backend_libraries ${libmtp})
endif()

build_lib(
  LIBNAME network_backend
  SOURCE_FILES
      model/hypatia_backend.cc
  HEADER_FILES
      model/network_backend.h
      model/hypatia_backend.h
  LIBRARIES_TO_LINK
      ${network_backend_libraries}
)
