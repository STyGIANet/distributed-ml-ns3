#ifndef NETWORK_BACKEND_H
#define NETWORK_BACKEND_H

#include <cstdint>
#include <functional>
#include <string>

namespace ns3
{

class NetworkBackend {
  public:
    virtual ~NetworkBackend() = default;

    virtual int Initialize(std::string config_path) = 0;

    virtual void Send(int src,
                      int dst,
                      uint64_t bytes,
                      std::function<void()> send_completion_cb,
                      std::function<void()> recv_completion_cb) = 0;

    virtual void Run() = 0;

    virtual void Finalize() = 0;

    virtual int GetNumNodes() const = 0;
};

} // namespace ns3

#endif
