#include "Streamer.hpp"

namespace Protocol {

static size_t seqIndex(Type t) {
    switch (t) {
        case Type::IMU:     return 0;
        case Type::VBUS:    return 1;
        case Type::TRIMMER: return 2;
        case Type::IMU_TEMP: return 3;
        default:            return 4;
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
    if (tx_.free() < n) {
        ++droppedPackets_;
    } else {
        tx_.write(pkt, n);
    }
    // SD-loggen får de samme pakkene, uavhengig av om USB-køen var full
    if (isActive(STREAM_SD_LOG) && type != Type::STATUS) {
        if (sd_.free() < n) {
            ++droppedSdPackets_;
        } else {
            sd_.write(pkt, n);
        }
    }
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

void Streamer::pushTemp(int16_t raw, uint32_t timestampMs) {
    if (!isActive(STREAM_IMU)) return;
    const uint16_t u = static_cast<uint16_t>(raw);
    const uint8_t payload[2] = {static_cast<uint8_t>(u), static_cast<uint8_t>(u >> 8)};
    push(Type::IMU_TEMP, payload, 2, timestampMs);
}

void Streamer::pushStatus(uint32_t timestampMs) {
    const uint8_t payload[8] = {
        activeStreams_, statusFlags_,
        static_cast<uint8_t>(droppedPackets_), static_cast<uint8_t>(droppedPackets_ >> 8),
        static_cast<uint8_t>(droppedSdPackets_), static_cast<uint8_t>(droppedSdPackets_ >> 8), 0, 0,
    };
    push(Type::STATUS, payload, 8, timestampMs);
}

}  // namespace Protocol
