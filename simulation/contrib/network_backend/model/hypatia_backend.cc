#include "hypatia_backend.h"

#include "ns3/address.h"
#include "ns3/application-container.h"
#include "ns3/arbiter-single-forward-helper.h"
#include "ns3/boolean.h"
#include "ns3/bulk-send-application.h"
#include "ns3/bulk-send-helper.h"
#include "ns3/gsl-if-bandwidth-helper.h"
#include "ns3/inet-socket-address.h"
#include "ns3/ipv4.h"
#include "ns3/node.h"
#include "ns3/nstime.h"
#include "ns3/packet.h"
#include "ns3/packet-sink-helper.h"
#include "ns3/packet-sink.h"
#include "ns3/simulator.h"
#include "ns3/string.h"
#include "ns3/uinteger.h"
#ifdef NS3_MTP
#include "ns3/mtp-interface.h"
#endif

#include <algorithm>
#include <deque>
#include <iostream>
#include <limits>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <unordered_map>
#include <utility>
#include <vector>

namespace ns3
{
namespace
{

std::vector<Ipv4Address> GetUsableIpv4Addresses(Ptr<Node> node) {
    auto ipv4 = node->GetObject<ns3::Ipv4>();
    if (ipv4 == nullptr) {
        throw std::runtime_error("Node has no IPv4 object");
    }

    std::vector<Ipv4Address> addresses;
    for (uint32_t ifIndex = 0; ifIndex < ipv4->GetNInterfaces(); ++ifIndex) {
        for (uint32_t addrIndex = 0; addrIndex < ipv4->GetNAddresses(ifIndex); ++addrIndex) {
            ns3::Ipv4Address addr = ipv4->GetAddress(ifIndex, addrIndex).GetLocal();
            if (addr != ns3::Ipv4Address("0.0.0.0") &&
                addr != ns3::Ipv4Address("127.0.0.1")) {
                addresses.push_back(addr);
            }
        }
    }

    if (addresses.empty()) {
        throw std::runtime_error("No usable IPv4 address found for node");
    }
    return addresses;
}

constexpr uint16_t kPersistentFlowPort = 1001;
constexpr int64_t kMtpSinkInstallDelayNs = 1;
constexpr int64_t kMtpClientInstallDelayNs = 2;
constexpr int64_t kMtpRecvCallbackDelayNs = 1;
constexpr int64_t kMtpSendCallbackDelayNs = 2;

} // namespace

class HypatiaBackend::PersistentTcpTransport
{
  public:
    explicit PersistentTcpTransport(const NodeContainer& nodes)
        : m_nodes(nodes)
    {
        const size_t nodeCount = m_nodes.GetN();
        m_addresses.reserve(nodeCount);
        m_sources.reserve(nodeCount);
        m_sinks.reserve(nodeCount);

        for (size_t rank = 0; rank < nodeCount; ++rank)
        {
            const std::vector<Ipv4Address> addresses =
                GetUsableIpv4Addresses(m_nodes.Get(rank));
            for (const Ipv4Address& address : addresses)
            {
                const auto [existing, inserted] =
                    m_rankByAddress.emplace(address.Get(), rank);
                if (!inserted && existing->second != rank)
                {
                    throw std::runtime_error(
                        "HypatiaBackend: an IPv4 address belongs to multiple ranks");
                }
            }
            m_addresses.push_back(addresses.front());
            m_sources.push_back(std::make_unique<SourceState>());
            m_sinks.push_back(std::make_unique<SinkState>());
        }
    }

    void Send(int src,
              int dst,
              uint64_t bytes,
              std::function<void()> sendCompletion,
              std::function<void()> receiveCompletion)
    {
        if (bytes == 0)
        {
            ScheduleCallbacks(src,
                              dst,
                              std::move(sendCompletion),
                              std::move(receiveCompletion));
            return;
        }

        const std::shared_ptr<ConnectionState> connection = GetOrCreateConnection(src, dst);
        {
            std::lock_guard<std::mutex> lock(connection->mutex);
            if (bytes > std::numeric_limits<uint64_t>::max() - connection->queuedBytes)
            {
                throw std::runtime_error(
                    "HypatiaBackend: persistent TCP stream byte offset overflow");
            }

            connection->queuedBytes += bytes;
            connection->pending.push_back(PendingTransfer{
                connection->queuedBytes,
                std::move(receiveCompletion)});
        }

        EnsureSink(dst);
        ScheduleSourceEnqueue(connection, bytes, std::move(sendCompletion));
    }

