// handover-3gnb.cc
// Stage 1 scenario: 3 gNBs along a road, 1 UE moving at constant speed.
// Built from the setup order used in contrib/nr/test/nr-test-handover-scenarios.cc
// and nr-test-x2-handover.cc.
//
// Outputs (in the directory you run from):
//   <prefix>_timeline.csv  one row every 100 ms: position, serving cell, RRC state,
//                          throughput, loss
//   <prefix>_events.csv    every UE RRC state change (handover start/end, RLF)
// Plus the standard NR trace files if --traces=true.

#include "ns3/core-module.h"
#include "ns3/nr-module.h"
#include "ns3/internet-module.h"
#include "ns3/isotropic-antenna-model.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/nr-channel-helper.h"
#include "ns3/nr-gnb-net-device.h"
#include "ns3/nr-gnb-rrc.h"
#include "ns3/nr-helper.h"
#include "ns3/nr-point-to-point-epc-helper.h"
#include "ns3/nr-qos-rule.h"
#include "ns3/nr-ue-net-device.h"
#include "ns3/nr-ue-rrc.h"
#include "ns3/packet-sink-helper.h"
#include "ns3/packet-sink.h"
#include "ns3/point-to-point-module.h"
#include "ns3/udp-client-server-helper.h"
#include "ns3/udp-client.h"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <vector>

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("Handover3Gnb");

static std::ofstream g_timeline;
static std::ofstream g_events;
static Ptr<NrUeRrc> g_ueRrc;
static Ptr<MobilityModel> g_ueMob;
static Ptr<PacketSink> g_sink;
static Ptr<UdpClient> g_client;
static uint64_t g_lastRx = 0;
static uint64_t g_lastTx = 0;
static double g_samplePeriod = 0.1;
static double g_hoStartS = -1.0;
static std::vector<double> g_interruptionsMs;
static uint32_t g_rlfCount = 0;
static double g_sumThr = 0.0;
static uint32_t g_nSamples = 0;
static const uint32_t kMaxCells = 3;
static uint16_t g_cellIds[kMaxCells] = {0, 0, 0};
static double g_rsrp[kMaxCells] = {NAN, NAN, NAN};
static double g_rsrq[kMaxCells] = {NAN, NAN, NAN};
static double g_sinrDbSum = 0.0;
static uint32_t g_sinrN = 0;

// NrUePhy "ReportUeMeasurements": rnti, cellId, RSRP (dBm), RSRQ (dB), isServingCell, bwpId
static void
OnUeMeas(uint16_t rnti, uint16_t cellId, double rsrp, double rsrq, bool serving, uint8_t bwpId)
{
    for (uint32_t i = 0; i < kMaxCells; i++)
    {
        if (g_cellIds[i] == cellId)
        {
            g_rsrp[i] = rsrp;
            g_rsrq[i] = rsrq;
        }
    }
}

// NrUePhy "DlDataSinr": cellId, rnti, SINR (linear), bwpId  (serving cell only)
static void
OnDlDataSinr(uint16_t cellId, uint16_t rnti, double sinrLin, uint16_t bwpId)
{
    if (sinrLin > 0)
    {
        g_sinrDbSum += 10.0 * std::log10(sinrLin);
        g_sinrN++;
    }
}

static void
PutVal(std::ostream& os, double v)
{
    if (!std::isnan(v))
    {
        os << std::fixed << std::setprecision(2) << v;
    }
}

static void
OnUeState(uint64_t imsi,
          uint16_t cellId,
          uint16_t rnti,
          NrUeRrc::State oldState,
          NrUeRrc::State newState)
{
    double t = Simulator::Now().GetSeconds();
    g_events << std::fixed << std::setprecision(4) << t << "," << ToString(oldState) << ","
             << ToString(newState) << "," << cellId << "\n";

    if (newState == NrUeRrc::CONNECTED_HANDOVER)
    {
        g_hoStartS = t;
    }
    else if (oldState == NrUeRrc::CONNECTED_HANDOVER && newState == NrUeRrc::CONNECTED_NORMALLY &&
             g_hoStartS >= 0)
    {
        g_interruptionsMs.push_back((t - g_hoStartS) * 1000.0);
        g_hoStartS = -1.0;
    }
}

