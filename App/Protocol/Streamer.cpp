#include "Streamer.hpp"

namespace Protocol {

static size_t seqIndex(Type t) {
    switch (t) {
        case Type::IMU:     return 0;
        case Type::VBUS:    return 1;
        case Type::TRIMMER: return 2;
        default:            return 3;
    }
}

void Streamer::handleCommand(const Command& cmd) {
    switch (static_cast<Cmd>(cmd.cmd)) {
        case Cmd::SET_STREAMS:
            activeStreams_ = cmd.arg & (STREAM_IMU | STREAM_VBUS | STREAM_TRIMMER | STREAM_SD_LOG);
            statusRequested_ = true;  // bekreft ny tilstand til GUI
            break;
        case Cmd::GET_STATUS:
            statusRequested_ = true;
            break;
        default:
            break;  // ukjent kommando ignoreres
    }
}

void Streamer::push(Type type, const uint8_t* payload, size_t len, uint32_t timestampMs) {
    uint8_t& seq = seq_[seqIndex(type)];
    uint8_t pkt[MAX_PACKET];
    const size_t n = buildPacket(pkt, type, seq, timestampMs, payload, len);
    ++seq;  // SEQ øker alltid, også ved drop, slik at PC ser hullet
    if (n == 0) return;
    if (TX_BUFFER_SIZE - count_ < n) {
        ++droppedPackets_;
        return;
    }
    for (size_t i = 0; i < n; ++i) {
        buffer_[head_] = pkt[i];
        head_ = (head_ + 1) % TX_BUFFER_SIZE;
    }
    count_ += n;
}

void Streamer::pushImuBatch(const uint8_t* raw, size_t nSamples, uint32_t endTimestampMs, uint32_t samplePeriodMs) {
    if (!isActive(STREAM_IMU)) return;
    for (size_t k = 0; k < nSamples; ++k) {
        const uint32_t ts = endTimestampMs - static_cast<uint32_t>(nSamples - 1 - k) * samplePeriodMs;
        push(Type::IMU, raw + 12 * k, 12, ts);
    }
}

void Streamer::pushPower(Type type, uint16_t v, int16_t i, uint16_t p, uint32_t timestampMs) {
    const Stream s = (type == Type::VBUS) ? STREAM_VBUS : STREAM_TRIMMER;
    if (!isActive(s)) return;
    const uint16_t iu = static_cast<uint16_t>(i);
    const uint8_t payload[6] = {
        static_cast<uint8_t>(v), static_cast<uint8_t>(v >> 8),
        static_cast<uint8_t>(iu), static_cast<uint8_t>(iu >> 8),
        static_cast<uint8_t>(p), static_cast<uint8_t>(p >> 8),
    };
    push(type, payload, 6, timestampMs);
}

void Streamer::pushStatus(uint32_t timestampMs, uint8_t flags) {
    const uint8_t payload[8] = {
        activeStreams_, flags,
        static_cast<uint8_t>(droppedPackets_), static_cast<uint8_t>(droppedPackets_ >> 8),
        0, 0, 0, 0,
    };
    push(Type::STATUS, payload, 8, timestampMs);
}

size_t Streamer::peek(const uint8_t*& data) const {
    data = buffer_ + tail_;
    const size_t untilWrap = TX_BUFFER_SIZE - tail_;
    return count_ < untilWrap ? count_ : untilWrap;
}

void Streamer::consume(size_t len) {
    if (len > count_) len = count_;
    tail_ = (tail_ + len) % TX_BUFFER_SIZE;
    count_ -= len;
}

}  // namespace Protocol
