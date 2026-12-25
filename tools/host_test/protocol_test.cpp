// Verifiserer C++-protokollen på PC. Skriver pakker til stdout som hex for kryss-sjekk mot Python.
#include "Packet.hpp"
#include "Streamer.hpp"
#include <cassert>
#include <cstdio>
#include <vector>

using namespace Protocol;

static void hex(const uint8_t* d, size_t n) {
    for (size_t i = 0; i < n; ++i) std::printf("%02x", d[i]);
    std::printf("\n");
}

int main(int argc, char**) {
    // CRC8 "123456789" med poly 0x07 skal gi 0xF4 (standard CRC-8 sjekkverdi)
    const uint8_t check[] = {'1','2','3','4','5','6','7','8','9'};
    assert(crc8(check, 9) == 0xF4);

    // Kommando-parser: gyldig, støy foran, korrupt etterfulgt av gyldig
    {
        CommandParser p; Command c{};
        uint8_t frame[4];
        buildCommand(frame, Cmd::SET_STREAMS, 0x0B);
        bool got = false;
        const uint8_t noise[] = {0x00, 0x12, 0xBB, 0xFF};  // støy inkl. falsk startbyte
        for (uint8_t b : noise) got |= p.feed(b, c);
        for (uint8_t b : frame) { if (p.feed(b, c)) got = true; }
        // Den falske 0xBB + 0xFF + (BB,01,0B) -> CRC feiler, parseren må resynke på ekte ramme
        assert(got && c.cmd == 0x01 && c.arg == 0x0B);
    }

    // Streamer: kommando slår på IMU, batch fylles, SEQ-hull ved overflow
    {
        Streamer s; Command c{static_cast<uint8_t>(Cmd::SET_STREAMS), STREAM_IMU | STREAM_VBUS};
        s.handleCommand(c);
        assert(s.activeStreams() == (STREAM_IMU | STREAM_VBUS));
        assert(s.statusRequested());
        uint8_t raw[12 * 50];
        for (size_t i = 0; i < sizeof raw; ++i) raw[i] = static_cast<uint8_t>(i);
        s.pushImuBatch(raw, 50, 5000, 10);
        assert(s.pendingBytes() == 50 * (HEADER_SIZE + 12 + 1));
        s.pushPower(Type::TRIMMER, 1, 2, 3, 100);       // ikke aktiv -> ingenting
        assert(s.pendingBytes() == 50 * 20);
        // Overflow: fyll til det ikke er plass
        for (int i = 0; i < 10; ++i) s.pushImuBatch(raw, 50, 6000, 10);
        assert(s.droppedPackets() > 0);
        // Drener via peek/consume (tester wrap)
        size_t total = 0;
        while (s.pendingBytes()) { const uint8_t* d; size_t n = s.peek(d); total += n; s.consume(n); }
        assert(total > 0);
    }

    // Gullpakker som Python-testen sammenligner med
    if (argc > 1) {
        uint8_t pkt[MAX_PACKET];
        const uint8_t imu[12] = {1,0, 2,0, 3,0, 0xFF,0xFF, 0x00,0x80, 0xFF,0x7F};
        hex(pkt, buildPacket(pkt, Type::IMU, 7, 123456, imu, 12));
        const uint8_t pw[6] = {0x34,0x12, 0xFE,0xFF, 0x78,0x56};
        hex(pkt, buildPacket(pkt, Type::VBUS, 255, 0xDEADBEEF, pw, 6));
        uint8_t cmd[4]; buildCommand(cmd, Cmd::SET_STREAMS, 0x0F);
        hex(cmd, 4);
    }
    std::printf("C++ protokolltester OK\n");
    return 0;
}