    void Shutdown()
    {
        if (m_shutdown)
        {
            return;
        }
        m_shutdown = true;

        for (const auto& sinkState : m_sinks)
        {
            Ptr<PacketSink> sink;
            {
                std::lock_guard<std::mutex> lock(sinkState->mutex);
                sink = sinkState->application;
                sinkState->application = nullptr;
                sinkState->installScheduled = false;
            }
            if (sink != nullptr)
            {
                sink->Dispose();
            }
        }

        for (const auto& sourceState : m_sources)
        {
            std::vector<Ptr<BulkSendApplication>> senders;
            {
                std::lock_guard<std::mutex> sourceLock(sourceState->mutex);
                senders.reserve(sourceState->connectionsByDestination.size());
                for (const auto& entry : sourceState->connectionsByDestination)
                {
                    const std::shared_ptr<ConnectionState>& connection = entry.second;
                    std::lock_guard<std::mutex> connectionLock(connection->mutex);
                    if (connection->sender != nullptr)
                    {
                        senders.push_back(connection->sender);
                        connection->sender = nullptr;
                    }
                }
            }
            for (const Ptr<BulkSendApplication>& sender : senders)
            {
                sender->Dispose();
            }
        }
    }

  private:
    struct PendingTransfer
    {
        uint64_t endOffset;
        std::function<void()> receiveCompletion;
    };

    struct ConnectionState
    {
        ConnectionState(int sourceRank, int destinationRank)
            : src(sourceRank), dst(destinationRank)
        {
        }

        std::mutex mutex;
        int src;
        int dst;
        uint64_t queuedBytes{0};
        uint64_t deliveredBytes{0};
        std::deque<PendingTransfer> pending;
        Ptr<BulkSendApplication> sender;
    };

    struct SourceState
    {
        std::mutex mutex;
        std::unordered_map<int, std::shared_ptr<ConnectionState>> connectionsByDestination;
    };

    struct SinkState
    {
        std::mutex mutex;
        bool installScheduled{false};
        Ptr<PacketSink> application;
        std::unordered_map<int, std::shared_ptr<ConnectionState>> connectionsBySource;
    };

    Ipv4Address AddressForRank(int rank) const
    {
        return m_addresses.at(static_cast<size_t>(rank));
    }

    SourceState& SourceForRank(int rank) const
    {
        return *m_sources.at(static_cast<size_t>(rank));
    }

    SinkState& SinkForRank(int rank) const
    {
        return *m_sinks.at(static_cast<size_t>(rank));
    }

    std::shared_ptr<ConnectionState> GetOrCreateConnection(int src, int dst)
    {
        SourceState& source = SourceForRank(src);
        std::lock_guard<std::mutex> sourceLock(source.mutex);
        const auto existing = source.connectionsByDestination.find(dst);
        if (existing != source.connectionsByDestination.end())
        {
            return existing->second;
        }

        auto connection = std::make_shared<ConnectionState>(src, dst);
        SinkState& sink = SinkForRank(dst);
        std::lock_guard<std::mutex> sinkLock(sink.mutex);
        const bool sinkInserted = sink.connectionsBySource.emplace(src, connection).second;
        if (!sinkInserted)
        {
            throw std::runtime_error(
                "HypatiaBackend: duplicate persistent TCP connection state");
        }
        source.connectionsByDestination.emplace(dst, connection);
        return connection;
    }

