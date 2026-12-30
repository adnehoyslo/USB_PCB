#pragma once
// Bygger pakker for de aktive strømmene og legger dem i en sendebuffer (ringbuffer).
// Ingen HAL-avhengighet: App-koden henter ut byte-ene og sender dem via CDC_Transmit_FS.
#include "Packet.hpp"
#include <cstddef>
#include <cstdint>

namespace Protocol {

// Enkel ringbuffer av byte med sammenhengende peek/consume.
template <size_t N>
class ByteRing {
public:
    size_t free() const { return N - count_; }
    size_t size() const { return count_; }
    void write(const uint8_t* d, size_t n) {  // kaller må ha sjekket free() >= n
        for (size_t i = 0; i < n; ++i) { buf_[head_] = d[i]; head_ = (head_ + 1) % N; }
        count_ += n;
    }
    size_t peek(const uint8_t*& d) const {
        d = buf_ + tail_;
        const size_t untilWrap = N - tail_;
        return count_ < untilWrap ? count_ : untilWrap;
    }
    void consume(size_t n) {
        if (n > count_) n = count_;
        tail_ = (tail_ + n) % N;
        count_ -= n;
    }
    void clear() { head_ = tail_ = count_ = 0; }
private:
    uint8_t buf_[N];
    size_t head_ = 0, tail_ = 0, count_ = 0;
};

class Streamer {
public:
    static constexpr size_t TX_BUFFER_SIZE = 6144;
    static constexpr size_t SD_BUFFER_SIZE = 8192;  // ~0.6 s data ved full logging, tåler at kortet er opptatt en stund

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
    void pushTemp(int16_t raw, uint32_t timestampMs);  // følger IMU-strømmen
    void pushStatus(uint32_t timestampMs);

    // --- Data ut (til USB) ---
    // Gir et sammenhengende stykke som kan sendes. Etter at USB er ferdig: kall consume(len).
    size_t peek(const uint8_t*& data) const { return tx_.peek(data); }
    void consume(size_t len) { tx_.consume(len); }
    size_t pendingBytes() const { return tx_.size(); }

    // --- Data ut (til SD-kort): samme pakker som USB, kopieres bare mens SD-logging er på ---
    size_t peekSd(const uint8_t*& data) const { return sd_.peek(data); }
    void consumeSd(size_t len) { sd_.consume(len); }
    size_t pendingSdBytes() const { return sd_.size(); }
    void clearSd() { sd_.clear(); }

    uint16_t droppedPackets() const { return droppedPackets_; }
    uint16_t droppedSdPackets() const { return droppedSdPackets_; }
    uint8_t statusFlags() const { return statusFlags_; }
    void setStatusFlags(uint8_t flags) { statusFlags_ = flags; }  // bit0: SD-fil åpen, bit1: SD-feil

private:
    void push(Type type, const uint8_t* payload, size_t len, uint32_t timestampMs);

    ByteRing<TX_BUFFER_SIZE> tx_;
    ByteRing<SD_BUFFER_SIZE> sd_;

    uint8_t seq_[5] = {0, 0, 0, 0, 0};  // IMU, VBUS, TRIMMER, IMU_TEMP, STATUS
    uint8_t activeStreams_ = 0;
    bool statusRequested_ = false;
    uint16_t droppedPackets_ = 0;
    uint16_t droppedSdPackets_ = 0;
    uint8_t statusFlags_ = 0;
};

}  // namespace Protocol
