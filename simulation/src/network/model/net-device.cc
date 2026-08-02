/*
 * Copyright (c) 2005,2006 INRIA
 *
 * SPDX-License-Identifier: GPL-2.0-only
 *
 * Author: Mathieu Lacage <mathieu.lacage@sophia.inria.fr>
 */

#include "net-device.h"

#include "ns3/log.h"

namespace ns3
{

NS_LOG_COMPONENT_DEFINE("NetDevice");

NS_OBJECT_ENSURE_REGISTERED(NetDevice);

TypeId
NetDevice::GetTypeId()
{
    static TypeId tid = TypeId("ns3::NetDevice").SetParent<Object>().SetGroupName("Network");
    return tid;
}

NetDevice::~NetDevice()
{
    NS_LOG_FUNCTION(this);
}

Address
NetDevice::GetAddressFor(const Address& /*remoteAddr*/) const
{
    return GetAddress();
}

bool
NetDevice::IsQbb() const
{
    return false;
}

bool
NetDevice::SwitchSend(uint32_t, Ptr<Packet>, CustomHeader&)
{
    NS_LOG_WARN("NetDevice::SwitchSend not implemented");
    return false;
}

} // namespace ns3