    void EnsureSink(int dst)
    {
        SinkState& sink = SinkForRank(dst);
        {
            std::lock_guard<std::mutex> lock(sink.mutex);
            if (sink.application != nullptr || sink.installScheduled)
            {
                return;
            }
            sink.installScheduled = true;
        }

        const uint32_t nodeId = m_nodes.Get(static_cast<uint32_t>(dst))->GetId();
#ifdef NS3_MTP
        Simulator::ScheduleWithContext(
            nodeId,
            NanoSeconds(kMtpSinkInstallDelayNs),
            [this, dst]() { InstallSink(dst); });
#else
        InstallSink(dst);
#endif
    }

    void InstallSink(int dst)
    {
        SinkState& sinkState = SinkForRank(dst);
        {
            std::lock_guard<std::mutex> lock(sinkState.mutex);
            if (sinkState.application != nullptr)
            {
                sinkState.installScheduled = false;
                return;
            }
        }

        PacketSinkHelper sinkHelper(
            "ns3::TcpSocketFactory",
            InetSocketAddress(AddressForRank(dst), kPersistentFlowPort));
        ApplicationContainer sinkApps =
            sinkHelper.Install(m_nodes.Get(static_cast<uint32_t>(dst)));
        Ptr<PacketSink> sink = DynamicCast<PacketSink>(sinkApps.Get(0));
        if (sink == nullptr)
        {
            throw std::runtime_error("HypatiaBackend: failed to create persistent PacketSink");
        }

        sink->TraceConnectWithoutContext(
            "RxWithAddresses",
            Callback<void, Ptr<const Packet>, const Address&, const Address&>(
                [this, dst](Ptr<const Packet> packet, const Address& from, const Address&) {
                    HandleReceive(dst, from, packet->GetSize());
                }));

        {
            std::lock_guard<std::mutex> lock(sinkState.mutex);
            sinkState.application = sink;
            sinkState.installScheduled = false;
        }
        sinkApps.Start(Seconds(0));
    }

    void ScheduleSourceEnqueue(const std::shared_ptr<ConnectionState>& connection,
                               uint64_t bytes,
                               std::function<void()> sendCompletion)
    {
        const uint32_t nodeId =
            m_nodes.Get(static_cast<uint32_t>(connection->src))->GetId();
        auto enqueue = [this,
                        connection,
                        bytes,
                        sendCompletion = std::move(sendCompletion)]() mutable {
            EnqueueOnSource(connection, bytes);
            ScheduleCallbacks(connection->src,
                              connection->dst,
                              std::move(sendCompletion),
                              {});
        };
#ifdef NS3_MTP
        Simulator::ScheduleWithContext(
            nodeId,
            NanoSeconds(kMtpClientInstallDelayNs),
            std::move(enqueue));
#else
        Simulator::Schedule(NanoSeconds(1), std::move(enqueue));
#endif
    }

    void EnqueueOnSource(const std::shared_ptr<ConnectionState>& connection,
                         uint64_t bytes)
    {
        Ptr<BulkSendApplication> sender;
        {
            std::lock_guard<std::mutex> lock(connection->mutex);
            sender = connection->sender;
            if (sender == nullptr)
            {
                BulkSendHelper senderHelper(
                    "ns3::TcpSocketFactory",
                    InetSocketAddress(
                        AddressForRank(connection->dst),
                        kPersistentFlowPort));
                senderHelper.SetAttribute("SendSize", UintegerValue(1400));
                senderHelper.SetAttribute("Persistent", BooleanValue(true));
                senderHelper.SetAttribute(
                    "Local",
                    AddressValue(InetSocketAddress(
                        AddressForRank(connection->src),
                        0)));

                ApplicationContainer senderApps = senderHelper.Install(
                    m_nodes.Get(static_cast<uint32_t>(connection->src)));
                sender = DynamicCast<BulkSendApplication>(senderApps.Get(0));
                if (sender == nullptr)
                {
                    throw std::runtime_error(
                        "HypatiaBackend: failed to create persistent BulkSend application");
                }
                connection->sender = sender;
                senderApps.Start(Seconds(0));
            }
        }

        sender->EnqueueBytes(bytes);
    }

