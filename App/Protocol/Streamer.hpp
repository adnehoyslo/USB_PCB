#pragma once
// Bygger pakker for de aktive strømmene og legger dem i en sendebuffer (ringbuffer).
// Ingen HAL-avhengighet: App-koden henter ut byte-ene og sender dem via CDC_Transmit_FS.
#include "Packet.hpp"
#include <cstddef>
#include <cstdint>

namespace Protocol {

class Streamer {
public:
    static constexpr size_t TX_BUFFER_SIZE = 4096;  // ~3.7 batcher à 50 IMU-pakker

    // --- Kommandoer fra PC ---
    void handleCommand(const Command& cmd);          // kall fra main-loop (ikke fra ISR)
    uint8_t activeStreams() const { return activeStreams_; }
    bool isActive(Stream s) const { return (activeStreams_ & s) != 0; }
    bool statusRequested() { bool r = statusRequested_; statusRequested_ = false; return r; }

    // --- Data inn ---
    // `raw` = nSamples*12 byte rett fra BMI270 (acc+gyro, little-endian). Sample k får tidsstempel
    // endTimestampMs - (nSamples-1-k)*samplePeriodMs, siden bufferen leveres når siste sample er ferdig.
    void pushImuBatch(const uint8_t* raw, size_t nSamples, uint32_t endTimestampMs, uint32_t samplePeriodMs);
    void pushPower(Type type, uint16_t voltageRaw, int16_t currentRaw, uint16_t powerRaw, uint32_t timestampMs);
    void pushStatus(uint32_t timestampMs, uint8_t flags);

    // --- Data ut (til USB) ---
    // Gir et sammenhengende stykke som kan sendes. Etter at USB er ferdig: kall consume(len).
    size_t peek(const uint8_t*& data) const;
    void consume(size_t len);
    size_t pendingBytes() const { return count_; }

    uint16_t droppedPackets() const { return droppedPackets_; }

private:
    void push(Type type, const uint8_t* payload, size_t len, uint32_t timestampMs);

    uint8_t buffer_[TX_BUFFER_SIZE];
    size_t head_ = 0;   // neste skriveposisjon
    size_t tail_ = 0;   // neste leseposisjon
    size_t count_ = 0;

    uint8_t seq_[4] = {0, 0, 0, 0};  // IMU, VBUS, TRIMMER, STATUS
    uint8_t activeStreams_ = 0;
    bool statusRequested_ = false;
    uint16_t droppedPackets_ = 0;
};

}  // namespace Protocol
