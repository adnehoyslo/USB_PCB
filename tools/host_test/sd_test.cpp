// Tester SdLogger + Streamer sammen: pakker skal havne uendret i LOGnnn.BIN, og feil skal låses.
#include "SD_CARD.hpp"
#include <cassert>
#include <cstdio>
#include <unistd.h>
#include <vector>

int g_fail_write = 0;
int g_card_ready = 1;
extern "C" int SD_IsReady(void) { return g_card_ready; }
using namespace Protocol;

int main() {
    chdir("/tmp");
    std::remove("LOG001.BIN"); std::remove("LOG002.BIN");
    Streamer s; SdLogger sd;
    uint8_t raw[12 * 50] = {1, 2, 3};

    sd.poll(s, 0);
    assert(!sd.isOpen());                              // ingen fil før kommando

    s.handleCommand({static_cast<uint8_t>(Cmd::SET_STREAMS), STREAM_IMU | STREAM_SD_LOG});
    sd.poll(s, 1);
    assert(sd.isOpen());
    s.pushImuBatch(raw, 50, 1000, 10);
    for (int i = 0; i < 40; ++i) sd.poll(s, 2 + i * 30);     // tøm køen over flere runder
    assert(s.pendingSdBytes() == 0);

    s.handleCommand({static_cast<uint8_t>(Cmd::SET_STREAMS), STREAM_IMU});  // SD av
    sd.poll(s, 5000);
    assert(!sd.isOpen());

    FILE* f = std::fopen("LOG001.BIN", "rb");
    assert(f);
    std::fseek(f, 0, SEEK_END);
    assert(std::ftell(f) == 50 * (long)(HEADER_SIZE + 12 + 1));
    std::fclose(f);

    // Ny logging -> ny fil (LOG002), og skrivefeil låser feil-flagget
    s.handleCommand({static_cast<uint8_t>(Cmd::SET_STREAMS), STREAM_IMU | STREAM_SD_LOG});
    sd.poll(s, 6000);
    assert(sd.isOpen());
    g_fail_write = 1;
    s.pushImuBatch(raw, 50, 7000, 10);
    sd.poll(s, 6100);
    assert(sd.hasError() && !sd.isOpen());
    sd.poll(s, 6200);
    assert(!sd.isOpen());                              // forsøker ikke på nytt mens biten står på
    g_fail_write = 0;

    // Kortet opptatt: ingenting skrives, køen vokser; når det er klart igjen tømmes den (ingen blokkering)
    s.handleCommand({static_cast<uint8_t>(Cmd::SET_STREAMS), STREAM_IMU});   // lukk feilet logg
    sd.poll(s, 7000);
    s.handleCommand({static_cast<uint8_t>(Cmd::SET_STREAMS), STREAM_IMU | STREAM_SD_LOG});
    sd.poll(s, 7100);
    assert(sd.isOpen());
    g_card_ready = 0;
    s.pushImuBatch(raw, 50, 8000, 10);
    for (int i = 0; i < 10; ++i) sd.poll(s, 7200 + i);
    assert(s.pendingSdBytes() == 50 * (HEADER_SIZE + 12 + 1));              // uberørt mens kortet er opptatt
    g_card_ready = 1;
    sd.poll(s, 7300);
    assert(s.pendingSdBytes() < 50 * (HEADER_SIZE + 12 + 1));               // én skriving per runde
    for (int i = 0; i < 5; ++i) sd.poll(s, 7400 + i);
    assert(s.pendingSdBytes() == 0 || s.pendingSdBytes() < 512);            // resten (<1 sektor) ligger til stopp
    std::printf("SD-logger test OK\n");
    return 0;
}