    void HandleReceive(int dst, const Address& from, uint64_t bytes)
    {
        if (!InetSocketAddress::IsMatchingType(from))
        {
            throw std::runtime_error(
                "HypatiaBackend: persistent TCP sink received a non-IPv4 peer address");
        }

        const uint32_t sourceAddress = InetSocketAddress::ConvertFrom(from).GetIpv4().Get();
        const auto& rankByAddress = m_rankByAddress;
        const auto sourceRank = rankByAddress.find(sourceAddress);
        if (sourceRank == rankByAddress.end())
        {
            throw std::runtime_error(
                "HypatiaBackend: persistent TCP sink received from an unknown source address");
        }
        const int src = static_cast<int>(sourceRank->second);

        std::shared_ptr<ConnectionState> connection;
        SinkState& sink = SinkForRank(dst);
        {
            std::lock_guard<std::mutex> lock(sink.mutex);
            const auto existing = sink.connectionsBySource.find(src);
            if (existing == sink.connectionsBySource.end())
            {
                throw std::runtime_error(
                    "HypatiaBackend: received bytes without a persistent connection state");
            }
            connection = existing->second;
        }

        std::vector<PendingTransfer> completed;
        {
            std::lock_guard<std::mutex> lock(connection->mutex);
            if (bytes > std::numeric_limits<uint64_t>::max() - connection->deliveredBytes)
            {
                throw std::runtime_error(
                    "HypatiaBackend: persistent TCP delivered byte offset overflow");
            }
            connection->deliveredBytes += bytes;
            if (connection->deliveredBytes > connection->queuedBytes)
            {
                throw std::runtime_error(
                    "HypatiaBackend: persistent TCP delivered more bytes than were queued");
            }

            while (!connection->pending.empty() &&
                   connection->deliveredBytes >= connection->pending.front().endOffset)
            {
                completed.push_back(std::move(connection->pending.front()));
                connection->pending.pop_front();
            }
        }

        for (PendingTransfer& transfer : completed)
        {
            ScheduleCallbacks(src,
                              dst,
                              {},
                              std::move(transfer.receiveCompletion));
        }
    }

    void ScheduleCallbacks(int src,
                           int dst,
                           std::function<void()> sendCompletion,
                           std::function<void()> receiveCompletion)
    {
        if (receiveCompletion)
        {
            const uint32_t dstNodeId =
                m_nodes.Get(static_cast<uint32_t>(dst))->GetId();
            Simulator::ScheduleWithContext(
                dstNodeId,
                NanoSeconds(kMtpRecvCallbackDelayNs),
                [callback = std::move(receiveCompletion)]() { callback(); });
        }
        if (sendCompletion)
        {
            const uint32_t srcNodeId =
                m_nodes.Get(static_cast<uint32_t>(src))->GetId();
            Simulator::ScheduleWithContext(
                srcNodeId,
                NanoSeconds(kMtpSendCallbackDelayNs),
                [callback = std::move(sendCompletion)]() { callback(); });
        }
    }

