#include "Link.h"
#include "Streamer.hpp"
#include "usbd_cdc_if.h"

extern USBD_HandleTypeDef hUsbDeviceFS;

namespace {

constexpr uint8_t CMD_QUEUE_SIZE = 8;  // må være potens av 2

Protocol::Streamer g_streamer;
Protocol::CommandParser g_parser;

// Enkel enkelt-produsent/enkelt-konsument-kø: USB-avbrudd skriver, main-loop leser.
Protocol::Command g_queue[CMD_QUEUE_SIZE];
volatile uint8_t g_qHead = 0;
volatile uint8_t g_qTail = 0;

bool g_statusPending = false;
uint32_t g_statusDueMs = 0;
uint32_t g_lastStatusMs = 0;

size_t g_inFlight = 0;  // antall byte i ringbufferen som USB sender akkurat nå

}  // namespace

Protocol::Streamer& Link_Streamer() { return g_streamer; }

extern "C" void Link_OnRx(const uint8_t* data, uint32_t len) {
    Protocol::Command cmd;
    for (uint32_t i = 0; i < len; ++i) {
        if (g_parser.feed(data[i], cmd)) {
            const uint8_t next = (g_qHead + 1) & (CMD_QUEUE_SIZE - 1);
            if (next != g_qTail) {  // full kø: kommandoen kastes
                g_queue[g_qHead] = cmd;
                g_qHead = next;
            }
        }
    }
}

extern "C" int Link_SdLoggingRequested(void) {
    return g_streamer.isActive(Protocol::STREAM_SD_LOG) ? 1 : 0;
}

extern "C" void Link_Poll(uint32_t nowMs) {
    // 1) Kommandoer
    while (g_qTail != g_qHead) {
        g_streamer.handleCommand(g_queue[g_qTail]);
        g_qTail = (g_qTail + 1) & (CMD_QUEUE_SIZE - 1);
    }
    // Status sendes litt ETTER en kommando, slik at SD-loggeren rekker å åpne/lukke filen først
    // (ellers rapporteres gammel tilstand). Deretter hvert sekund så lenge noe er på eller en fil er åpen.
    if (g_streamer.statusRequested()) {
        g_statusPending = true;
        g_statusDueMs = nowMs + 100;
    }
    const bool busy = g_streamer.activeStreams() != 0 || g_streamer.statusFlags() != 0;
    if ((g_statusPending && static_cast<int32_t>(nowMs - g_statusDueMs) >= 0) ||
        (busy && nowMs - g_lastStatusMs >= 1000)) {
        g_statusPending = false;
        g_lastStatusMs = nowMs;
        g_streamer.pushStatus(nowMs);
    }

    // 2) USB-sending. CDC_Transmit_FS lagrer bare en peker, så ringbufferen må være urørt til sendingen er ferdig.
    auto* hcdc = static_cast<USBD_CDC_HandleTypeDef*>(hUsbDeviceFS.pClassData);
    if (hcdc == nullptr || hcdc->TxState != 0) {
        return;  // USB opptatt (eller ikke tilkoblet ennå)
    }
    if (g_inFlight > 0) {  // forrige sending er ferdig: frigjør plassen
        g_streamer.consume(g_inFlight);
        g_inFlight = 0;
    }
    const uint8_t* data = nullptr;
    size_t n = g_streamer.peek(data);
    if (n == 0) {
        return;
    }
    if (n > 2048) {
        n = 2048;
    }
    if (CDC_Transmit_FS(const_cast<uint8_t*>(data), static_cast<uint16_t>(n)) == USBD_OK) {
        g_inFlight = n;
    }
}
