message(STATUS "Processing basic-sim")
build_lib(
  LIBNAME basic-sim
  SOURCE_FILES
    model/core/basic-simulation.cc
    model/core/exp-util.cc
    model/core/arbiter.cc
    model/core/ipv4-arbiter-routing.cc
    helper/core/ipv4-arbiter-routing-helper.cc
    helper/core/tcp-optimizer.cc
  HEADER_FILES
    model/core/basic-simulation.h
    model/core/exp-util.h
    model/core/topology.h
    model/core/arbiter.h
    model/core/ipv4-arbiter-routing.h
    helper/core/ipv4-arbiter-routing-helper.h
    helper/core/tcp-optimizer.h
  LIBRARIES_TO_LINK
    ${libcore}
    ${libinternet}
    ${libapplications}
    ${libpoint-to-point}
    ${libtraffic-control}
)