    NodeContainer m_nodes;
    std::vector<Ipv4Address> m_addresses;
    std::unordered_map<uint32_t, size_t> m_rankByAddress;
    std::vector<std::unique_ptr<SourceState>> m_sources;
    std::vector<std::unique_ptr<SinkState>> m_sinks;
    bool m_shutdown{false};
};

HypatiaBackend::HypatiaBackend() = default;
HypatiaBackend::~HypatiaBackend() = default;

void HypatiaBackend::SetMtpThreadCount(uint32_t threadCount) {
    mtpThreadCount = std::max<uint32_t>(1, threadCount);
}

#ifdef NS3_MTP
uint32_t HypatiaBackend::ConfigureMtpPartitions() {
    const NodeContainer& allNodes = topology->GetNodes();
    const uint32_t nodeCount = allNodes.GetN();
    if (nodeCount == 0) {
        throw std::runtime_error("HypatiaBackend::ConfigureMtpPartitions: topology has no nodes");
    }

    const uint32_t requestedSystemCount = std::max<uint32_t>(1, std::min(mtpThreadCount, nodeCount));
    const uint32_t currentSystemCount =
        MtpInterface::isPartitioned() ? MtpInterface::GetSize() - 1 : 0;
    const uint32_t systemCount =
        currentSystemCount == 0 ? requestedSystemCount : currentSystemCount;
    const uint32_t threadCount = std::max<uint32_t>(1, std::min(mtpThreadCount, systemCount));

    if (!MtpInterface::isPartitioned()) {
        MtpInterface::Enable(threadCount, systemCount);
    }

    for (uint32_t i = 0; i < nodeCount; ++i) {
        const uint32_t systemId = 1 + std::min<uint32_t>(
            systemCount - 1,
            static_cast<uint32_t>((static_cast<uint64_t>(i) * systemCount) / nodeCount));
        allNodes.Get(i)->SetSystemId(systemId);
    }

    std::cout << "[HypatiaBackend] MTP manual partitions="
              << systemCount
              << " threads="
              << threadCount
              << " ns3_nodes="
              << nodeCount
              << std::endl;

    return systemCount;
}
#endif

int HypatiaBackend::Initialize(std::string run_dir) {
    basicSimulation = CreateObject<BasicSimulation>(run_dir);
    Config::SetDefault(
        "ns3::TcpL4Protocol::SocketType",
        StringValue("ns3::" + basicSimulation->GetConfigParamOrFail("tcp_socket_type")));
    TcpOptimizer::OptimizeBasic(basicSimulation);

#ifdef NS3_MTP
    TopologySatelliteNetwork::SetMtpPartitionCount(mtpThreadCount);
#endif

    topology = CreateObject<TopologySatelliteNetwork>(
        basicSimulation,
        Ipv4ArbiterRoutingHelper());

#ifdef NS3_MTP
    ConfigureMtpPartitions();
#endif

    arbiterHelper = std::make_unique<ArbiterSingleForwardHelper>(
        basicSimulation,
        topology->GetNodes());
    gslIfBandwidthHelper = std::make_unique<GslIfBandwidthHelper>(
        basicSimulation,
        topology->GetNodes());

    nodes = topology->GetSatelliteNodes();
    transport = std::make_unique<PersistentTcpTransport>(nodes);
    return nodes.GetN();
}

void HypatiaBackend::Send(int src,
                          int dst,
                          uint64_t bytes,
                          std::function<void()> send_completion_cb,
                          std::function<void()> recv_completion_cb) {
    if (src < 0 || dst < 0) {
        throw std::runtime_error("HypatiaBackend::Send: src/dst must be non-negative");
    }

    if (static_cast<uint32_t>(src) >= nodes.GetN() ||
        static_cast<uint32_t>(dst) >= nodes.GetN()) {
        throw std::runtime_error("HypatiaBackend::Send: src/dst out of range");
    }

    if (!transport) {
        throw std::runtime_error("HypatiaBackend::Send: backend is not initialized");
    }
    transport->Send(src,
                    dst,
                    bytes,
                    std::move(send_completion_cb),
                    std::move(recv_completion_cb));
}

void HypatiaBackend::Run() {
    Simulator::Run();
}

void HypatiaBackend::Finalize() {
    if (topology) {
        topology->CollectUtilizationStatistics();
    }
    if (transport) {
        transport->Shutdown();
    }
    if (basicSimulation) {
        basicSimulation->Finalize();
    }
    transport.reset();
    gslIfBandwidthHelper.reset();
    arbiterHelper.reset();
}

int HypatiaBackend::GetNumNodes() const {
    return nodes.GetN();
}

uint32_t HypatiaBackend::GetNodeIdForRank(int rank) const {
    if (rank < 0 || static_cast<uint32_t>(rank) >= nodes.GetN()) {
        throw std::runtime_error("HypatiaBackend::GetNodeIdForRank: rank out of range");
    }

    return nodes.Get(static_cast<uint32_t>(rank))->GetId();
}

} // namespace ns3
