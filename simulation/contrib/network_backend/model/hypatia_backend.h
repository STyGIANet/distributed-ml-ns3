#ifndef HYPATIA_BACKEND_H
#define HYPATIA_BACKEND_H

#include "network_backend.h"
#include "ns3/arbiter-single-forward-helper.h"
#include "ns3/basic-simulation.h"
#include "ns3/gsl-if-bandwidth-helper.h"
#include "ns3/ipv4-arbiter-routing-helper.h"
#include "ns3/tcp-optimizer.h"
#include "ns3/topology-satellite-network.h"

#include <cstdint>
#include <functional>
#include <memory>
#include <string>

namespace ns3
{

class HypatiaBackend : public NetworkBackend {
  public:
    HypatiaBackend();
    ~HypatiaBackend() override;
    void SetMtpThreadCount(uint32_t threadCount);
    int Initialize(std::string run_dir) override;
    void Send(int src,
              int dst,
              uint64_t bytes,
              std::function<void()> send_completion_cb,
              std::function<void()> recv_completion_cb) override;
    void Run() override;
    void Finalize() override;
    int GetNumNodes() const override;
    uint32_t GetNodeIdForRank(int rank) const;

  private:
    class PersistentTcpTransport;
#ifdef NS3_MTP
    uint32_t ConfigureMtpPartitions();
#endif
    Ptr<BasicSimulation> basicSimulation;
    Ptr<TopologySatelliteNetwork> topology;
    NodeContainer nodes;
    std::unique_ptr<ArbiterSingleForwardHelper> arbiterHelper;
    std::unique_ptr<GslIfBandwidthHelper> gslIfBandwidthHelper;
    std::unique_ptr<PersistentTcpTransport> transport;
    uint32_t mtpThreadCount{1};
};

} // namespace ns3
#endif