static void
OnRlf(uint64_t imsi, uint16_t cellId, uint16_t rnti)
{
    g_rlfCount++;
    g_events << std::fixed << std::setprecision(4) << Simulator::Now().GetSeconds()
             << ",RLF,RLF," << cellId << "\n";
}

static void
Sample()
{
    double t = Simulator::Now().GetSeconds();
    Vector p = g_ueMob->GetPosition();
    uint64_t rx = g_sink->GetTotalRx();
    uint64_t tx = g_client->GetTotalTx();
    double dRx = static_cast<double>(rx - g_lastRx);
    double dTx = static_cast<double>(tx - g_lastTx);
    g_lastRx = rx;
    g_lastTx = tx;

    double thrMbps = dRx * 8.0 / g_samplePeriod / 1e6;
    double lossPct = (dTx > 0) ? std::max(0.0, 100.0 * (dTx - dRx) / dTx) : 0.0;

    g_timeline << std::fixed << std::setprecision(3) << t << "," << p.x << "," << p.y << ","
               << g_ueRrc->GetCellId() << "," << ToString(g_ueRrc->GetState()) << ","
               << std::setprecision(3) << thrMbps << "," << lossPct << ",";
    for (uint32_t i = 0; i < kMaxCells; i++)
    {
        PutVal(g_timeline, g_rsrp[i]);
        g_timeline << ",";
    }
    for (uint32_t i = 0; i < kMaxCells; i++)
    {
        PutVal(g_timeline, g_rsrq[i]);
        g_timeline << ",";
    }
    if (g_sinrN > 0)
    {
        PutVal(g_timeline, g_sinrDbSum / g_sinrN);
    }
    g_timeline << "\n";
    g_sinrDbSum = 0.0;
    g_sinrN = 0;

    if (t > 1.0)
    {
        g_sumThr += thrMbps;
        g_nSamples++;
    }
    Simulator::Schedule(Seconds(g_samplePeriod), &Sample);
}

int
main(int argc, char* argv[])
{
    double speed = 20.0;       // m/s
    double startX = 150.0;     // m
    double endX = 1650.0;      // m
    double firstCellX = 300.0; // m
    double cellSpacing = 600.0;
    double gnbHeight = 25.0;
    double txPowerDbm = 20.0;
    double trafficMbps = 8.0;
    bool idealRrc = true;
    bool traces = true;
    double centerFreq = 3.5e9;
    double bandwidthHz = 20e6;
    bool shadowing = false;
    std::string algo = "ns3::NrNoOpHandoverAlgorithm";
    std::string prefix = "ho3";

    CommandLine cmd(__FILE__);
    cmd.AddValue("speed", "UE speed in m/s", speed);
    cmd.AddValue("startX", "UE start x (m)", startX);
    cmd.AddValue("endX", "UE end x (m)", endX);
    cmd.AddValue("firstCellX", "x of gNB 0 (m)", firstCellX);
    cmd.AddValue("cellSpacing", "distance between gNBs (m)", cellSpacing);
    cmd.AddValue("txPower", "gNB TX power in dBm", txPowerDbm);
    cmd.AddValue("trafficMbps", "downlink UDP offered load in Mb/s", trafficMbps);
    cmd.AddValue("idealRrc", "use ideal RRC", idealRrc);
    cmd.AddValue("traces", "enable standard NR trace files", traces);
    cmd.AddValue("centerFreq", "carrier frequency in Hz", centerFreq);
    cmd.AddValue("bandwidth", "bandwidth in Hz", bandwidthHz);
    cmd.AddValue("shadowing", "enable shadow fading", shadowing);
    cmd.AddValue("algo",
                 "handover algorithm TypeId. NoOp = scripted handovers at cell midpoints",
                 algo);
    cmd.AddValue("prefix", "output file prefix", prefix);
    cmd.Parse(argc, argv);

    const uint32_t nGnb = 3;
    const double tMoveStart = 0.6;
    const double tEnd = tMoveStart + (endX - startX) / speed + 0.5;

    Config::SetDefault("ns3::NrGnbPhy::TxPower", DoubleValue(txPowerDbm));
    Config::SetDefault("ns3::NrUePhy::TxPower", DoubleValue(23));
    Config::SetDefault("ns3::NrUePhy::EnableUplinkPowerControl", BooleanValue(false));
    if (!idealRrc)
    {
        // keep RLF from firing while the UE moves between cells (same as the X2 test)
        Config::SetDefault("ns3::NrUeRrc::N310", UintegerValue(20));
        Config::SetDefault("ns3::NrUeRrc::N311", UintegerValue(10));
        Config::SetDefault("ns3::NrUeRrc::T310", TimeValue(Seconds(2)));
    }

    NodeContainer gnbNodes;
    gnbNodes.Create(nGnb);
    NodeContainer ueNodes;
    ueNodes.Create(1);

    // gNBs fixed on the road axis, UE moves along x
    Ptr<ListPositionAllocator> gnbPos = CreateObject<ListPositionAllocator>();
    for (uint32_t i = 0; i < nGnb; i++)
    {
        gnbPos->Add(Vector(firstCellX + i * cellSpacing, 0.0, gnbHeight));
    }
    MobilityHelper mobGnb;
    mobGnb.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobGnb.SetPositionAllocator(gnbPos);
    mobGnb.Install(gnbNodes);

    Ptr<ListPositionAllocator> uePos = CreateObject<ListPositionAllocator>();
    uePos->Add(Vector(startX, 10.0, 1.5));
    MobilityHelper mobUe;
    mobUe.SetMobilityModel("ns3::ConstantVelocityMobilityModel");
    mobUe.SetPositionAllocator(uePos);
    mobUe.Install(ueNodes);
    g_ueMob = ueNodes.Get(0)->GetObject<MobilityModel>();
    Ptr<ConstantVelocityMobilityModel> ueCv =
        ueNodes.Get(0)->GetObject<ConstantVelocityMobilityModel>();
    Simulator::Schedule(Seconds(tMoveStart), [ueCv, speed]() {
        ueCv->SetVelocity(Vector(speed, 0.0, 0.0));
    });

    Ptr<NrPointToPointEpcHelper> epcHelper = CreateObject<NrPointToPointEpcHelper>();
    Ptr<NrHelper> nrHelper = CreateObject<NrHelper>();
    nrHelper->SetEpcHelper(epcHelper);
    nrHelper->SetAttribute("UseIdealRrc", BooleanValue(idealRrc));
    nrHelper->SetSchedulerTypeId(TypeId::LookupByName("ns3::NrMacSchedulerTdmaRR"));
    nrHelper->SetHandoverAlgorithmType(algo);

    // Beamforming helper, channel and antennas set up the same way as examples/cttc-nr-demo.cc
    Ptr<IdealBeamformingHelper> idealBeamformingHelper = CreateObject<IdealBeamformingHelper>();
    nrHelper->SetBeamformingHelper(idealBeamformingHelper);

    CcBwpCreator ccBwpCreator;
    CcBwpCreator::SimpleOperationBandConf bandConf(centerFreq, bandwidthHz, 1);
    OperationBandInfo band = ccBwpCreator.CreateOperationBandContiguousCc(bandConf);

    Ptr<NrChannelHelper> channelHelper = CreateObject<NrChannelHelper>();
    channelHelper->ConfigureFactories("UMi", "Default", "ThreeGpp");
    channelHelper->SetChannelConditionModelAttribute("UpdatePeriod", TimeValue(MilliSeconds(0)));
    channelHelper->SetPathlossAttribute("ShadowingEnabled", BooleanValue(shadowing));
    channelHelper->AssignChannelsToBands({band});
    BandwidthPartInfoPtrVector allBwps = CcBwpCreator::GetAllBwps({band});

    idealBeamformingHelper->SetAttribute("BeamformingMethod",
                                         TypeIdValue(DirectPathBeamforming::GetTypeId()));

    nrHelper->SetUeAntennaAttribute("NumRows", UintegerValue(2));
    nrHelper->SetUeAntennaAttribute("NumColumns", UintegerValue(4));
    nrHelper->SetUeAntennaAttribute("AntennaElement",
                                    PointerValue(CreateObject<IsotropicAntennaModel>()));
    nrHelper->SetGnbAntennaAttribute("NumRows", UintegerValue(4));
    nrHelper->SetGnbAntennaAttribute("NumColumns", UintegerValue(8));
    nrHelper->SetGnbAntennaAttribute("AntennaElement",
                                     PointerValue(CreateObject<IsotropicAntennaModel>()));

    NetDeviceContainer gnbDevs = nrHelper->InstallGnbDevice(gnbNodes, allBwps);
    NetDeviceContainer ueDevs = nrHelper->InstallUeDevice(ueNodes, allBwps);

    for (auto it = gnbDevs.Begin(); it != gnbDevs.End(); ++it)
    {
        (*it)->GetObject<NrGnbNetDevice>()->GetRrc()->SetAttribute("AdmitHandoverRequest",
                                                                   BooleanValue(true));
    }

    // Remote host behind the PGW (same as the X2 test)
    NodeContainer remoteHostContainer;
    remoteHostContainer.Create(1);
    Ptr<Node> remoteHost = remoteHostContainer.Get(0);
    InternetStackHelper internet;
    internet.Install(remoteHostContainer);

    PointToPointHelper p2ph;
    p2ph.SetDeviceAttribute("DataRate", DataRateValue(DataRate("100Gb/s")));
    p2ph.SetDeviceAttribute("Mtu", UintegerValue(1500));
    p2ph.SetChannelAttribute("Delay", TimeValue(Seconds(0.010)));
    NetDeviceContainer internetDevices = p2ph.Install(epcHelper->GetPgwNode(), remoteHost);
    Ipv4AddressHelper ipv4h;
    ipv4h.SetBase("1.0.0.0", "255.0.0.0");
    Ipv4InterfaceContainer internetIfaces = ipv4h.Assign(internetDevices);

    Ipv4StaticRoutingHelper routingHelper;
    Ptr<Ipv4StaticRouting> remoteRouting =
        routingHelper.GetStaticRouting(remoteHost->GetObject<Ipv4>());
    remoteRouting->AddNetworkRouteTo(Ipv4Address("7.0.0.0"), Ipv4Mask("255.0.0.0"), 1);

    internet.Install(ueNodes);
    Ipv4InterfaceContainer ueIfaces = epcHelper->AssignUeIpv4Address(NetDeviceContainer(ueDevs));

    if (traces)
    {
        nrHelper->EnableTraces();
    }

    // Attach to gNB 0 (needs the IP stack to be installed first)
    nrHelper->AttachToGnb(ueDevs.Get(0), gnbDevs.Get(0));

    // Downlink UDP stream with a dedicated QoS flow (same pattern as the X2 test)
    const uint16_t dlPort = 10001;
    const uint32_t pktSize = 1000;
    const double intervalS = (pktSize * 8.0) / (trafficMbps * 1e6);

    PacketSinkHelper sinkHelper("ns3::UdpSocketFactory",
                                InetSocketAddress(Ipv4Address::GetAny(), dlPort));
    ApplicationContainer sinkApps = sinkHelper.Install(ueNodes.Get(0));
    g_sink = sinkApps.Get(0)->GetObject<PacketSink>();
    sinkApps.Start(Seconds(0));

    UdpClientHelper clientHelper(ueIfaces.GetAddress(0), dlPort);
    clientHelper.SetAttribute("Interval", TimeValue(Seconds(intervalS)));
    clientHelper.SetAttribute("PacketSize", UintegerValue(pktSize));
    clientHelper.SetAttribute("MaxPackets", UintegerValue(100000000));
    ApplicationContainer clientApps = clientHelper.Install(remoteHost);
    g_client = clientApps.Get(0)->GetObject<UdpClient>();
    clientApps.Start(Seconds(0.4));
    clientApps.Stop(Seconds(tEnd - 0.1));

    Ptr<NrQosRule> rule = Create<NrQosRule>();
    NrQosRule::PacketFilter dlpf;
    dlpf.localPortStart = dlPort;
    dlpf.localPortEnd = dlPort;
    rule->Add(dlpf);
    NrQosFlow flow(NrQosFlow::NGBR_VIDEO_TCP_DEFAULT);
    nrHelper->ActivateDedicatedQosFlow(ueDevs.Get(0), flow, rule);

    nrHelper->AddX2Interface(gnbNodes);

    // Traces
    g_ueRrc = ueDevs.Get(0)->GetObject<NrUeNetDevice>()->GetRrc();
    g_ueRrc->TraceConnectWithoutContext("StateTransition", MakeCallback(&OnUeState));
    g_ueRrc->TraceConnectWithoutContext("RadioLinkFailure", MakeCallback(&OnRlf));

    for (uint32_t i = 0; i < nGnb; i++)
    {
        g_cellIds[i] = gnbDevs.Get(i)->GetObject<NrGnbNetDevice>()->GetCellId();
    }
    Ptr<NrUePhy> uePhy = ueDevs.Get(0)->GetObject<NrUeNetDevice>()->GetPhy(0);
    uePhy->TraceConnectWithoutContext("ReportUeMeasurements", MakeCallback(&OnUeMeas));
    uePhy->TraceConnectWithoutContext("DlDataSinr", MakeCallback(&OnDlDataSinr));

    g_timeline.open(prefix + "_timeline.csv");
    g_timeline << "t_s,ue_x_m,ue_y_m,serving_cell,rrc_state,throughput_mbps,loss_pct,rsrp0_dbm,rsrp1_dbm,rsrp2_dbm,rsrq0_db,rsrq1_db,rsrq2_db,sinr_serving_db\n";
    g_events.open(prefix + "_events.csv");
    g_events << "t_s,from_state,to_state,cell_id\n";
    Simulator::Schedule(Seconds(g_samplePeriod), &Sample);

    // Scripted handovers at the midpoint between neighbouring cells (NoOp algorithm only)
    if (algo == "ns3::NrNoOpHandoverAlgorithm")
    {
        for (uint32_t i = 0; i + 1 < nGnb; i++)
        {
            double midX = firstCellX + (i + 0.5) * cellSpacing;
            double tHo = tMoveStart + (midX - startX) / speed;
            std::cout << "Scripted handover gNB " << i << " -> " << i + 1 << " at t=" << tHo
                      << " s (x=" << midX << " m)\n";
            Simulator::Schedule(Seconds(tHo), [nrHelper, ueDevs, gnbDevs, i]() {
                nrHelper->HandoverRequest(Seconds(0.0),
                                          ueDevs.Get(0),
                                          gnbDevs.Get(i),
                                          gnbDevs.Get(i + 1));
            });
        }
    }

    Simulator::Stop(Seconds(tEnd));
    Simulator::Run();
    Simulator::Destroy();

    g_timeline.close();
    g_events.close();

    double meanInt = 0.0;
    for (double v : g_interruptionsMs)
    {
        meanInt += v;
    }
    if (!g_interruptionsMs.empty())
    {
        meanInt /= g_interruptionsMs.size();
    }
    std::cout << "\n=== Summary ===\n"
              << "completed handovers : " << g_interruptionsMs.size() << "\n"
              << "mean HO time (ms)   : " << meanInt << "  (CONNECTED_HANDOVER -> CONNECTED_NORMALLY)\n"
              << "RLF events          : " << g_rlfCount << "\n"
              << "mean throughput Mb/s: " << (g_nSamples ? g_sumThr / g_nSamples : 0.0) << "\n"
              << "files: " << prefix << "_timeline.csv, " << prefix << "_events.csv\n";
    return 0;
}
